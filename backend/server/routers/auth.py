"""登录 / 注册 / 当前用户。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.config import settings
from lib.db import get_session
from lib.models import User
from server.auth import (
    bump_pwd_ver,
    create_access_token,
    get_current_user,
    get_pwd_ver,
    hash_password,
    oauth2_scheme,
    verify_password,
)

router = APIRouter()

# 登录失败限速（P2-07）：进程内滑动窗口，不落盘/不改表/无新依赖。
# 同一用户名 + 客户端 IP 在 60 秒内失败 5 次后，后续请求 429 直到最早一次滑出窗口；
# 成功登录清零该键；字典设上限防内存无限增长。
_LOGIN_MAX_FAILS = 5
_LOGIN_FAIL_WINDOW_SEC = 60.0
_LOGIN_MAX_TRACKED_KEYS = 1024
_LOGIN_FAILS: dict[str, list[float]] = {}


def reset_login_rate_limit() -> None:
    """清空登录失败限速状态（测试夹具/运维排障用）。"""
    _LOGIN_FAILS.clear()


def _login_rate_key(username: str, request: Request | None) -> str:
    host = request.client.host if (request is not None and request.client) else ""
    return f"{(username or '').strip().lower()}|{host}"


def _login_retry_after(key: str, now: float) -> int:
    times = [t for t in _LOGIN_FAILS.get(key, []) if now - t < _LOGIN_FAIL_WINDOW_SEC]
    if times:
        _LOGIN_FAILS[key] = times
    else:
        _LOGIN_FAILS.pop(key, None)
    if len(times) >= _LOGIN_MAX_FAILS:
        return max(1, int(_LOGIN_FAIL_WINDOW_SEC - (now - times[0])) + 1)
    return 0


def _note_login_failure(key: str, now: float) -> None:
    times = [t for t in _LOGIN_FAILS.get(key, []) if now - t < _LOGIN_FAIL_WINDOW_SEC]
    times.append(now)
    if key not in _LOGIN_FAILS and len(_LOGIN_FAILS) >= _LOGIN_MAX_TRACKED_KEYS:
        for k in list(_LOGIN_FAILS):
            fresh = [t for t in _LOGIN_FAILS[k] if now - t < _LOGIN_FAIL_WINDOW_SEC]
            if fresh:
                _LOGIN_FAILS[k] = fresh
            else:
                _LOGIN_FAILS.pop(k, None)
        while len(_LOGIN_FAILS) >= _LOGIN_MAX_TRACKED_KEYS:
            _LOGIN_FAILS.pop(next(iter(_LOGIN_FAILS)))
    _LOGIN_FAILS[key] = times


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(default="", max_length=64)


class TokenOut(BaseModel):
    ok: bool = True
    access_token: str
    token_type: str = "bearer"
    user: dict


def _user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "is_admin": u.is_admin}


@router.post("/login", response_model=TokenOut)
async def login(
    body: LoginIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    """校验用户名密码与登录限流，签发令牌并返回用户信息。"""
    key = _login_rate_key(body.username, request)
    now = time.monotonic()
    wait = _login_retry_after(key, now)
    if wait > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"登录失败次数过多，请 {wait} 秒后再试",
            headers={"Retry-After": str(wait)},
        )
    user = (await session.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        _note_login_failure(key, time.monotonic())
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码不正确")
    _LOGIN_FAILS.pop(key, None)
    return TokenOut(access_token=create_access_token(user.id, await get_pwd_ver(session, user.id)),
                    user=_user_dict(user))


@router.post("/register", response_model=TokenOut)
async def register(
    body: RegisterIn,
    session: AsyncSession = Depends(get_session),
    token: str | None = Depends(oauth2_scheme),
) -> TokenOut:
    """注册。

    审查 P2（#5）：原来不鉴权，任何人都能建号。现在默认关闭；
    需要开放时设 MOAN_ALLOW_REGISTER=1；或由已登录的管理员代建。
    """
    from server.auth import decode_token_payload

    payload = decode_token_payload(token) if token else None
    caller = None
    if payload and payload.get("sub"):
        caller = (await session.execute(select(User).where(User.id == str(payload["sub"])))).scalar_one_or_none()
    if not settings.allow_register:
        if caller is None or not caller.is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="注册已关闭（单机版默认不开放）。如需新增账号：用管理员账号登录后创建，"
                       "或启动时设置环境变量 MOAN_ALLOW_REGISTER=1",
            )
    exists = (await session.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=400, detail="用户名已被占用")
    user = User(
        username=body.username,
        password_hash=hash_password(body.password),
        display_name=body.display_name or body.username,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return TokenOut(access_token=create_access_token(user.id, 0), user=_user_dict(user))


@router.get("/me")
async def me(user: User = Depends(get_current_user)) -> dict:
    """返回当前登录用户信息。"""
    return {"ok": True, "user": _user_dict(user)}


@router.get("/mode")
async def auth_mode() -> dict:
    """前端据此决定是否显示登录页/改密门/退出按钮。"""
    return {"ok": True, "no_login": bool(settings.no_login)}


# ---------------- 安全基线（豆包审查 B/F-P1） ----------------

class ChangePasswordIn(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    # 长度校验放到业务层（_weak_password），否则 pydantic 先拦成 422 而非 400
    new_password: str = Field(min_length=1, max_length=128)


PWD_CHANGED_KEY = "password_changed"


def _weak_password(pw: str) -> str:
    """返回拒绝原因，空串表示通过。"""
    if len(pw) < 6:
        return "密码至少 6 位"
    if pw.lower() == "admin":
        return "不能继续使用默认密码 admin"
    if len(set(pw)) == 1:
        return "密码不能是重复单字符"
    return ""


@router.get("/password-status")
async def password_status(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """是否还需要改密。

    只有「明确被标记为未改密」的账号才要求改（首次启动的 admin）。
    新注册用户用自己设的强密码 → 没有标记 → 不误判（豆包审查 ⑥）。
    """
    from lib.models import Setting

    if settings.no_login:
        return {"ok": True, "must_change": False, "hint": "", "initial_password_file": "", "initial_password_file_exists": False}
    row = (await session.execute(
        select(Setting).where(Setting.user_id == user.id, Setting.key == PWD_CHANGED_KEY)
    )).scalar_one_or_none()
    # 无标记 = 不是初始账号 → 不需要改
    must = bool(row is not None and row.value != "1")
    pwd_file = settings.data_path / "首次登录密码.txt"
    return {
        "ok": True,
        "must_change": must,
        "hint": "首次使用请修改初始密码（初始密码见「首次登录密码.txt」）" if must else "",
        # 只有确实需要改密时才告诉前端文件位置，方便用户在本机找到初始密码
        "initial_password_file": str(pwd_file) if must else "",
        "initial_password_file_exists": bool(must and pwd_file.is_file()),
    }


@router.post("/change-password")
async def change_password(
    body: ChangePasswordIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """修改密码。改为强密码后清除"必须改密"标记。"""
    from lib.models import Setting

    if not verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码不正确")
    why = _weak_password(body.new_password)
    if why:
        raise HTTPException(status_code=400, detail=why)

    user.password_hash = hash_password(body.new_password)
    row = (await session.execute(
        select(Setting).where(Setting.user_id == user.id, Setting.key == PWD_CHANGED_KEY)
    )).scalar_one_or_none()
    if row is None:
        session.add(Setting(user_id=user.id, key=PWD_CHANGED_KEY, value="1"))
    else:
        row.value = "1"
    # 审查 P2（#4）：改密即吊销所有旧 token（pv+1），并直接发一张新 token 给当前会话，
    # 免得用户改完密码立刻被踢下线。
    ver = await bump_pwd_ver(session, user.id)
    await session.commit()
    return {
        "ok": True,
        "note": "密码已更新，其他设备上的登录已失效",
        "access_token": create_access_token(user.id, ver),
        "token_type": "bearer",
    }
