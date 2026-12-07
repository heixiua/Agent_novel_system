#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""state_check.py —— 人物状态闸（C32 收口，2026-11-26）。

查四件（都可用代码判，不靠人记）：
  1. characters.json 里残留 current_state（旧读端直读＝倒灌通道未关）→ P1
  2. character_state.json 的滚动层章号乱序/重复/非正整数/state 空 → P1
  3. 本章 A 级在场角色、且本章不是他的 debut 章、却查不到「第 n-1 章末」状态 → P2
     （注入会降级为 debut，作家只能凭猜——该补就补，不该假装有）
  4. 本章有人存在「第 n 章末及以后」的记录 → P2 提示（注入端必须走按章视图）

输出 JSON（gate 用 JSON 取数）＋人读行。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # engine/gates/checks
ENGINE = HERE.parents[1]                        # engine/
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))             # character_state.py / paths.py
from paths import PATHS  # noqa: E402

BOOKS = PATHS.library


def load_chars(book: str) -> list[dict]:
    p = BOOKS / book / "canon" / "characters.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    return d.get("characters") or []


def cast_of(book: str, n: int) -> list[tuple[str, str]]:
    p = BOOKS / book / "canon" / f"chapter_cast_第{n:02d}章.md"
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if cells[0] in ("角色", "") or set(cells[0]) <= set("-: "):
            continue
        lvl = cells[1].upper()
        if lvl not in ("A", "B", "C"):
            continue
        out.append((cells[0], lvl))
    return out


def debut_chapter(c: dict) -> int | None:
    d = c.get("debut")
    if isinstance(d, dict) and isinstance(d.get("chapter"), int):
        return d["chapter"]
    if isinstance(d, int):
        return d
    return None


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="人物状态闸（C32）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    import character_state as cs

    issues = []
    chars = load_chars(a.book)
    by_name = {c.get("id"): c for c in chars}

    # 1 旧字段
    for c in chars:
        if isinstance(c.get("current_state"), dict) and c["current_state"]:
            issues.append({"level": "P1", "msg": f"{c.get('id')} characters.json 仍存 current_state，旧读端可直读＝倒灌未关"})

    # 2 滚动层合法性
    for p in cs.validate(a.book):
        if "current_state" in p:
            continue  # 已在 1 报过
        issues.append({"level": "P1", "msg": p})

    # 3/4 本章 cast
    cast = cast_of(a.book, a.chapter)
    for name, lvl in cast:
        c = by_name.get(name)
        if not c:
            continue  # 未登记角色由 cast_check 管
        e = cs.state_at(a.book, name, a.chapter)
        db = debut_chapter(c)
        if e is None and lvl == "A" and db != a.chapter and a.chapter > 1:
            issues.append({"level": "P2",
                           "msg": f"{name}（A）查不到第{a.chapter - 1}章末状态，注入将降级 debut——起点靠猜"})
        fut = cs.future_entries(a.book, name, a.chapter)
        if fut:
            issues.append({"level": "P2",
                           "msg": f"{name} 有 {len(fut)} 条第{a.chapter}章末及以后的记录（注入端已按章屏蔽，勿直读文件）"})

    p1 = sum(1 for x in issues if x["level"] == "P1")
    p2 = sum(1 for x in issues if x["level"] == "P2")
    for x in issues:
        print(f"  [{x['level']}] {x['msg']}")
    if not issues:
        print(f"  · 第{a.chapter}章 人物状态：滚动层合法，无旧字段，在场 {len(cast)} 人")
    print(f"合计 P1: {p1}  P2: {p2}（P2 只报不判；缺起点状态请补，不要拿未来章补）")
    if a.json:
        print(json.dumps({"p0": 0, "p1": p1, "p2": p2, "issues": issues}, ensure_ascii=False))
    return 2 if p1 else 0


if __name__ == "__main__":
    sys.exit(main())
