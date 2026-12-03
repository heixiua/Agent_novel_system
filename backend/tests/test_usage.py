"""用量计量回归：账本写入、聚合、配额闸门、权限边界。

为什么这几条要测：用量是唯一将来能拿来收钱的口径，
口径错了比没口径更糟（少记=白送，多记=用户投诉）。
"""
from __future__ import annotations


def test_usage_record_and_summary(client, auth):
    from server.services import usage_service

    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]
    usage_service.record(uid, "writer", {
        "ok": True, "model": "test-model", "tier_used": "t1",
        "prompt_tokens": 1200, "completion_tokens": 800, "degraded": False,
    }, book_id="b1")

    r = client.get("/api/usage/summary?days=7", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"]["calls"] >= 1
    assert body["total"]["total_tokens"] >= 2000
    assert "test-model" in body["by_model"]
    assert body["by_model"]["test-model"]["prompt_tokens"] >= 1200


def test_usage_quota_default_off(client, auth):
    r = client.get("/api/usage/quota", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    # 默认不拦人：enabled=False，limit=0 表示不限
    assert body["enabled"] is False
    assert body["limit_tokens"] == 0
    assert body["exceeded"] is False


def test_usage_scope_all_requires_admin(client):
    # 造一个非管理员
    uname = "viewer_" + __import__("os").urandom(3).hex()
    reg = client.post("/api/auth/register", json={"username": uname, "password": "Viewer#2026"})
    assert reg.status_code == 200, reg.text
    tok = client.post("/api/auth/login", json={"username": uname, "password": "Viewer#2026"}).json()
    h = {"Authorization": "Bearer " + tok["access_token"]}
    r = client.get("/api/usage/summary?scope=all", headers=h)
    assert r.status_code == 403


def test_usage_requires_login(client):
    assert client.get("/api/usage/summary").status_code == 401
    assert client.get("/api/usage/quota").status_code == 401
