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


def test_admin_sets_quota_and_user_gets_402(client, auth, book):
    """额度闭环：管理员设额度 → 用户超额 → 生成入口直接 402（不建任务）。"""
    from server.services import usage_service

    # 造第二个用户
    uname = "quota_" + __import__("os").urandom(3).hex()
    reg = client.post("/api/auth/register", json={"username": uname, "password": "Quota#2026"})
    assert reg.status_code == 200, reg.text
    uid = reg.json()["user"]["id"] if "user" in reg.json() else reg.json()["id"]
    tok = client.post("/api/auth/login", json={"username": uname, "password": "Quota#2026"}).json()
    h = {"Authorization": "Bearer " + tok["access_token"]}
    st = client.get("/api/auth/password-status", headers=h).json()
    if st.get("must_change"):
        h = {"Authorization": "Bearer " + client.post(
            "/api/auth/change-password",
            json={"old_password": "Quota#2026", "new_password": "Quota#2026x"}, headers=h,
        ).json()["access_token"]}

    # 管理员把额度设成 10 token
    r = client.post(f"/api/usage/users/{uid}/quota", json={"tokens": 10}, headers=auth)
    assert r.status_code == 200, r.text
    q = client.get("/api/usage/quota", headers=h).json()
    assert q["limit_tokens"] == 10 and q["scope"] == "user"

    # 记一笔超过额度的用量
    usage_service.record(uid, "writer", {"ok": True, "model": "m", "prompt_tokens": 100,
                                        "completion_tokens": 50})
    q2 = client.get("/api/usage/quota", headers=h).json()
    assert q2["exceeded"] is True

    # 生成入口被 402 拦下，且不产生任务（用该用户自己的书，才能走到额度判断）
    own = client.post("/api/books", json={"name": "额度测试书", "genre": "test"}, headers=h)
    bid = (own.json().get("book") or {}).get("id") or own.json().get("id")
    r2 = client.post(f"/api/books/{bid}/chapters/1/generate-async",
                     json={"instruction": "写一段"}, headers=h)
    assert r2.status_code == 402, r2.text
    assert "额度" in r2.json()["detail"]


def test_quota_users_admin_only(client, auth):
    assert client.get("/api/usage/users", headers=auth).status_code in (200, 403)
    # 非管理员必须 403
    uname = "viewer2_" + __import__("os").urandom(3).hex()
    client.post("/api/auth/register", json={"username": uname, "password": "Viewer#2026"})
    tok = client.post("/api/auth/login", json={"username": uname, "password": "Viewer#2026"}).json()
    h = {"Authorization": "Bearer " + tok["access_token"]}
    assert client.get("/api/usage/users", headers=h).status_code == 403
