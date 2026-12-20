"""P2-07 + P2-08：登录限速 / health 去路径泄露 / base_url SSRF 防护。"""
from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _reset_login_rate_limit():
    from server.routers import auth as auth_router

    auth_router.reset_login_rate_limit()
    yield
    auth_router.reset_login_rate_limit()


def _mk_regular_user(client) -> tuple[str, str]:
    uname = "rl" + os.urandom(4).hex()
    pwd = "Plain#2026x"
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": pwd, "display_name": "r"})
    assert r.status_code == 200, r.text
    return uname, pwd


def test_login_rate_limit_blocks_after_5_failures_and_resets_on_success(client):
    """用例 a：同用户名 5 次错密后第 6 次 429；成功登录清零失败计数。"""
    from server.routers import auth as auth_router

    uname, pwd = _mk_regular_user(client)
    for i in range(5):
        r = client.post("/api/auth/login", json={"username": uname, "password": "Wrong#000"})
        assert r.status_code == 401, f"第 {i + 1} 次错密应 401：{r.status_code} {r.text}"
    r6 = client.post("/api/auth/login", json={"username": uname, "password": "Wrong#000"})
    assert r6.status_code == 429, r6.text
    assert "次数过多" in r6.json()["detail"]
    assert r6.headers.get("retry-after")

    # 成功登录清零：3 次失败 → 成功一次 → 再 4 次失败仍 401（若未清零则累计 7 次会 429）
    auth_router.reset_login_rate_limit()
    for _ in range(3):
        assert client.post("/api/auth/login",
                           json={"username": uname, "password": "Wrong#000"}).status_code == 401
    ok = client.post("/api/auth/login", json={"username": uname, "password": pwd})
    assert ok.status_code == 200, ok.text
    for i in range(4):
        r = client.post("/api/auth/login", json={"username": uname, "password": "Wrong#000"})
        assert r.status_code == 401, f"清零后第 {i + 1} 次应 401：{r.status_code} {r.text}"


def test_health_public_hides_paths_and_diagnostics_requires_admin(client, auth):
    """用例 b：/api/health 公开 200 且无绝对路径；diagnostics 普通用户 403、admin 200 含路径。"""
    from lib.config import settings
    from server.routers import auth as auth_router

    auth_router.reset_login_rate_limit()
    pub = client.get("/api/health")
    assert pub.status_code == 200, pub.text
    body = pub.json()
    assert body["ok"] is True
    for key in ("data_dir", "books_root", "engine_dir", "corpus_dir", "config_dir", "new_book_root"):
        assert key not in body, f"公开 health 不应返回路径字段 {key}"
    assert ":\\" not in pub.text
    assert "/root/" not in pub.text
    for p in (settings.data_path, settings.engine_path, settings.corpus_path, settings.config_path):
        assert str(p) not in pub.text, f"公开 health 泄露了绝对路径 {p}"
    for key in ("data_dir_exists", "engine_exists", "corpus_exists", "config_exists"):
        assert isinstance(body.get(key), bool), f"缺少布尔字段 {key}"

    # 普通用户 → 403
    uname = "diag" + os.urandom(4).hex()
    reg = client.post("/api/auth/register",
                      json={"username": uname, "password": "Plain#2026x", "display_name": "d"})
    assert reg.status_code == 200, reg.text
    h2 = {"Authorization": "Bearer " + reg.json()["access_token"]}
    denied = client.get("/api/health/diagnostics", headers=h2)
    assert denied.status_code in (401, 403), denied.text
    assert denied.status_code == 403

    # admin → 200 且含完整路径
    ok = client.get("/api/health/diagnostics", headers=auth)
    assert ok.status_code == 200, ok.text
    diag = ok.json()
    assert diag["data_dir"] == str(settings.data_path)
    assert diag["engine_dir"] == str(settings.engine_path)
    assert diag["corpus_dir"] == str(settings.corpus_path)
    assert diag["config_dir"] == str(settings.config_path)
    assert diag["ok"] is True


def test_check_base_url_ssrf_blocks_private_and_allows_loopback(monkeypatch):
    """用例 c：拒绝链路本地/内网；允许 127.0.0.1 与 ::1 本地模型；DNS 失败拒绝。"""
    from server.routers.user_settings import _check_base_url

    for url, must in [
        ("http://169.254.169.254/latest/meta-data", "169.254.169.254"),
        ("http://10.0.0.1/v1", "10.0.0.1"),
        ("http://192.168.1.1/v1", "192.168.1.1"),
        ("http://172.16.0.1/v1", "172.16.0.1"),
    ]:
        err = _check_base_url(url)
        assert err, f"{url} 应被拒绝"
        assert must in err and "已拒绝" in err, err
    err_link = _check_base_url("http://169.254.169.254/latest/meta-data")
    assert "链路本地" in err_link and "元数据" in err_link
    assert "内网" in _check_base_url("http://10.0.0.1/v1")

    assert _check_base_url("http://127.0.0.1:11434/v1") == ""
    assert _check_base_url("http://localhost:11434/v1") == ""
    assert _check_base_url("http://[::1]:11434/v1") == ""

    import socket

    def _fail(*a, **k):
        raise socket.gaierror("no dns")

    monkeypatch.setattr(socket, "getaddrinfo", _fail)
    err_dns = _check_base_url("https://no-such-host.example/v1")
    assert "无法解析" in err_dns and "已拒绝" in err_dns, err_dns


def test_health_smoke_contract_fields_kept(client):
    """用例 d：smoke 契约保持——/api/health 仍含 ok 与 data_dir_source。"""
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert "ok" in body and body["ok"] is True
    assert "data_dir_source" in body
    assert body["data_dir_source"] in ("DATA_DIR", "LOCALAPPDATA", "default")


def test_probe_does_not_follow_redirects():
    """补充：探测不跟随 3xx，避免重定向跳进内网/元数据地址。"""
    import api_client

    handler = api_client._NoRedirectHandler()
    assert handler.redirect_request(None, None, 302, "Found", {}, "http://169.254.169.254/") is None