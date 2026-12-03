"""登录 / 注册 / 当前用户。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.config import settings
from lib.db import get_session
from lib.models import User
from server.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)

router = APIRouter()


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
async def login(body: LoginIn, session: AsyncSession = Depends(get_session)) -> TokenOut:
    user = (await session.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码不正确")
    return TokenOut(access_token=create_access_token(user.id), user=_user_dict(user))


@router.post("/register", response_model=TokenOut)
async def register(body: RegisterIn, session: AsyncSession = Depends(get_session)) -> TokenOut:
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
    return TokenOut(access_token=create_access_token(user.id), user=_user_dict(user))


@router.get("/me")
async def me(user: User = Depends(get_current_user)) -> dict:
    return {"ok": True, "user": _user_dict(user)}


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
    await session.commit()
    return {"ok": True, "note": "密码已更新，下次登录生效"}
