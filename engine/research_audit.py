#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""research_audit.py —— 调研岗交付闸（书级，非章节级）

为什么要这个（2026-11-26）：
  DB-RES-01 已经产出 4 万字底稿，但系统里这一支是"影子岗"：
  ① roles_duty 里 research 仍是 off；② dispatch_log 没有派单记录；
  ③ receipt.py 的 PROBES 没有 researcher、路径也是按章（chapters/第NN章）；
  ④ 没有任何检查器数过「每卷 ≥8/≥3/≥5」「每条带年份／落段／出处」。
  → 交付完全靠人读、靠 AI 自觉。本工具把这四样做成可机检，一跑出结论。

用法：
    python research_audit.py --book 我在南梁写死法
    python research_audit.py --book 我在南梁写死法 --card DB-RES-01
    python research_audit.py --book 我在南梁写死法 --record   # 通过时在 dispatch_log 留收单痕

判据（来自 任务卡_DB-RES-01.md 二/三/四/五/六节，不另造）：
  P1 卡缺失／首行编号不符／回执缺失／探针行不符／卡指纹不符／
     交付件缺／交付件头指纹不符／每卷条数低于 8/3/5／
     事件条目不是「事件｜年份｜处境｜落段｜来源」五栏／落段缺失或越卷／来源空／
     制度条目缺出处或缺用途／缺§六一条判断（结论+依据≥3+影响）／派单无台账
  P2 某 25 章段无料／来源只引本书设定（设定不是史源）／
     未核条数与回执声明不符／岗位未在岗（只提示，角色状态只由人改）／未收单留痕
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
BOOKS = ROOT / "02_书库"
DUTY = ROOT / "03_配置" / "roles_duty.json"
DISPATCH = ROOT / "05_审核台" / "dispatch_log.jsonl"
PROBE = "读包｜素材要指到用途"
SEGS = "①②③④⑤"
RANGE = {2: (126, 250), 3: (251, 375), 4: (376, 500), 5: (501, 625), 6: (626, 750)}
VOL_CN = "一二三四五六七八九十"


def md5_12(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


class Audit:
    def __init__(self, book: str, card_id: str = ""):
        self.book = book
        self.bd = BOOKS / book
        self.odir = self.bd / "outlines" / "01_大纲与规划"
        self.card_id = card_id
        self.p1: list[str] = []
        self.p2: list[str] = []
        self.info: list[str] = []

    # ---------- 卡 / 回执 ----------
    def find_card(self) -> Path | None:
        if self.card_id:
            p = self.odir / f"任务卡_{self.card_id}.md"
            if p.is_file():
                return p
        cs = list(self.odir.glob("任务卡_DB-RES-*.md"))

        def key(p: Path):
            m = re.match(r"任务卡_DB-RES-(\d+)(?:-R(\d+))?$", p.stem)
            return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)

        # 2026-11-26 修：按「编号+返修轮次」取最大，不靠字典序——补料卡 DB-RES-01-R2
        # 字典序排在 DB-RES-01.md **之前**（'-' < '.'），会把最新那张认成上一版。
        return max(cs, key=key) if cs else None

    def check_card(self, card: Path) -> str:
        txt = card.read_text(encoding="utf-8")
        first = txt.splitlines()[0].strip() if txt.strip() else ""
        m = re.match(r"^任务卡：\s*(DB-RES-\d+(?:-R\d+)?)", first)
        if not m:
            self.p1.append(f"卡首行不是「任务卡：DB-RES-xx」→ [{first[:40]}]")
            cid = card.stem.replace("任务卡_", "")
        else:
            cid = m.group(1)
        if self.card_id and cid != self.card_id:
            self.p1.append(f"卡编号不符：文件写 {cid}，参数要 {self.card_id}")
        self.info.append(f"卡＝{card.name}｜{card.stat().st_size}B｜指纹 {md5_12(card)}")
        return cid

    def check_receipt(self, cid: str, fp: str) -> tuple[Path | None, str]:
        p = self.odir / f"回执_researcher_{cid}.md"
        if not p.is_file():
            self.p1.append(f"回执缺失：{p.name}（卡 §六 指定落盘名）")
            return None, ""
        t = p.read_text(encoding="utf-8")
        if PROBE not in t:
            self.p1.append(f"回执探针行不符（缺「{PROBE}」）")
        else:
            self.info.append("回执探针行 ✓")
        if fp not in t:
            self.p1.append(f"回执卡指纹与现算不符：回执里找不到 {fp}（卡被改过或回执按旧卡交）")
        else:
            self.info.append(f"回执卡指纹 ✓ {fp}")
        return p, t

    # ---------- 交付件 ----------
    def locate_body(self, card: Path) -> Path | None:
        t = card.read_text(encoding="utf-8")
        m = re.search(r"`([^`]*02_书库[^`]*\.md)`", t)
        if m:
            rel = m.group(1).replace("<书>", self.book).replace("\\", "/")
            cand = ROOT / rel
            if "<" not in cand.name:
                if cand.is_file():
                    return cand
                # 卡里可能写全路径，去掉 02_书库/<书>/ 前缀再试
                idx = str(cand).find("/02_书库/")
                if idx >= 0:
                    tail = Path(str(cand)[idx:].lstrip("/").replace("02_书库/", "", 1))
                    try:
                        return BOOKS / tail
                    except Exception:
                        pass
        g = sorted(self.odir.glob("调研_*.md"))
        return g[-1] if g else None

    def check_body(self, body: Path, cid: str, fp: str, rec_txt: str):
        txt = body.read_text(encoding="utf-8")
        lines = txt.split("\n")
        self.info.append(f"交付件＝{body.name}｜{body.stat().st_size}B")

        head_fp = ""
        m = re.search(r"卡指纹[：:]\s*([0-9A-Fa-f]{12})", "\n".join(lines[:10]))
        if m:
            head_fp = m.group(1).upper()
        if not head_fp:
            self.p1.append("交付件头部未写卡指纹（无法证明按哪张卡交）")
        elif head_fp != fp:
            self.p1.append(f"交付件头指纹 {head_fp} ≠ 卡现算 {fp}")

        # 切卷
        vols: dict[int, list[tuple[int, str]]] = {}
        cur = None
        for i, ln in enumerate(lines, 1):
            mm = re.match(r"^## [一二三四五六七八九十]+、卷 ?(\d)", ln)
            if mm and int(mm.group(1)) in RANGE:
                cur = int(mm.group(1)); vols[cur] = []
                continue
            if ln.startswith("## "):
                cur = None
                continue
            if cur:
                vols[cur].append((i, ln))

        if set(vols) != set(RANGE):
            self.p1.append(f"卷段落不全：实有 {sorted(vols)}，应 {sorted(RANGE)}")

        total = {"e": 0, "c": 0, "i": 0}
        for v in sorted(vols):
            sec = None
            evt, card, inst = [], [], []
            for i, ln in vols[v]:
                if ln.startswith("### 1."): sec = "e"; continue
                if ln.startswith("### 2."): sec = "c"; continue
                if ln.startswith("### 3."): sec = "i"; continue
                if ln.startswith("### "): sec = None; continue
                if sec == "e" and re.match(r"^\d+\.\s", ln): evt.append((i, ln))
                if sec == "c" and ln.startswith("卡 "): card.append((i, ln))
                if sec == "i" and re.match(r"^\d+\.\s", ln): inst.append((i, ln))
            total["e"] += len(evt); total["c"] += len(card); total["i"] += len(inst)
            ceiling = {"e": 8, "c": 3, "i": 5}
            for k, n, got in (("事件", 8, evt), ("原型卡", 3, card), ("制度", 5, inst)):
                if len(got) < ceiling[{"事件": "e", "原型卡": "c", "制度": "i"}[k]]:
                    self.p1.append(f"卷{v} {k}只有 {len(got)} 条，低于卡下限 {ceiling[{'事件':'e','原型卡':'c','制度':'i'}[k]]}")
            # 段覆盖
            segcnt = {s: 0 for s in SEGS}
            for i, ln in evt:
                body_txt = re.sub(r"^\d+\.\s+", "", ln)
                parts = [x.strip() for x in body_txt.split("｜")]
                segt = ""
                for x in parts:
                    if re.match(r"^卷\d-[①-⑤]$", x):
                        segt = x
                if segt:
                    segcnt[segt[-1]] += 1
                else:
                    self.p1.append(f"L{i} 缺落段栏（应有「卷{v}-①…⑤」，卡 §三-1）")
                    continue
                mv, ms = re.match(r"^卷(\d)-([①-⑤])$", segt).groups()
                if int(mv) != v:
                    self.p1.append(f"L{i} 落段写卷{mv}，却放在卷{v} 段里（跨卷错置）")
                lo, hi = RANGE[v]
                idx = SEGS.index(ms)
                a = lo + idx * 25
                if not (lo <= a <= hi):
                    self.p1.append(f"L{i} 落段 {segt} 超出卷{v} 章段 {lo}-{hi}")
                if len(parts) != 5:
                    self.p1.append(f"L{i} 事件不是五栏（事件｜年份｜处境｜落段｜来源），实 {len(parts)} 栏：{body_txt[:34]}")
                else:
                    # 年份栏允许「数字年份」或「年号时段词」（梁末/陈初/太建年间…），不许留空或写虚词
                    if not re.search(r"\d", parts[1]) and not re.match(
                            r"^(梁末|陈初|隋初|隋|陈|梁|北周|后梁|太建|天嘉|承圣|绍泰|永定|天康|光大|至德|祯明)", parts[1]):
                        self.p1.append(f"L{i} 年份栏无可核年份：[{parts[1][:20]}]")
                    if not parts[2].startswith("处境"):
                        self.p1.append(f"L{i} 第 3 栏不是「处境：」")
                    if not parts[4]:
                        self.p1.append(f"L{i} 来源空")
                    elif re.search(r"(本书|世界观设定|总纲|口径表)", parts[4]) and not re.search(r"《", parts[4]):
                        self.p2.append(f"L{i} 来源只引本书设定（设定不是史源）：{parts[4][:40]}")
            for s in SEGS:
                if segcnt[s] == 0:
                    self.p2.append(f"卷{v}-{s}（{RANGE[v][0]+SEGS.index(s)*25}–{RANGE[v][0]+SEGS.index(s)*25+24}）无事件料")
            for i, ln in inst:
                body_txt = re.sub(r"^\d+\.\s+", "", ln)
                if "出处" not in body_txt:
                    self.p1.append(f"L{i} 制度条目缺「出处」")
                if "用途" not in body_txt:
                    self.p1.append(f"L{i} 制度条目缺「用途」")
                if re.search(r"出处[：:].*(本书|世界观设定|总纲|口径表)", body_txt) and "《" not in body_txt:
                    self.p2.append(f"L{i} 制度出处只引本书设定")
            for i, ln in card:
                idxs = [i]
                blk = "\n".join(r for j, r in vols[v] if i <= j < (i + 12))
                for key in ("史实原型", "这一卷要干什么", "利益冲突", "不许学"):
                    if key not in blk:
                        self.p1.append(f"L{i} 原型卡缺「{key}」栏")

        self.info.append(f"合计：事件 {total['e']}｜原型卡 {total['c']}｜制度 {total['i']}")

        # §六 一条判断
        tail = txt.split("## 六", 1)[1] if "## 六" in txt else ""
        if not tail:
            self.p1.append("缺 §六「一条判断」")
        else:
            if "结论｜" not in tail: self.p1.append("§六 缺「结论｜」")
            if "影响｜" not in tail: self.p1.append("§六 缺「影响｜」")
            m = re.search(r"依据｜(.*?)(?:\n影响｜|\Z)", tail, re.S)
            n = len(re.findall(r"^\s*\d+\.\s", m.group(1), re.M)) if m else 0
            if n < 3:
                self.p1.append(f"§六 依据只有 {n} 条，卡要求 3 条")
            dead = re.search(r"未核", tail)
            if dead and "依据" in tail and tail.count("《") == 0:
                self.p2.append("§六 依据无史书引用，可核性偏弱")

        # 未核 条数 vs 回执声明（只数各卷编号条目行，不含 §0 与 §六/§七，与回执口径一致）
        mark_re = re.compile(r"未核|未逐字核|未定|两说")
        a = sum(1 for v in vols for _, ln in vols[v]
                if re.match(r"^\d+\.\s", ln) and mark_re.search(ln))
        m = re.search(r"哪些写了“未核”.*?共\s*(\d+)\s*条", rec_txt, re.S)
        if m:
            claimed = int(m.group(1))
            if abs(claimed - a) > 2:
                self.p2.append(f"回执声明未核 {claimed} 条，实测标记 {a} 条（可能漏标或多数）")
            else:
                self.info.append(f"未核标记 {a} 条／回执声明 {claimed} 条（差 ≤2 视为口径差异）")
        else:
            self.p2.append("回执未声明未核条数（卡 §六 要求写）")

    # ---------- 在岗 / 派单 ----------
    def check_duty(self):
        d = load_json(DUTY, {})
        r = (d.get("books", {}).get(self.book, {}) or {}).get("research") or {}
        if not r.get("on"):
            self.p2.append("roles_duty：调研岗 off（岗位状态只由人改；交付已存在=账实不一）")
        else:
            self.info.append(f"在岗 ✓ {r.get('session','')}")

    def check_dispatch(self, cid: str) -> bool:
        if not DISPATCH.is_file():
            self.p1.append("派单台账 dispatch_log.jsonl 不存在")
            return False
        hit = False
        for ln in DISPATCH.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(ln)
            except Exception:
                continue
            if ev.get("ev") == "dispatch" and ev.get("book") == self.book \
                    and str(ev.get("role") or "") in ("research", "researcher") \
                    and cid in str(ev.get("card") or ""):
                hit = True
                ev_disp = ev
        if not hit:
            self.p1.append(f"派单无台账：dispatch_log 无 role=research/card={cid} 的 dispatch 事件")
        return hit

    def check_accept_mark(self, cid: str) -> bool:
        if not DISPATCH.is_file():
            return False
        for ln in DISPATCH.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(ln)
            except Exception:
                continue
            if ev.get("ev") == "research_audit" and ev.get("book") == self.book and ev.get("card") == cid:
                return True
        return False

    def record(self, cid: str, verdict: str, fp: str, body: Path | None):
        import datetime
        ev = {"ev": "research_audit", "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              "book": self.book, "card": cid, "card_md5": fp,
              "body": body.name if body else "", "p1": len(self.p1), "p2": len(self.p2),
              "verdict": verdict, "by": "research_audit.py"}
        DISPATCH.parent.mkdir(parents=True, exist_ok=True)
        with DISPATCH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        self.info.append("已留收单痕（dispatch_log ev=research_audit）")


def collect(book: str, card_id: str = "") -> Audit:
    """跑完全部判据，返回 Audit（只读；selfcheck 与 CLI 共用同一份判据，避免两处口径）。"""
    au = Audit(book, card_id)
    card = au.find_card()
    if not card:
        au.p1.append("找不到 任务卡_DB-RES-*.md（没派卡就不该有交付）")
        return au
    cid = au.check_card(card)
    fp = md5_12(card)
    rec, rec_txt = au.check_receipt(cid, fp)
    body = au.locate_body(card)
    if not body:
        au.p1.append("交付件缺失（卡 §五 指定路径）")
    else:
        au.check_body(body, cid, fp, rec_txt or "")
    au.check_duty()
    au.check_dispatch(cid)
    au.card_id = cid
    au.body = body
    return au


def dispatch(a: "Audit", card: Path, cid: str, fp: str) -> int:
    """调研派单留痕。三查：卡首行编号、卡指纹、岗位在岗（在岗只由人改，这里只读不改）。"""
    d = load_json(DUTY, {})
    on = bool(((d.get("books", {}).get(a.book, {}) or {}).get("research") or {}).get("on"))
    if not on:
        print("[拒绝] 调研岗 roles_duty=off —— 未在岗不许派单。"
              "（岗位状态只由人改：03_配置/roles_duty.json → books.<书>.research.on=true）")
        return 2
    if DISPATCH.is_file():
        for ln in DISPATCH.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(ln)
            except Exception:
                continue
            if ev.get("ev") == "dispatch" and ev.get("book") == a.book \
                    and ev.get("role") == "research" and ev.get("card") == cid:
                if str(ev.get("card_md5") or "") == fp:
                    print(f"  · 已派过同一张卡（{cid}／{fp}），不重复记")
                    return 0
                print(f"  ! 同一编号已派过旧版卡（{ev.get('card_md5')} → 现 {fp}），按改卡重派记新账")
    import datetime
    ev = {"ev": "dispatch", "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
          "book": a.book, "role": "research", "card": cid, "card_md5": fp,
          "file": f"outlines/01_大纲与规划/{card.name}", "by": "research_audit.py --dispatch"}
    DISPATCH.parent.mkdir(parents=True, exist_ok=True)
    with DISPATCH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    print(f"  ✓ 已记派单：{a.book} → 调研｜卡 {cid}｜指纹 {fp}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="调研岗交付闸（书级）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--card", default="", help="如 DB-RES-01；省略则取最新一张 DB-RES-*")
    ap.add_argument("--dispatch", action="store_true", help="记派单（校卡编号/指纹/在岗后写 dispatch_log）")
    ap.add_argument("--record", action="store_true", help="P1=0 时在 dispatch_log 留收单痕")
    a = ap.parse_args()

    if a.dispatch:
        au = Audit(a.book, a.card)
        card = au.find_card()
        if not card:
            print("[拒绝] 找不到 任务卡_DB-RES-*.md")
            return 2
        cid = au.check_card(card)
        if au.p1:
            for s in au.p1:
                print("  [P1] " + s)
            print("[拒绝] 卡本身不合格，不记派单")
            return 2
        return dispatch(au, card, cid, md5_12(card))

    au = collect(a.book, a.card)
    print(f"[调研交付闸] 书＝{a.book}")
    for s in au.info:
        print("  · " + s)
    for s in au.p1:
        print("  [P1] " + s)
    for s in au.p2:
        print("  [P2] " + s)

    passed = not au.p1
    verdict = "可收单" if passed else "不可收单"
    if passed and not au.check_accept_mark(au.card_id):
        au.p2.append("未收单留痕（通过后跑 --record 写入台账）")
        print("  [P2] 未收单留痕（通过后跑 --record 写入台账）")
    print(f"  合计：P1 {len(au.p1)}｜P2 {len(au.p2)}｜{verdict}")
    if passed and a.record:
        au.record(au.card_id, verdict, md5_12(au.find_card()), au.body)
        print("  已写 dispatch_log：ev=research_audit")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())
