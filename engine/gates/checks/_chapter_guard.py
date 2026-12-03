# -*- coding: utf-8 -*-
"""缺稿守卫（2026-11-25）：检查器拿不到本章正文时，不许安静 exit 0 当"通过"。

背景：空跑实测发现 9 项检查器（fingerprint/space/deadline/dialogue_wall/戏检/
character_voice/cast/schema/叠字）在没有正文时打印一句"找不到"就 return 0，
gate 的汇总把它读成"这查跑过了、没问题"——于是"没检查"和"检查通过"在日志里长得一样。

gate 外层虽有守门（无稿直接 exit=2、不跑 24 查），但单独跑某一查、或换别的脚本调用时，
这个洞还在。本模块把"缺稿"统一成：P1 CHAPTER_TEXT_MISSING + 标准末行 + exit 2。

用法（在检查器取正文失败处）：
    from _chapter_guard import missing
    return missing(book, n[, extra="resolve 四种路径都不命中"])
"""
from __future__ import annotations

import sys


def missing(book: str, n: int, extra: str = "") -> int:
    msg = f"[P1] CHAPTER_TEXT_MISSING {book} 第{n}章正文不存在"
    if extra:
        msg += f"（{extra}）"
    print(msg)
    print("  本查未执行，不能记为通过。要么补正文，要么确认该章还没开写——那就别跑闸门。")
    print("P0= 0 P1= 1 P2= 0")
    try:
        sys.stdout.flush()
    except Exception:  # noqa: BLE001
        pass
    return 2
