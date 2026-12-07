#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/gates/seal.py —— 统一封版守卫（五条硬校验）。

复用 novel_2/seal.py 的四校验，新增第五条（用户2026-11-22决定）：**人审通过标记**。
四条全过但没人审 → 照样拒绝封版。所有章节封版必须经过用户阅读。

五条硬校验：
  1. 工作稿 md5 必须在 gate_log 里有匹配证据（跑过 gate）
  2. P1=0、fail=0
  3. P2 不超棘轮基线
  4. 汉字数在 book.json 区间内
  5. ★ 05_审核台/feedback/approved_<md5前8>.json 存在且 confirmed=true（人审通过）

通过后：工作稿 → chapters/定稿归档/，记账本 ledger.md，写封版记录。
书1定稿后缀 _最终定稿.md；书2是 .md —— 按 books.json 的 note 分流。

用法：
  python seal.py --book 我在南梁写死法 --chapter 3 --dry
  python seal.py --book 我在南梁写死法 --chapter 3   # 需人审标记才真封
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
from paths import PATHS  # noqa: E402
BOOKS = PATHS.library
FEEDBACK = ENGINE / "05_审核台" / "feedback"
CONFIG = PATHS.books_json


def load_cfg() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def md5_of(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]


def count_hanzi(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def find_evidence(book: str, ch: int, md5: str, book_dir: Path):
    """找本章本 md5 的 gate 证据。

    2026-11-24 修：gate 的证据 schema 已换成
    {book, chapter, md5, tot:{p0,p1,p2}, p2_over, rows:[...]}，
    原实现只认旧的 records/chapters 结构，导致 100% 读空 → 封版永远拒在校验1。
    """
    gl = book_dir / "evidence"
    # 2026-11-25 修：prune_evidence 会把旧证据 copy 进 02_书库/<书>/evidence_archive/ 再删原件，
    # 而这里原来只扫 evidence/ → 先瘦身则封版校验1 必拒（瘦身与封版互斥）。
    # 现在证据目录 + 书内档案都扫，命中档案时打印来源，仍算"这个 md5 跑过 gate"。
    # 档案放书内（不放 98_归档），因为常驻契约规定 98_归档 是废料区、禁引用。
    dirs = [gl]
    arc = book_dir / "evidence_archive"
    if arc.is_dir():
        dirs.append(arc)
    for gd in dirs:
        if not gd.is_dir():
            continue
        for f in sorted(gd.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            # 新 schema：book/chapter/md5 都在顶层
            if str(d.get("md5", ""))[:12] == md5[:12] and d.get("chapter") == ch and d.get("book") in (book, None):
                if gd is not gl:
                    print(f"  （证据取自归档副本 {f.name}：原件已被 prune_evidence 移走）")
                return f, d
            # 旧 schema 回落（records 列表）
            for rec in d.get("records", []):
                if rec.get("chapter") == ch and str(rec.get("md5", ""))[:12] == md5[:12]:
                    return f, d
    return None


def human_approval(book: str, ch: int, md5: str) -> tuple[bool, str]:
    """第五条：人审通过标记。

    2026-11-24 修：审核台写的是 approved_{book}_第NN章_{md5:8}_{ts}.json，
    原来只 glob approved_{md5:8}*，两个命名永不匹配 → seal 永远看不见人审结果。
    """
    short = md5[:8]
    pats = [f"approved_{book}_第{ch:02d}章_*{short}*.json",
            f"approved_{book}_第{ch:02d}章_*.json",
            f"approved_{short}*.json"]   # 旧命名兜底
    for pat in pats:
        for p in sorted(FEEDBACK.glob(pat)):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if d.get("confirmed") is True:
                if pat.startswith(f"approved_{book}_") and d.get("md5", short)[:8] not in (short, ""):
                    continue
                return True, f"{p.name}（{d.get('reviewer','人审')}，{d.get('at','')}）"
    return False, ""


def main() -> int:
    ap = argparse.ArgumentParser(description="统一封版守卫（五校验）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    cfg = load_cfg()
    if a.book not in cfg["books"]:
        print(f"✗ 未配置的书: {a.book}")
        return 2
    b = cfg["books"][a.book]
    lo, hi = b["word_range"]
    book_dir = BOOKS / a.book
    # 定稿后缀：读 books.json 的 final_suffix，不再从 note 里猜关键词。
    # 2026-11-23：原来靠「note 里含『最终定稿』」推断，note 一改写就判错，
    # 会在书1 建出一个空的 第NN章.md。两书现已统一为 .md，字段留作兼容。
    suffix = (b.get("final_suffix") or ".md").replace(".md", "")
    src = book_dir / "chapters" / f"第{a.chapter:02d}章{suffix}.md"
    arc = book_dir / "chapters" / "定稿归档"
    arc.mkdir(parents=True, exist_ok=True)
    dst = arc / f"第{a.chapter:02d}章{suffix}.md"

    # 2026-11-26（B13 二阶）：封版取稿原来只认 chapters\第NN章.md 一处。
    # 布局一旦换成「每章一个目录」（卡与回执的目录），gate 能读到正文、seal 却说
    # 「找不到工作稿」——同一份稿，两个工具两套路径。现在工作位统一走 gate 的取稿表，
    # 归档仍单独判（归档≠已封版，见下）。
    if not src.is_file():
        try:
            import gate as _g
            _p = _g.chapter_path(a.book, a.chapter)
            if _p and _p.parent != arc:
                src = _p
        except Exception:                                  # noqa: BLE001
            pass

    if dst.is_file() and not src.is_file():
        # 2026-11-25 修：原来「归档有文件 = 已封版，return 0」直接绕过五校验，
        # 书2 第1-4章就是这样"封了但没人签"。归档只是位置，不是批准。
        dm = md5_of(dst)
        ok, who = human_approval(a.book, a.chapter, dm)
        if ok:
            print(f"[已封版] 第{a.chapter}章已在定稿归档（md5 {dm}）｜人审：{who}")
            return 0
        print(f"[拒绝] 归档里有第{a.chapter}章（md5 {dm}），但没有该 md5 的有效人审批文")
        print("  归档≠已封版：要么用 approve.py 补批文（该 md5 必须有 P1=0 证据），要么把归档稿移回 chapters/ 重走五校验")
        return 2
    if not src.is_file():
        print(f"[拒绝] 找不到工作稿: {src}")
        return 2

    m = md5_of(src)
    text = src.read_text(encoding="utf-8")
    hz = count_hanzi(text)
    print(f"第{a.chapter}章｜md5 {m}｜{hz} 汉字｜区间 {lo}-{hi}")

    # 校验1-3：gate 证据
    ev = find_evidence(a.book, a.chapter, m, book_dir)
    if not ev:
        print("[拒绝] 校验1失败：这个 md5 没有跑过 gate（改完没重跑，或跑的是旧稿）")
        return 1
    f, d = ev
    # C6（2026-11-26）：光 md5 相同不够。封版后 chapters/ 无稿时 gate 会兜 定稿归档/，
    # 同一个 md5 也可能来自另一份文件。证据必须写明「跑的是哪个文件」，且就是待封这一份。
    # 旧证据没有 body_path → 无法证明跑的是这稿，一律要求重跑（宁拒不错封）。
    bp = d.get("body_path")
    if not bp:
        print(f"[拒绝] 校验1失败：{f.name} 未记录取稿路径（旧版证据）——无法证明跑的是这一稿，重跑 gate")
        return 1
    if Path(bp).resolve() != src.resolve():
        print(f"[拒绝] 校验1失败：证据跑的是 {bp}，要封的是 {src} —— 不是同一份文件")
        return 1
    print("  ✓ 证据与待封稿同一文件")
    # 2026-11-24 修：P1/P2 在 tot 里，原来读顶层 d["p1"] 恒为 0 → P1=4 也能过。
    tot = d.get("tot") or {}
    p1 = tot.get("p1", d.get("p1", 0))
    p2 = tot.get("p2", d.get("p2_total", 0))
    # 2026-11-26：认批文的 P1 豁免 / P2 放行 —— 否则 approve --waive 签了等于白签。
    # 硬绑定：批文 md5 必须同稿、gate_evidence 必须就是这次这份证据，否则不许拿它扣本章 P1。
    waived, p2_ok = 0, False
    for _p in sorted(FEEDBACK.glob(f"approved_{a.book}_第{a.chapter:02d}章_*{m[:8]}*.json")):
        try:
            _d = json.loads(_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if _d.get("confirmed") is not True or str(_d.get("md5", ""))[:8] != m[:8]:
            continue
        if _d.get("gate_evidence") and _d.get("gate_evidence") != f.name:
            continue
        waived = sum(int(x.get("count") or 0) for x in (_d.get("waived_p1") or []))
        p2_ok = bool(_d.get("accept_p2_over"))
    if p1 - waived > 0 or d.get("fail", 0) > 0:
        print(f"[拒绝] 校验2失败：{f.name} P1={p1}（豁免 {waived} 后仍 {p1 - waived}）fail={d.get('fail', 0)}（必须全0）")
        return 1
    if waived:
        print(f"  ✓ 人审批文豁免 {waived} 条 P1（有效 P1=0，须逐条对得上质检误报节）")
    if d.get("p2_over") and not p2_ok:
        print(f"[拒绝] 校验3失败：{f.name} P2={p2} 超棘轮基线 p2_max={d.get('p2_max')}，且批文未签放行")
        return 1
    print(f"  ✓ 证据 {f.name}｜P1 0｜P2 {p2}" + ("（P2 超量已人审签放行）" if d.get("p2_over") else ""))

    # 校验4：字数
    if not (lo <= hz <= hi):
        print(f"[拒绝] 校验4失败：汉字 {hz} 不在区间 {lo}-{hi}")
        return 1
    print("  ✓ 字数达标")

    # 校验5：人审（用户决定，新增）
    ok, who = human_approval(a.book, a.chapter, m)
    if not ok:
        print("[拒绝] 校验5失败：**没有人审通过标记**。请用户在审核台阅读本章并确认。")
        print(f"  需要文件: {FEEDBACK}/approved_{a.book}_第{a.chapter:02d}章_*{m[:8]}*.json 且 confirmed=true")
        return 1
    print(f"  ✓ 人审通过：{who}")

    if a.dry:
        print("[通过] 五校验全过，--dry 未迁移")
        return 0

    # 迁移
    shutil.move(str(src), str(dst))
    if md5_of(dst) != m:
        print("[严重] 迁移后 md5 变了，请人工核")
        return 2
    # 记账本
    ledger = book_dir / "ledger.md"
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = (f"已定稿｜第{a.chapter}章｜{now}｜**封版**（novel_engine/seal.py，人审 {who}）"
            f"｜md5 **{m}**／**{hz}** 汉字／证据 {f.name}／P1 0 P2 {p2}\n")
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write(line)
    print(f"\n[封版] 第{a.chapter}章 → chapters/定稿归档/第{a.chapter:02d}章{suffix}.md")
    print("  已记账本 ledger.md")
    # 2026-11-26：封版即写**机器账**（书内 封版台账.json）。
    # 原来只有 ledger.md（人读日志），selfcheck 的「归档 md5 与封版台账不符」只能去读
    # 98_归档\封版md5台账.json —— 那是人手维护的旧账，书1 从来没进过，于是这道防改检测
    # 对书1 是死的（selfcheck 台账列永远「—」）。机器账必须由 seal 自己写。
    try:
        _reg = book_dir / "封版台账.json"
        _d = json.loads(_reg.read_text(encoding="utf-8")) if _reg.is_file() else {}
        _d["_doc"] = "封版机器账：每章最后一版定稿的 md5（12 位）。seal.py 自动写，人工不得手改。selfcheck/防改检测读这本。"
        _recs = _d.setdefault("sealed", {})
        _k = f"{a.book}::第{a.chapter}章"
        _recs[_k] = {"md5": m, "file": dst.name, "at": now, "approved": who,
                     "hanzi": hz, "p1": 0, "p2": p2}
        _reg.write_text(json.dumps(_d, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  已记机器账 封版台账.json（{_k} md5 {m}）")
    except Exception as e:  # noqa: BLE001
        print(f"  [账] 写封版台账失败（{type(e).__name__}: {e}）—— 须人核")
    # 2026-11-26：封版即写 pipeline 状态（复用 scheduler 的锁与马甲校验），
    # 不再靠人手动回填；写失败必须显性报出来，不许静默当成功。
    try:
        import sys as _sys
        _sys.path.insert(0, str(ENGINE / "01_引擎"))
        import scheduler as _sch
        _sch.set_ch_state(a.book, a.chapter, "SEALED", f"人审通过并封版 · md5 {m}")
        _sch.mutate_state(lambda s: (s.setdefault("chapters", {})
                                     .setdefault(_sch.state_key(a.book, a.chapter), {})
                                     .setdefault("steps", {})
                                     .__setitem__("seal", {"result": "done",
                                                           "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                                           "md5": m, "note": who})))
        print("  ✓ 状态已写 pipeline：SEALED（steps.seal=done）")
    except Exception as e:  # noqa: BLE001
        print(f"  [state] 写 pipeline 失败（{type(e).__name__}: {e}）—— 须人核 04_状态/pipeline.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
