#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""chapter_locator.py —— 正文取稿的**唯一入口**（2026-11-26 C37 收口）。

病根：取稿表原本抄在十几个检查器里，各写一份顺序。gate 早已统一到
`gate.chapter_candidates()`（根部 → 章目录 → 定稿归档），但 checkers 仍只认
`chapters/第NN章.md` 与 `chapters/定稿归档/`。第 1 章撤封后稿落在
`chapters/第01章/第01章.md`（章目录，卡里写的落点），18 个检查器立刻齐刷刷
"缺正文" P1 —— 同一份稿，闸门看得见、检查器看不见。

规矩（写进代码，不靠谁记得）：
  · 任何地方要"找正文"，一律 `from chapter_locator import locate`；
  · 不许再自拼 `chapters` 路径（selfcheck 有棘轮，自拼即异常）；
  · 取不到判据时**返回 None**，由调用方按"缺正文 = P1"处理（fail-closed，不放行）。

用法：
  locate("我在南梁写死法", 1)                 # 书名字符串
  locate(Path(".../02_书库/我在南梁写死法"), 1)   # book_dir（老签名兼容）
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATES = HERE / "gates"
if str(GATES) not in sys.path:
    sys.path.insert(0, str(GATES))


def _book_name(obj) -> str:
    if isinstance(obj, Path):
        # 兼容三种老签名：book_dir(…/02_书库/<书>)、chapters_dir(…/<书>/chapters)、书名字符串
        if obj.name == "chapters":
            return obj.parent.name
        return obj.name
    return str(obj)


def locate(obj, chapter: int) -> Path | None:
    """按 gate 的取稿表返回第一份存在的正文；取不到返回 None（调用方必须当硬伤）。"""
    book = _book_name(obj)
    try:
        import gate as _g
        cands = _g.chapter_candidates(book, int(chapter))
    except Exception:                       # noqa: BLE001
        return None                          # 判据没拿到 = 没有正文，不放行
    for p in cands:
        if p.is_file() and p.stat().st_size > 200:
            return p
    return None


def locate_any(obj, chapter: int) -> Path | None:
    """同 locate，但不看体积（有些场景要判"空稿也算稿"）。"""
    book = _book_name(obj)
    try:
        import gate as _g
        cands = _g.chapter_candidates(book, int(chapter))
    except Exception:                       # noqa: BLE001
        return None
    for p in cands:
        if p.is_file():
            return p
    return None
