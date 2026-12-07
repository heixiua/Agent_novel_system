#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""opening_check.py —— 首章留人硬判据（前 300 字）。

与其它"只报比例"的诊断不同，本检查只回答一个问题：
    读者读完前 300 字，会不会划走？
并且必须给出证据句（哪一句是人、哪一句是威胁、哪一句是选择），
让人审能一眼核对，而不是相信一个百分比。

判据（按本书范式分档）：
  基础三条（所有书都要，缺一条 = P1 不可放行）
    1. 具体的人    前 300 字出现该书 characters.json 里的人名，或 他/她 + 身份词
    2. 具体的威胁  钱/命/期限/羞辱/被抓/挨打/赔偿/欠债/逼问/除名 类词，且与前 300 字共存
    3. 当场的选择  必须/只能/得/若/否则/不然/要么/除非/答应/不答应 类词
  快文追加（爽文/系统文/开局流）：第四条
    4. 金手指或第一个爽点已出现（系统/面板/签到/抽奖/绑定/获得/暴富/碾压/打脸/震惊）

退出码：0 三条/四条齐，1 缺项（P1），2 参数错/无正文。
用法：
    python opening_check.py --book 除名碑 --chapter 1
    python opening_check.py --book 除名碑 --chapter 1 --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve()
ENGINE = HERE.parents[2]           # 01_引擎（HERE=checks/，parents[2]=01_引擎）
ROOT = HERE.parents[3]             # novel_engine（2026-11-23 从gates/移到checks/后修正层级）
BOOKS = PATHS.library
CONFIG = PATHS.books_json

WINDOW = 300
# 只收"压力词组"，不收高频单字（单字会假阳：'日/两/文/来/去/交' 在布景句里到处都是）
THREAT_WORDS = ["逾期", "除名", "治罪", "何罪", "诈冒", "砍头", "杀了", "打死", "抓走",
                "押走", "赔", "欠", "债", "逼供", "逼问", "抄家", "流放", "夺走", "抢走",
                "输光", "退亲", "滚出", "赶出去", "断手", "废了", "弄死", "要命", "丧命",
                "三日", "期限", "最后一日", "来不及", "翻脸", "揭发", "告发", "官差",
                "刀子", "见血", "中毒", "问罪", "定罪", "撤职", "丢了差事"]
CHOICE_WORDS = ["必须", "只能", "否则", "不然", "要么", "除非", "若不", "答应", "不答应",
                "赌", "认了", "不认", "换", "不换", "签", "不签", "交出去", "不交",
                "接下", "不接"]
# 对抗动作：有人施压、主角必须回应/决定。比"说"可靠（"说"在任何布景句里都有）
OPPOSE_WORDS = ["跪", "答", "拒", "摇头", "点头", "低头", "没抬头", "不答", "沉默",
                "拔刀", "推", "挡", "拦", "按下", "按住", "签字", "交出去", "接过"]
FAST_WORDS = ["系统", "面板", "签到", "抽奖", "绑定", "获得", "暴富", "碾压", "打脸",
              "震惊", "提示", "属性", "等级", "任务奖励", "金手指", "开局"]
FAST_PARADIGMS = {"爽文", "系统文", "快文", "无敌流", "开局流", "都市爽文", "玄幻爽文"}
# 正文开头的写作元信息行/标题行不参与判断（否则 date_in_story 会被当成威胁）
META_LINE = re.compile(r"^(写作元信息|#\s*第\s*\d+\s*章|---|>)")


def load_paradigm(book: str) -> str:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        return str(((cfg.get("books") or {}).get(book) or {}).get("paradigm") or "")
    except Exception:
        return ""


def load_names(book: str) -> set[str]:
    p = BOOKS / book / "canon" / "characters.json"
    names: set[str] = set()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return names
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                # 本书 characters.json 的名字放在 id 字段；兼容 name/姓名 等写法
                if k in ("id", "name", "姓名", "人物", "角色") and isinstance(v, str) and 1 < len(v) <= 6:
                    names.add(v)
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(d)
    return names



def load_protagonists(book: str) -> set[str]:
    """主角级名字（characters.json tier=A）。读不到就退回全部人名，避免因缺配置判死。"""
    p = PATHS.library / book / "canon" / "characters.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return load_names(book)
    out = {(c.get("name") or c.get("id")) for c in data.get("characters", [])
           if str(c.get("tier", "")).upper() == "A"}
    return out or load_names(book)

def read_text(book: str, ch: int) -> str:
    # 2026-11-26 C37 收口：先走统一取稿入口（章目录稿也能看见）
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
        from chapter_locator import locate as _locate
        _hit = _locate(book, int(ch))
        if _hit is not None and _hit.is_file():
            return _hit.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    for base in ("定稿归档", ""):
        d = BOOKS / book / "chapters" / base if base else BOOKS / book / "chapters"
        for name in (f"第{ch:02d}章.md", f"第{ch:02d}章_最终定稿.md"):
            p = d / name
            if p.is_file():
                return p.read_text(encoding="utf-8")
    return ""


def sentences(text: str, limit: int = WINDOW) -> list[str]:
    """剥掉标题行与写作元信息行，再取真正的前 limit 字切句。"""
    body = [ln for ln in text.splitlines() if not META_LINE.match(ln.strip())]
    head = "\n".join(body)[:limit]
    parts = re.split(r"(?<=[。！？…\n])", head)
    return [p.strip() for p in parts if p.strip()]


def hit(sents: list[str], words: list[str]) -> tuple[bool, str]:
    for s in sents:
        for w in words:
            if w in s:
                return True, s
    return False, ""


def check(book: str, ch: int) -> dict:
    text = read_text(book, ch)
    if not text:
        return {"ok": False, "error": "无正文", "book": book, "chapter": ch}
    para = load_paradigm(book)
    names = load_names(book)
    sents = sentences(text)

    # 1 人（2026-11-26：只认主角级 tier A —— 「皂隶」也在 characters.json 里，
    # 它一出现就算「有人名」，于是前四段全是「他」也判过。群像名不是指认。）
    person_ok, person_s = False, ""
    _prot = load_protagonists(book)
    for s in sents:
        if any(n in s for n in _prot if n):
            person_ok, person_s = True, s
            break
    if not person_ok:
        # 2026-11-26 收紧（出资人判第2章不过关）：「他/她+动作」原来能顶替人名，
        # 于是前四段全是「他」、读者不知道是谁，机器仍判过。
        # 现在只放行第一人称（「我」本身就是指认）；第三人称必须在窗口内出现登记人名。
        for s in sents:
            if re.search(r"我[^\n]{0,6}(蹲|坐|站|躺|跪|握|扛|提|走|跑)", s):
                person_ok, person_s = True, s
                break

    # 2 威胁
    thr_ok, thr_s = hit(sents, THREAT_WORDS)
    # 3 选择：疑问句（有人质问他）或对抗动作（他必须回应）或强选择词
    cho_ok, cho_s = hit(sents, CHOICE_WORDS)
    if not cho_ok:
        cho_ok, cho_s = hit(sents, OPPOSE_WORDS)
    if not cho_ok:
        for s in sents:
            if "？" in s or "?" in s:
                cho_ok, cho_s = True, s
                break
    # 4 快文追加
    fast_needed = any(k in para for k in FAST_PARADIGMS)
    fast_ok, fast_s = hit(sents, FAST_WORDS) if fast_needed else (True, "")

    issues = []
    if not person_ok:
        issues.append("P1|具体的人：前300字没出现主角名（tier A），只有『他』——读者不知道这是谁")
    if not thr_ok:
        issues.append("P1|具体的威胁：前300字没有钱/命/期限/羞辱/被抓类压力")
    if not cho_ok:
        issues.append("P1|当场的选择：前300字没有'必须/只能/否则/答应'类必须做决定的句子")
    if fast_needed and not fast_ok:
        issues.append("P1|爽点/金手指：快文范式要求前300字出现系统/面板/开局爽点，未出现")

    return {
        "ok": not issues, "book": book, "chapter": ch, "paradigm": para,
        "window": WINDOW, "fast_mode": fast_needed,
        "person": {"pass": person_ok, "evidence": person_s},
        "threat": {"pass": thr_ok, "evidence": thr_s},
        "choice": {"pass": cho_ok, "evidence": cho_s},
        "fast": {"pass": fast_ok, "evidence": fast_s},
        "issues": issues,
        "p0": 0, "p1": len(issues), "p2": 0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = check(a.book, a.chapter)
    if r.get("error"):
        print(json.dumps(r, ensure_ascii=False))
        return 2
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1
    print(f"=== 首章留人 · 《{r['book']}》第{a.chapter}章（前{r['window']}字）===")
    print(f"范式：{r['paradigm'] or '未配置'}{'（快文档，含第4条）' if r['fast_mode'] else ''}")
    for key, label in (("person", "① 具体的人"), ("threat", "② 具体的威胁"),
                       ("choice", "③ 当场的选择"), ("fast", "④ 爽点/金手指")):
        v = r[key]
        if not v["pass"]:
            print(f"  [P1] {label}：缺")
        else:
            ev = v["evidence"]
            print(f"  [OK] {label}" + (f"：{ev}" if ev else ""))
    if r["issues"]:
        print(f"\n结论：**不可放行**（缺 {r['p1']} 条）")
    else:
        print("\n结论：**可放行**（前 300 字三条齐）")
    print(f"P0={r['p0']} P1={r['p1']} P2={r['p2']}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
