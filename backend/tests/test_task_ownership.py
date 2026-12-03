"""任务归属校验（豆包审查建议 3：跨用户任务不可读/改/续跑）。"""
from __future__ import annotations

import os


def _mk_other_user(client):
    """造第二个用户，返回其 token。"""
    uname = "other" + os.urandom(3).hex()
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": "Other#2026x", "display_name": "o"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_task_endpoints_reject_other_user(client, auth, book):
    """A 的任务，B 不能 get/patch/cancel/resume/retry/chain。"""
    bid = book["id"]
    r = client.post("/api/tasks", json={"kind": "iso_test", "book_id": bid, "payload": {}},
                    headers=auth)
    tid = r.json()["task"]["id"]

    other = _mk_other_user(client)
    H2 = {"Authorization": "Bearer " + other}

    # 读
    assert client.get(f"/api/tasks/{tid}", headers=H2).status_code == 404
    # 改
    assert client.patch(f"/api/tasks/{tid}", json={"progress": 99}, headers=H2).status_code == 404
    # 取消
    assert client.post(f"/api/tasks/{tid}/cancel", headers=H2).status_code == 404
    # 续跑
    assert client.post(f"/api/tasks/{tid}/resume", headers=H2).status_code in (400, 404)
    # 重跑
    assert client.post(f"/api/tasks/{tid}/retry", headers=H2).status_code in (400, 404)
    # 链条
    assert client.get(f"/api/tasks/{tid}/chain", headers=H2).status_code == 404

    # 本人仍然可以读
    assert client.get(f"/api/tasks/{tid}", headers=auth).status_code == 200


def test_task_list_does_not_leak_other_users(client, auth, book):
    """列表不带出别人书的任务。"""
    bid = book["id"]
    client.post("/api/tasks", json={"kind": "leak", "book_id": bid, "payload": {}}, headers=auth)

    other = _mk_other_user(client)
    H2 = {"Authorization": "Bearer " + other}
    r = client.get("/api/tasks?limit=200", headers=H2)
    assert r.status_code == 200
    mine = {b["id"] for b in client.get("/api/books", headers=H2).json()["books"]}
    for t in r.json()["tasks"]:
        if t["book_id"]:
            assert t["book_id"] in mine, f"串出他人任务 {t['id']}"


def test_create_task_rejects_other_book(client, auth, book):
    """不能在别人的书下建任务（2026-12-02 复核残留）。"""
    other = _mk_other_user(client)
    H2 = {"Authorization": "Bearer " + other}
    r = client.post("/api/tasks", json={"kind": "intrude", "book_id": book["id"], "payload": {}},
                    headers=H2)
    assert r.status_code == 404, r.text


def test_task_list_filters_before_limit(client, auth, book):
    """列表必须先在 SQL 过滤本人书，再 limit；否则别人的新任务会挤掉自己的。"""
    import os

    bid = book["id"]
    mine = client.post("/api/tasks", json={"kind": "mine", "book_id": bid, "payload": {}},
                       headers=auth).json()["task"]["id"]

    other = _mk_other_user(client)
    H2 = {"Authorization": "Bearer " + other}
    rb = client.post("/api/books", json={"name": "他人书" + os.urandom(3).hex(), "genre": "t"},
                     headers=H2)
    assert rb.status_code == 200, rb.text
    other_bid = (rb.json().get("book") or rb.json())["id"]
    for i in range(3):
        client.post("/api/tasks", json={"kind": f"other{i}", "book_id": other_bid, "payload": {}},
                    headers=H2)

    r = client.get("/api/tasks?limit=1", headers=auth)
    assert r.status_code == 200, r.text
    tasks = r.json()["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["id"] == mine, f"limit 之前没过滤本人书，拿到：{tasks}"
