"""Windows 事件循环修正（学到 Shotwise 的 _win_loop_patch）。

问题：Windows 上 uvicorn --reload 会先建事件循环再加载 app，退化为 ProactorEventLoop/SelectorEventLoop，
      部分子进程/异步 IO 行为不一致。
做法：在 uvicorn.run() 之前设置策略。
"""
from __future__ import annotations

import asyncio
import sys


def patch_windows_event_loop() -> None:
    """在 Windows 上设置兼容的事件循环策略。"""
    if sys.platform != "win32":
        return
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())  # type: ignore[attr-defined]
    except Exception:
        # Python 3.14 移除了该策略，忽略即可
        pass
