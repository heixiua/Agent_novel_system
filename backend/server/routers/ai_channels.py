"""AI 通道 API（我方自己的接口层，包装 vendored webai2api 的后端能力）。

设计（用户 2026-12-01 纠正后的架构）：
- **不用上游的 UI**，只调它的后端能力
- 我方前端（SettingsPanel）用这套干净接口渲染自己的界面
- 上游原始接口仍在 `/api/ai-channels/*`（登录后可用），这里再包一层
  面向产品的语义接口，减少前端对上游细节的依赖
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from lib.models import User
from server.auth import require_admin
from server.services import doubao_channel
from server.services import web_ai_gateway as G

router = APIRouter()

# 豆包 CLI 通道的固定标识（不走 webai2api 网关，账号即 CLI 本机登录态）
DOUBAO_CHANNEL = "doubao"


class LoginIn(BaseModel):
    password: str = Field(default="", max_length=200)


class AccountIn(BaseModel):
    provider: str = Field(..., max_length=40)
    name: str = Field(default="", max_length=100)


class KeyIn(BaseModel):
    name: str = Field(default="novel-system", max_length=100)
    provider: str = Field(default="", max_length=40)
    key: str = Field(default="", max_length=300)


class AccountActionIn(BaseModel):
    account_id: str = Field(..., max_length=64)
    # 阶段AR：channel=="doubao" 走本机豆包 CLI 扫码登录；默认仍走 webai2api 网关
    channel: str = Field(default="", max_length=40)


def _require():
    if not G.is_mounted():
        raise HTTPException(
            status_code=503,
            detail="AI 通道未启用（NOVEL_WEB_GATEWAY=0 已关闭）",
        )


@router.get("")
async def overview(user: User = Depends(require_admin)) -> dict:
    """通道总览：每个平台几张卡（账号数/就绪数/是否需登录）+ 健康状态。

    这是我方 UI 的数据源，前端不感知上游实现。
    """
    if not G.is_mounted():
        return {
            "ok": True, "enabled": False,
            "hint": "AI 通道已关闭（NOVEL_WEB_GATEWAY=0）",
            "channels": [], "health": {"status": "not_mounted"},
        }
    return {
        "ok": True,
        "enabled": True,
        "health": G.gateway_health(),
        "channels": G.provider_cards(),
        "api_base": "/api/ai-channels/v1",  # 上游 OpenAI 兼容端点（相对）
    }


@router.post("/accounts/check-all")
async def check_all(user: User = Depends(require_admin)) -> dict:
    """六轮 R5-A1：登录后短探活；只有 health=ok 才在 UI 显示可用。"""
    _require()
    monitor = G._STATE.get("health_monitor")
    if monitor is None:
        raise HTTPException(status_code=503, detail="健康检查未启动")
    from starlette.concurrency import run_in_threadpool

    results = await run_in_threadpool(monitor.check_all)
    return {"ok": True, "results": results}


@router.post("/login")
async def admin_login(body: LoginIn, user: User = Depends(require_admin)) -> dict:
    """拿上游管理 token（保留兼容；我方接口已有 JWT，通常不需要）。"""
    _require()
    try:
        from webai2api.admin_api import _TOKENS  # type: ignore

        return {"ok": True, "token": _TOKENS.issue()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"管理登录失败：{str(e)[:200]}") from e


@router.post("/accounts")
async def add_account(body: AccountIn, user: User = Depends(require_admin)) -> dict:
    """登记一个待登录账号（之后要触发浏览器登录）。"""
    _require()
    try:
        store = G._STATE["store"]
        name = body.name or f"{body.provider}-{user.username}"
        # 同 provider + 同显示名 = 同一账号：重复点“登录”返回已有账号，
        # 不能每次新建一张空卡（否则通道区越点越多、登录态也找不到）。
        existing = [
            a for a in store.list_accounts()
            if a.get("provider") == body.provider
        ]
        if existing:
            acc = existing[0]
            reused = True
        else:
            acc = store.add_account(body.provider, name, credentials={})
            reused = False
        return {
            "ok": True,
            "account_id": acc.get("id"),
            "reused": reused,
            "account": {k: acc.get(k) for k in ("id", "provider", "name", "enabled")},
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)[:200]) from e


@router.post("/accounts/login")
async def start_login(body: AccountActionIn, user: User = Depends(require_admin)) -> dict:
    """触发登录。

    - 默认：内嵌 WebView2 登录（弹窗让用户扫码/密码登录）；
    - channel=="doubao"：起本机 `doubao login --qr=png`，返回二维码路径 + data URL，
      不依赖 webai2api 网关是否挂载。
    """
    if body.channel == DOUBAO_CHANNEL or body.account_id == DOUBAO_CHANNEL:
        from starlette.concurrency import run_in_threadpool

        res = await run_in_threadpool(doubao_channel.start_login)
        if res.get("ok") and res.get("qr_path"):
            res["qr_data_url"] = doubao_channel.qr_data_url(res["qr_path"])
        return res
    _require()
    try:
        return G._STATE["login_manager"].start(body.account_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)[:200]) from e


@router.get("/accounts/login-state")
async def login_state(account_id: str, user: User = Depends(require_admin)) -> dict:
    """查登录进度（前端轮询用）。account_id=="doubao" 时查本机 CLI 登录态。"""
    if account_id == DOUBAO_CHANNEL:
        from starlette.concurrency import run_in_threadpool

        st = await run_in_threadpool(doubao_channel.login_state)
        return {
            "ok": True,
            "state": "success" if st.get("logged_in") else "waiting",
            "logged_in": bool(st.get("logged_in")),
            "detail": st.get("detail", ""),
        }
    _require()
    try:
        st = G._STATE["login_manager"].state(account_id)
        status = str(st.get("status") or "idle")
        msg = str(st.get("message") or "")
        # 与 doubao 分支同契约：state 是字符串，detail/message 是详情；
        # 原实现把整个 dict 塞进 state，前端永远匹配不到 "success"/"error"。
        return {
            "ok": True,
            "state": status,
            "logged_in": status == "success",
            "detail": msg,
            "message": msg,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)[:200]) from e


@router.post("/set-key")
async def set_key(body: KeyIn, user: User = Depends(require_admin)) -> dict:
    """填 API Key（无需网页登录的平台）。"""
    _require()
    try:
        from webai2api.providers import PUBLIC_PROVIDERS  # type: ignore

        if body.provider not in PUBLIC_PROVIDERS:
            raise ValueError(f"不支持的平台：{body.provider}")
        if not body.key.strip():
            raise ValueError("Key 不能为空")

        store = G._STATE["store"]
        # 该平台已有账号就更新，否则新建
        existing = [a for a in store.list_accounts() if a.get("provider") == body.provider]
        if existing:
            store.update_account(existing[0]["id"], credentials={
                "auth_token": body.key.strip(), "egress": "system",
            })
            aid = existing[0]["id"]
        else:
            acc = store.add_account(
                body.provider, body.name or f"{body.provider}-{user.username}",
                {"auth_token": body.key.strip(), "egress": "system"},
            )
            aid = acc.get("id")
        G._STATE["registry"].refresh(body.provider)
        return {"ok": True, "account_id": aid, "provider": body.provider}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)[:200]) from e
