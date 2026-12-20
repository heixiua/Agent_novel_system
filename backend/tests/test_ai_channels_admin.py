"""P1-03：AI 通道网关安全加固（admin 校验 / 随机管理口令 / 单机回环 / 明文告警）。"""
from __future__ import annotations

import asyncio
import logging
import os
from types import SimpleNamespace


def _mk_regular_user(client) -> dict:
    uname = "plain" + os.urandom(3).hex()
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": "Plain#2026x", "display_name": "p"})
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    return {"Authorization": "Bearer " + tok}


def test_ai_channels_routes_reject_non_admin(client, auth):
    """用例 a：普通登录用户访问 ai_channels 所有路由 → 403。"""
    H2 = _mk_regular_user(client)
    cases = [
        ("GET", "/api/ai-channels-mine", None),
        ("POST", "/api/ai-channels-mine/accounts/check-all", None),
        ("POST", "/api/ai-channels-mine/login", {"password": "x"}),
        ("POST", "/api/ai-channels-mine/accounts", {"provider": "cantrust", "name": "n"}),
        ("POST", "/api/ai-channels-mine/accounts/login", {"account_id": "acc-1"}),
        ("GET", "/api/ai-channels-mine/accounts/login-state?account_id=acc-1", None),
        ("POST", "/api/ai-channels-mine/set-key",
         {"provider": "cantrust", "name": "n", "key": "ctai_fake"}),
    ]
    for method, url, body in cases:
        r = client.request(method, url, json=body, headers=H2)
        assert r.status_code in (401, 403), f"{method} {url} 普通用户不应通过：{r.status_code} {r.text}"
        assert r.status_code == 403, f"{method} {url} 期望 403，实际 {r.status_code}"


def test_ai_channels_routes_allow_admin(client, auth, monkeypatch):
    """用例 b：admin 访问通过鉴权（未挂网关时 overview 正常返回 enabled=false，写路由到 503 而非 401/403）。"""
    from server.services import web_ai_gateway as G

    monkeypatch.setattr(G, "is_mounted", lambda: False)
    r = client.get("/api/ai-channels-mine", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["enabled"] is False

    w = client.post("/api/ai-channels-mine/set-key",
                    json={"provider": "cantrust", "name": "n", "key": "ctai_x"}, headers=auth)
    assert w.status_code == 503, w.text
    assert "AI 通道未启用" in w.text


def test_gateway_admin_password_is_random_on_first_start(tmp_path):
    """用例 c：网关管理口令不再默认字面 admin；首次启动生成随机口令并落盘，admin 直连失败。"""
    import datetime
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from webai2api.admin_api import create_admin_router, ensure_admin_password
    from webai2api.store import Store

    store = Store(tmp_path / "gw" / "webai2api.db")
    logger = logging.getLogger("test.webai2api")
    app = FastAPI()
    app.include_router(create_admin_router(store, None, None, logger))

    stored = store.get_setting("admin_password", "")
    assert stored and stored != "admin"
    assert len(stored) >= 16
    pwd_file = store.db_path.parent / "admin_password.txt"
    assert pwd_file.is_file()
    file_text = pwd_file.read_text(encoding="utf-8")
    assert stored in file_text and "127.0.0.1" in file_text

    # 已存在非默认口令时不会二次轮换
    again, generated = ensure_admin_password(store, logger)
    assert again == stored and generated is False

    with TestClient(app) as c:
        bad = c.post("/admin/api/login", json={"password": "admin"})
        assert bad.status_code == 200, bad.text
        assert bad.json()["ok"] is False

        good = c.post("/admin/api/login", json={"password": stored})
        assert good.status_code == 200, good.text
        assert good.json()["ok"] is True
        assert good.json()["default_password"] is False

    # 老库里仍存字面 admin 时，启动即轮换
    legacy = Store(tmp_path / "gw_legacy" / "webai2api.db")
    legacy.set_setting("admin_password", "admin")
    rotated, gen = ensure_admin_password(legacy, logger)
    assert gen is True and rotated != "admin" and legacy.get_setting("admin_password") == rotated


def test_secret_store_plain_fallback_logs_warning(monkeypatch, caplog):
    """非 Windows/DPAPI 失败回退明文时必须有显式告警日志（不打印明文）。"""
    from lib import secret_store

    monkeypatch.setattr(secret_store, "_win_crypt", lambda *a, **k: None)
    with caplog.at_level(logging.WARNING, logger="novel.secret_store"):
        enc = secret_store.encrypt("sk-sensitive-x")
    assert enc == "plain:sk-sensitive-x"
    assert secret_store.decrypt(enc) == "sk-sensitive-x"
    msgs = [r.getMessage() for r in caplog.records]
    assert any("明文存储" in m and "已知风险" in m for m in msgs), msgs
    assert all("sk-sensitive-x" not in m for m in msgs), "日志不能泄露明文密钥"


def test_gateway_local_request_guard():
    """网关单机限定：只允许回环客户端 + 回环 Host，代理头/外网来源一律 403。"""
    from fastapi import HTTPException
    from starlette.requests import Request

    from server.services import web_ai_gateway as G

    def _req(client_host: str, host_hdr: str, extra=None):
        headers = [(b"host", host_hdr.encode())]
        for k, v in (extra or []):
            headers.append((k.encode(), v.encode()))
        scope = {
            "type": "http", "method": "GET", "path": "/api/ai-channels/state",
            "headers": headers, "client": (client_host, 12345),
            "scheme": "http", "server": ("127.0.0.1", 8770),
            "query_string": b"", "root_path": "",
        }
        return Request(scope)

    asyncio.run(G.require_local_request(_req("127.0.0.1", "127.0.0.1:8770")))
    asyncio.run(G.require_local_request(_req("::1", "[::1]:8770")))
    assert G._is_loopback("::ffff:127.0.0.1") is True
    assert G._is_loopback("192.168.1.9") is False

    for req in (
        _req("192.168.1.9", "192.168.1.9:8770"),
        _req("127.0.0.1", "evil.example.com:8770"),
        _req("127.0.0.1", "127.0.0.1:8770", extra=[("x-forwarded-for", "1.2.3.4")]),
    ):
        try:
            asyncio.run(G.require_local_request(req))
        except HTTPException as e:
            assert e.status_code == 403
            assert "127.0.0.1" in e.detail
        else:
            raise AssertionError("非本机请求必须被拒")