"""鉴权：JWT + argon2 密码哈希。

设计：登录换 token，token 带 user_id；依赖注入 get_current_user 拿到当前用户。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.config import settings
from lib.db import get_session
from lib.models import User

password_hash = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)

# 「已完成首次改密」标记的 setting key（换密码成功后置 1）
PWD_CHANGED_KEY = "password_changed"
# 密码版本号：改密 +1，旧 token 里的 pv 对不上即失效
# 审查 P2（#4）：原来改密只换 hash，已签发 JWT 仍能用到过期（最长 7 天）
PWD_VER_KEY = "pwd_ver"


def hash_password(raw: str) -> str:
    """对明文密码做哈希，返回哈希串。"""
    return password_hash.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    """校验明文密码与哈希是否匹配。"""
    try:
        return password_hash.verify(raw, hashed)
    except Exception:
        return False


def create_access_token(user_id: str, pwd_ver: int = 0) -> str:
    """签发带用户 id 与密码版本的访问令牌。"""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "pv": int(pwd_ver),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.secret, algorithm=settings.jwt_algorithm)


def decode_token_payload(token: str) -> dict | None:
    """解码并校验 JWT，返回载荷字典，失败返回 None。"""
    try:
        return jwt.decode(token, settings.secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None


def decode_token(token: str) -> str | None:
    """从令牌中取出用户 id，无效返回 None。"""
    payload = decode_token_payload(token)
    if not payload:
        return None
    sub = payload.get("sub")
    return str(sub) if sub else None


async def get_pwd_ver(session: AsyncSession, user_id: str) -> int:
    """读该用户的密码版本号；没有记录视为 0（老库兼容）。"""
    from lib.models import Setting

    row = (await session.execute(
        select(Setting).where(Setting.user_id == user_id, Setting.key == PWD_VER_KEY)
    )).scalar_one_or_none()
    try:
        return int(row.value) if row and row.value else 0
    except ValueError:
        return 0


async def bump_pwd_ver(session: AsyncSession, user_id: str) -> int:
    """改密时递增版本号，返回新值。"""
    from lib.models import Setting

    row = (await session.execute(
        select(Setting).where(Setting.user_id == user_id, Setting.key == PWD_VER_KEY)
    )).scalar_one_or_none()
    new = 1
    if row is None:
        session.add(Setting(user_id=user_id, key=PWD_VER_KEY, value="1"))
    else:
        try:
            new = int(row.value or 0) + 1
        except ValueError:
            new = 1
        row.value = str(new)
    return new


async def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    """鉴权依赖：校验令牌与密码版本，返回当前用户或抛 401。"""
    if not token:
        # 开源单机免登录：无 token 时自动落到本机 admin，不拆后端 owner/is_admin 体系
        if settings.no_login:
            local = (await session.execute(
                select(User).where(User.is_admin.is_(True)).order_by(User.id)
            )).scalars().first()
            if local is not None:
                return local
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录")
    payload = decode_token_payload(token)
    user_id = str(payload.get("sub")) if payload and payload.get("sub") else ""
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已失效")
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    # 密码改过 → 之前签发的 token 全部作废（审查 P2 #4）
    if int(payload.get("pv") or 0) != await get_pwd_ver(session, user_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="密码已修改，请重新登录",
        )
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """仅管理员可用的依赖（全局 AI 通道管理等管理面接口）。

    2026-12-08 外测前补齐：/api/ai-channels/* 上游管理路由原来裸挂，
    匿名/普通账号都能读写；现在由挂载处统一挂上本依赖。
    """
    if not bool(getattr(user, "is_admin", False)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有管理员能管理 AI 通道",
        )
    return user


async def get_user_or_require_password_change(
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    """强制改密闸门（豆包审查 ⑥：后端强制，不靠前端自觉）。

    仍在用默认/初始密码时，除「改密」与「查状态」相关接口外，一律 403。
    这样即使 UI 上的「稍后」按钮被绕过，也调不动业务接口。

    注：实际拦截由 app 层中间件 password_gate_middleware 统一执行；
    此依赖保留供特殊路由显式使用。
    """
    from lib.models import Setting

    path = request.url.path
    ALLOW = ("/api/auth/", "/api/health", "/api/version")
    if any(path.startswith(p) for p in ALLOW):
        return user

    row = (await session.execute(
        select(Setting).where(Setting.user_id == user.id, Setting.key == PWD_CHANGED_KEY)
    )).scalar_one_or_none()
    if row is not None and row.value == "1":
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="首次使用请先修改初始密码",
    )


async def ensure_default_user(session: AsyncSession) -> None:
    """首次启动创建管理员账号。

    安全（豆包审查 ⑥）：不再硬编码 admin/admin。
    - 优先读环境变量 MOAN_ADMIN_PASSWORD
    - 否则生成 16 位随机密码，写入 data/首次登录密码.txt 并打日志
    - 账号本身仍是 admin，但密码只有本机能看到

    2026-12-03 修正：原来 `env == prod` 直接 return，导致**容器部署后没有任何账号、
    又关了注册 → 装好也进不去**（部署死锁）。现在 prod 同样建号，只是必须显式给密码
    或从落盘文件取；这比"没号可登"安全得多。
    """
    existing = (await session.execute(select(User).limit(1))).scalar_one_or_none()
    if existing is not None:
        return

    import os
    import secrets

    pwd = os.environ.get("MOAN_ADMIN_PASSWORD", "").strip()
    generated = False
    if not pwd:
        # 生成可读但随机的密码（避免混淆字符 0/O/1/l）
        alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        pwd = "".join(secrets.choice(alphabet) for _ in range(16))
        generated = True

    user = User(
        username="admin",
        password_hash=hash_password(pwd),
        display_name="本地管理员",
        is_admin=True,
    )
    session.add(user)
    await session.flush()
    # 明确标记「尚未改密」→ 服务端中间件会拦住业务接口
    from lib.models import Setting

    session.add(Setting(user_id=user.id, key=PWD_CHANGED_KEY, value="0"))
    await session.commit()

    if generated:
        # 落盘一份，让用户能在本机找到（不打印到可能有别人看的终端）
        try:
            p = settings.data_path / "首次登录密码.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                f"用户名：admin\n密码：{pwd}\n\n"
                f"首次登录后请立刻修改密码。（本文件由首次启动生成，改密后可删除）\n",
                encoding="utf-8", newline="\n",
            )
            os.chmod(p, 0o600) if os.name != "nt" else None
            logging.getLogger("novel.auth").warning(
                "已创建管理员账号 admin，初始密码见 %s（请首次登录后立即修改）", p)
        except Exception:
            logging.getLogger("novel.auth").warning(
                "已创建管理员账号 admin，初始密码：%s（请登录后立即修改）", pwd)


async def ensure_legacy_password_flagged(session: AsyncSession) -> int:
    """老库迁移：已有账号若仍能用默认 'admin' 登录，补写 password_changed=0，
    让服务端闸门强制其改密（豆包审查 ⑥：老库不能留默认密码后门）。

    返回被标记的账号数。
    """
    from lib.models import Setting

    flagged = 0
    users = (await session.execute(select(User))).scalars().all()
    for u in users:
        try:
            if not verify_password("admin", u.password_hash):
                continue
        except Exception:
            continue
        row = (await session.execute(
            select(Setting).where(Setting.user_id == u.id, Setting.key == PWD_CHANGED_KEY)
        )).scalar_one_or_none()
        if row is None:
            session.add(Setting(user_id=u.id, key=PWD_CHANGED_KEY, value="0"))
        elif row.value == "1":
            row.value = "0"   # 密码仍是默认 → 重新要求改
        else:
            continue
        flagged += 1
    if flagged:
        await session.commit()
        logging.getLogger("novel.auth").warning(
            "%d 个账号仍在使用默认密码 admin，已要求强制改密", flagged)
    return flagged
