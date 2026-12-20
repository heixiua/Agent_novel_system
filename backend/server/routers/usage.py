"""用量 API：给自己的账本，也是将来计费的唯一口径。

两个口径要分清：
- 用户看自己：/api/usage/summary、/api/usage/quota
- 管理员看全部 / 改额度：/api/usage/users（仅 admin）

计量数据来自 usage_service 的 JSONL 账本，由服务端 `_chat` 在每次调用后写入。
客户端不参与计数——客户端能被破解，账本不能。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import User
from server.auth import get_current_user
from server.services import quota_service, usage_service

router = APIRouter()


def _require_admin(user: User) -> None:
    if not getattr(user, "is_admin", False):
        raise HTTPException(403, "只有管理员能查看/调整全站额度")


@router.get("/summary")
async def usage_summary(
    days: int = Query(30, ge=1, le=365),
    scope: str = Query("me", pattern="^(me|all)$"),
    user: User = Depends(get_current_user),
):
    """返回用量汇总统计，scope=all 仅管理员可用。"""
    if scope == "all":
        _require_admin(user)
    uid = "" if scope == "all" else user.id
    return usage_service.summary(uid, days=days)


@router.get("/quota")
async def usage_quota(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """返回当前用户的配额状态。"""
    return await quota_service.state(session, user)


class QuotaIn(BaseModel):
    tokens: int = Field(0, ge=0, le=10_000_000_000, description="每自然月额度；0=不限")


@router.get("/users")
async def usage_users(
    days: int = Query(30, ge=1, le=365),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """管理员看板：每个账号的本月用量 + 额度（一屏看完，不用逐个点）。"""
    _require_admin(user)
    used = usage_service.month_tokens_by_user()
    rows = (await session.execute(select(User).order_by(User.created_at))).scalars().all()
    out = []
    for u in rows:
        own = await quota_service.user_quota(session, u.id)
        out.append({
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "is_admin": bool(u.is_admin),
            "used_tokens": used.get(u.id, 0),
            "quota_tokens": own,
        })
    return {"ok": True, "days": days, "users": out}


@router.post("/users/{uid}/quota")
async def set_user_quota(
    uid: str,
    body: QuotaIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """管理员设置指定用户的 token 配额。"""
    _require_admin(user)
    target = await session.get(User, uid)
    if target is None:
        raise HTTPException(404, "账号不存在")
    from lib.models import Setting

    row = (await session.execute(
        select(Setting).where(Setting.user_id == uid, Setting.key == quota_service.QUOTA_KEY)
    )).scalar_one_or_none()
    if row is None:
        session.add(Setting(user_id=uid, key=quota_service.QUOTA_KEY, value=str(body.tokens)))
    else:
        row.value = str(body.tokens)
    await session.commit()
    return {"ok": True, "user_id": uid, "quota_tokens": body.tokens}
