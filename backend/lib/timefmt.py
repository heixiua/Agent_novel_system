"""时间序列化：DB 里存的是 naive UTC（SQLite DateTime 不带时区），
直接 `.isoformat()` 给前端会得到没有 Z/偏移的字符串，JS 按**本地时间**解析，
于是刚创建的书显示「8 小时前」（内测 P2-03 实测）。

统一从这里出：naive 一律当作 UTC，输出带 +00:00 的 ISO 字符串。
"""
from __future__ import annotations

from datetime import datetime, timezone


def iso_utc(dt: datetime | None) -> str | None:
    """把时间转成 UTC ISO 文本，None 原样返回。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()
