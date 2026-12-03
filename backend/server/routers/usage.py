"""用量 API：给自己的账本，也是将来计费的唯一口径。

两个口径要分清：
- 用户看自己：/api/usage/summary、/api/usage/quota
- 管理员看全部：带 scope=all（仅 is_admin 可用）

计量数据来自 usage_service 的 JSONL 账本，由服务端 `_chat` 在每次调用后写入。
客户端不参与计数——客户端能被破解，账本不能。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from lib.models import User
from server.auth import get_current_user
from server.services import usage_service

router = APIRouter()


@router.get("/summary")
async def usage_summary(
    days: int = Query(30, ge=1, le=365),
    scope: str = Query("me", pattern="^(me|all)$"),
    user: User = Depends(get_current_user),
):
    if scope == "all" and not getattr(user, "is_admin", False):
        raise HTTPException(403, "只有管理员能查看全站用量")
    uid = "" if scope == "all" else user.id
    return usage_service.summary(uid, days=days)


@router.get("/quota")
async def usage_quota(user: User = Depends(get_current_user)):
    return usage_service.quota_state(user.id)
