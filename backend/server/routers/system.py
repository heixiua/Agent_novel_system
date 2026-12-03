"""系统级：prompt 注册表 / 引擎能力探测（不挂在 book 下）

安全（豆包审查 F-P1）：三个接口原来完全无鉴权，`/api/llm/probe` 还能反复调用烧 token。
现在全部要求登录，probe 额外要求管理员。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from lib.models import User
from server.auth import get_current_user

router = APIRouter(tags=["system"])


def _require_admin(user: User) -> None:
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=403, detail="需要管理员权限")


@router.get("/api/prompts")
async def list_prompts(user: User = Depends(get_current_user)) -> dict:
    """列出所有已注册 prompt 及其版本与指纹（地基规则1 的可审计性）。"""
    from server.prompting.registry import list_prompts as _list

    return {"ok": True, "prompts": _list()}


@router.post("/api/prompts/reload")
async def reload_prompts(user: User = Depends(get_current_user)) -> dict:
    """热重载 prompt（改完 md 不用重启服务）。管理员操作。"""
    _require_admin(user)
    from server.prompting.registry import reload_prompts as _reload

    n = _reload()
    return {"ok": True, "count": n}


@router.get("/api/llm/probe")
async def probe_llm(user: User = Depends(get_current_user)) -> dict:
    """探测 LLM 降级链是否可用（真发一条最小请求）。管理员操作（会消耗额度）。"""
    _require_admin(user)
    from server.services.llm_service import _chat, set_user_context

    set_user_context(user.id)
    r = _chat("researcher", [{"role": "user", "content": "只回两个字：收到"}], max_tokens=32, timeout=60)
    return {
        "ok": bool(r.get("ok")),
        "text": (r.get("text") or "")[:50],
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "degraded": r.get("degraded"),
        "attempts": r.get("attempts", []),
        "error": r.get("error", ""),
    }
