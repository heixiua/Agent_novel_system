"""额度守卫：把「谁还能用多少」这件事收在一处。

为什么要单独一层：`_chat` 是同步函数（在推理/线程里跑），拿不到异步 DB；
但入口是 async 的。所以：
- 入口（生成/续写/聊天/文本任务）调 `assert_quota`，用用户级额度拦在最前面；
- `_chat` 里只保留全局开关的兜底（settings.quota_enabled + free_monthly_tokens），
  防止有人绕过入口直接打到服务层。

账本仍然只有一份：`usage_service`（JSONL）。这里只做"读额度 + 判断"。
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.config import settings
from lib.models import Setting, User
from server.services import usage_service

QUOTA_KEY = "quota_tokens"  # 每账号每自然月额度；0/空 = 不单独限制，走全局


async def user_quota(session: AsyncSession, user_id: str) -> int:
    """读取指定用户的 token 配额值，未设置返回 0。"""
    row = (await session.execute(
        select(Setting).where(Setting.user_id == user_id, Setting.key == QUOTA_KEY)
    )).scalar_one_or_none()
    if row is None:
        return 0
    try:
        return max(0, int(str(row.value).strip() or 0))
    except (TypeError, ValueError):
        return 0


async def state(session: AsyncSession, user: User) -> dict:
    """额度状态：用户额度优先，其次全局默认。都为 0 表示不限。"""
    used = usage_service.month_tokens(user.id)
    own = await user_quota(session, user.id)
    limit = own or (int(settings.free_monthly_tokens or 0) if settings.quota_enabled else 0)
    return {
        "ok": True,
        "enabled": bool(limit),
        "scope": "user" if own else ("global" if limit else "none"),
        "used_tokens": used,
        "limit_tokens": limit,
        "remaining": max(0, limit - used) if limit else 0,
        "exceeded": bool(limit and used >= limit),
    }


async def assert_quota(session: AsyncSession, user: User) -> None:
    """超额直接 402，不建任务、不烧上游。未设额度时不拦。"""
    st = await state(session, user)
    if st["exceeded"]:
        raise HTTPException(
            status_code=402,
            detail=(f"本月额度已用完（{st['used_tokens']:,} / {st['limit_tokens']:,} tokens）。"
                    f"额度每月 1 日重置，或联系管理员加额度。"),
        )
