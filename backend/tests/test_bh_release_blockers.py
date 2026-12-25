"""上线前独立核查 B1 回归：文档端点默认关闭，匿名不可读。"""

from __future__ import annotations


def test_anonymous_docs_endpoints_are_404(client):
    """默认配置下匿名请求 /docs、/redoc、/openapi.json 必须全部 404。"""
    for path in ("/docs", "/redoc", "/openapi.json"):
        resp = client.get(path)
        assert resp.status_code == 404, (path, resp.status_code, resp.text[:200])


def test_app_docs_urls_disabled_by_default(monkeypatch):
    """显式核对 FastAPI 实例没有挂载文档路由。"""
    monkeypatch.delenv("MOAN_DOCS_ENABLED", raising=False)
    from server.app import app

    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None


def test_docs_url_options_disabled_by_default(monkeypatch):
    """不设 MOAN_DOCS_ENABLED 时三个端点配置均为 None。"""
    monkeypatch.delenv("MOAN_DOCS_ENABLED", raising=False)
    from server.app import docs_url_options

    assert docs_url_options() == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }


def test_docs_url_options_enabled_by_env(monkeypatch):
    """MOAN_DOCS_ENABLED=1 时可按 env 显式开启三个文档端点。"""
    monkeypatch.setenv("MOAN_DOCS_ENABLED", "1")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from server.app import docs_url_options

    options = docs_url_options()
    assert options == {
        "docs_url": "/docs",
        "redoc_url": "/redoc",
        "openapi_url": "/openapi.json",
    }
    probe = FastAPI(**options)

    @probe.get("/ping")
    def ping():
        return {"ok": True}

    with TestClient(probe) as c:
        assert c.get("/docs").status_code == 200
        assert c.get("/redoc").status_code == 200
        assert c.get("/openapi.json").status_code == 200