#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""期限口径检查（第十二查 · 借鉴豆包 deadline_check，适配本书）

起因：豆包发现「一旬/十四/三日」同一事件多值。本书风险点是
「七日寻人」与「三日给话」被混写、或出现「一旬/十日/十四」等异值。

只认不会被歧义污染的硬事件，同一事件出现两个期限值 = P1。
其余照表输出供人看，不判。宁可少报（豆包第一版把「还」算进去报了3个噪声值）。
"""
from __future__ import annotations
import argparse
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

ROOT = Path(__file__).resolve().parents[3]
BOOKS = PATHS.library

# 期限词族 → 日数
TERMS = {"七日": 7, "七天": 7, "三日": 3, "三天": 3, "两日": 2,
         "一旬": 10, "十日": 10, "十四": 14, "八日": 8, "五日": 5}
# 硬事件：只有这些句子里的期限才参与"同事件两值"判定
HARD = {
    "寻人作证": ["寻陈阿满", "找陈阿满", "得陈阿满", "陈阿满本人", "逾期不到", "寻保"],
    "给话": ["给你一句话", "给一句话", "三日后我给"],
}
# 日期锚：本书起算 三月十九 = 第1日（寻人），三月二十一 = 第1日（给话）
DATE = {"十九": 19, "二十": 20, "二十一": 21, "二十二": 22,
        "二十三": 23, "二十四": 24, "二十五": 25, "二十六": 26}


def event_of(s: str):
    for g, words in HARD.items():
        if any(w in s for w in words):
            return g
    return None


def check(book: str, chapters: list[int]) -> int:
    bd = BOOKS / book / "chapters"
    arcs = bd / "定稿归档"

    def path_of(n):
        # 2026-11-26 C37 收口：先走统一取稿入口（章目录稿也能看见）
        try:
            import sys as _s
            import pathlib as _pl
            _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
            from chapter_locator import locate as _locate
            _hit = _locate(book, int(n))
            if _hit is not None:
                return _hit
        except Exception:  # noqa: BLE001
            pass
        for c in (bd / f"第{n}章.md", bd / f"第{n:02d}章.md",
                  arcs / f"第{n:02d}章_最终定稿.md", arcs / f"第{n:02d}章.md"):
            if c.exists():
                return c
        return None

    rows, seen, missing_ch = [], {}, []
    for n in chapters:
        f = path_of(n)
        if not f:
            missing_ch.append(n)
            continue
        for sent in re.split(r"[。！？\n]", f.read_text(encoding="utf-8")):
            ev = event_of(sent)
            if not ev:
                continue
            for w, d in TERMS.items():
                if w in sent:
                    rows.append((n, ev, f"{w}={d}日", sent.strip()[:42]))
                    seen.setdefault((ev, d), []).append(n)
            for w, d in DATE.items():
                if ("三月" + w) in sent:
                    rows.append((n, ev, f"三月{w}(锚)", sent.strip()[:42]))

    print("=== 期限口径表（硬事件）===")
    for r in rows:
        print(f"  第{r[0]}章｜{r[1]}｜{r[2]}｜{r[3]}")

    p1 = []
    ev_days = {}
    for (ev, d) in seen:
        ev_days.setdefault(ev, set()).add(d)
    for ev, ds in ev_days.items():
        if len(ds) > 1:
            detail = "；".join(f"{d}日(第{','.join(map(str, seen[(ev, d)]))}章)" for d in sorted(ds))
            p1.append(f"[P1] 「{ev}」同一事件出现两种期限：{detail}")

    print()
    for x in p1:
        print("  " + x)
    if missing_ch:
        from _chapter_guard import missing
        return missing(book, missing_ch[0], f"本次共 {len(missing_ch)} 章找不到：{missing_ch}")
    print(f"\n合计 P1: {len(p1)}  P2: 0  exit={1 if p1 else 0}")
    print("（只认硬事件词族；命中不等于定案，人判）")
    return 1 if p1 else 0


def main():
    ap = argparse.ArgumentParser(description="期限口径检查（只报硬事件）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append", default=[])
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    ch = list(range(1, 9)) if a.all else (a.chapter or [1])
    return check(a.book, ch)


if __name__ == "__main__":
    sys.exit(main())
