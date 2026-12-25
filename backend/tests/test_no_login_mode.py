"""免登录模式（开源单机默认）契约测试。

注意：conftest 在测试进程设 MOAN_NO_LOGIN=0 以保住既有登录态断言，
本文件用 monkeypatch 临时打开 no_login 单独验证。
"""
from __future__ import annotations


def test_no_login_mode_authed_without_token(client, monkeypatch):
    from lib.config import settings

    monkeypatch.setattr(settings, "no_login", True)
    r = client.get("/api/auth/mode")
    assert r.status_code == 200 and r.json()["no_login"] is True

    me = client.get("/api/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["user"]["is_admin"] is True

    books = client.get("/api/books")
    assert books.status_code == 200, books.text

    pwd = client.get("/api/auth/password-status")
    assert pwd.status_code == 200 and pwd.json()["must_change"] is False


def test_no_login_mode_can_be_disabled(client, monkeypatch):
    from lib.config import settings

    monkeypatch.setattr(settings, "no_login", False)
    assert client.get("/api/auth/mode").json()["no_login"] is False
    assert client.get("/api/auth/me").status_code == 401
