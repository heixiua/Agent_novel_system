"""书级进程内锁：防止同一本书的并发写操作互相破坏。

用途：插入章节、重编号、批量删除等需要多步文件+DB 操作的地方。
单机版：进程内 asyncio.Lock 足够；SaaS 版需要换分布式锁（TODO）。
"""
from __future__ import annotations

import asyncio
from collections import defaultdict

_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


class _LockContext:
    def __init__(self, lock: asyncio.Lock):
        self._lock = lock

    async def __aenter__(self):
        await self._lock.acquire()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self._lock.release()
        return False


def lock(book_id: str) -> _LockContext:
    """取某本书的锁（不存在则创建）。用法：`async with lock(book_id):`"""
    return _LockContext(_locks[book_id])
