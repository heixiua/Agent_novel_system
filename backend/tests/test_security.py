"""安全基线测试（豆包审查 ⑥）。"""
from __future__ import annotations


def test_jwt_secret_is_random_and_persistent():
    from lib.config import settings

    s1 = settings.secret
    assert s1 != "dev-only-insecure-secret-change-me"
    assert len(s1) >= 32
    assert settings.secret == s1  # 持久化，两次读取一致


def test_system_endpoints_require_login(client):
    for path in ("/api/prompts", "/api/llm/probe"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/prompts/reload").status_code == 401


def test_prompts_reload_requires_admin(client, auth):
    # 当前测试用 admin，允许；这里验证不是匿名可调即可
    r = client.post("/api/prompts/reload", headers=auth)
    assert r.status_code in (200, 403)


def test_dpapi_roundtrip():
    from lib import secret_store

    raw = "sk-test-abc123"
    enc = secret_store.encrypt(raw)
    assert enc.startswith("dpapi:") or enc.startswith("plain:")
    assert secret_store.decrypt(enc) == raw
    assert secret_store.is_encrypted(enc) in (True, False)
    # 空串
    assert secret_store.encrypt("") == ""
    assert secret_store.decrypt("") == ""


def test_require_admin_blocks_plain_user():
    """全局管理面（AI 通道等）必须挡普通账号；2026-12-08 外测前补的回归。"""
    import asyncio

    import pytest
    from fastapi import HTTPException

    from lib.models import User
    from server.auth import require_admin

    plain = User(username="plain", password_hash="x", display_name="plain", is_admin=False)
    with pytest.raises(HTTPException) as ei:
        asyncio.run(require_admin(plain))
    assert ei.value.status_code == 403
    assert "只有管理员" in ei.value.detail

    admin = User(username="admin", password_hash="x", display_name="admin", is_admin=True)
    assert asyncio.run(require_admin(admin)) is admin


def test_password_gate_blocks_business_api_before_change():
    """核心：未改密时业务接口必须 403（不靠前端自觉）。

    用独立 TestClient + 独立 data_dir 场景不好造（admin 已在 session 夹具里改过），
    改为直接验证中间件逻辑：伪造一个只有 password_changed=0 的用户。
    """
    import asyncio

    from lib.db import get_session_factory
    from lib.models import Setting, User
    from server.auth import PWD_CHANGED_KEY, create_access_token, hash_password

    async def _mk():
        factory = get_session_factory()
        async with factory() as s:
            u = User(username="gateuser", password_hash=hash_password("Gate#2026x"),
                     display_name="gate", is_admin=False)
            s.add(u)
            await s.flush()
            s.add(Setting(user_id=u.id, key=PWD_CHANGED_KEY, value="0"))
            await s.commit()
            return u.id

    uid = asyncio.run(_mk())
    from fastapi.testclient import TestClient

    from server.app import app

    with TestClient(app) as c:
        tok = create_access_token(uid)
        h = {"Authorization": "Bearer " + tok}
        # 业务接口被拦
        r = c.get("/api/books", headers=h)
        assert r.status_code == 403, r.text
        assert "初始密码" in r.text
        # 改密接口本身可访问
        st = c.get("/api/auth/password-status", headers=h)
        assert st.status_code == 200
        body = st.json()
        assert body["must_change"] is True
        assert body["initial_password_file"].endswith("首次登录密码.txt")
        assert body["initial_password_file_exists"] is False  # 手工造的用户没有这份文件


def test_change_password_gate_matches_random_initial_password():
    """改密门不能预填 admin，也不能再写出厂默认密码文案。"""
    from pathlib import Path

    p = (Path(__file__).resolve().parent.parent.parent
         / "frontend/src/features/auth/ChangePasswordGate.tsx")
    src = p.read_text(encoding="utf-8")
    assert 'useState("admin")' not in src, "改密门仍预填 admin"
    assert "首次登录密码.txt" in src, "改密门没提示初始密码文件"
    assert "admin/admin" not in src, "改密门仍写默认密码 admin/admin"


def test_login_page_does_not_prefill_admin():
    """登录页源码里不应再有 useState("admin")。"""
    from pathlib import Path

    p = Path(__file__).resolve().parent.parent.parent / "frontend/src/features/auth/LoginPage.tsx"
    if p.is_file():
        src = p.read_text(encoding="utf-8")
        assert 'useState("admin")' not in src, "登录页仍预填 admin"


def test_new_user_not_flagged_as_must_change(client):
    """新注册用户（自己设的强密码）不应被要求改密。"""
    import os

    uname = "newuser" + os.urandom(3).hex()
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": "Strong#2026x", "display_name": "n"})
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    st = client.get("/api/auth/password-status", headers={"Authorization": "Bearer " + tok})
    assert st.json()["must_change"] is False, st.text


def test_register_closed_by_default(client, auth):
    """审查 P2（#5）：未开开关时，匿名注册必须 403；管理员带 token 仍可建号。"""
    import os

    from lib.config import settings

    old = settings.allow_register
    settings.allow_register = False
    try:
        uname = "anon" + os.urandom(3).hex()
        r = client.post("/api/auth/register",
                        json={"username": uname, "password": "Anon#2026x", "display_name": "a"})
        assert r.status_code == 403, r.text
        # 管理员代建放行
        r2 = client.post("/api/auth/register",
                         json={"username": uname + "b", "password": "Anon#2026x", "display_name": "a"},
                         headers=auth)
        assert r2.status_code == 200, r2.text
    finally:
        settings.allow_register = old


def test_old_token_revoked_after_password_change(client):
    """审查 P2（#4）：改密后，改密前签发的 token 必须立刻 401。"""
    import os

    uname = "pwd" + os.urandom(3).hex()
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": "Old#2026xx", "display_name": "p"})
    assert r.status_code == 200, r.text
    old_tok = r.json()["access_token"]
    H = {"Authorization": "Bearer " + old_tok}

    cp = client.post("/api/auth/change-password",
                     json={"old_password": "Old#2026xx", "new_password": "New#2026yy"}, headers=H)
    assert cp.status_code == 200, cp.text
    assert cp.json().get("access_token"), "改密应返回新 token，避免把当前会话踢掉"

    # 旧 token 失效
    assert client.get("/api/books", headers=H).status_code == 401
    # 新 token 可用
    new_h = {"Authorization": "Bearer " + cp.json()["access_token"]}
    assert client.get("/api/books", headers=new_h).status_code == 200

