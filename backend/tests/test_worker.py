"""后台 worker 测试（豆包审查 ③）。"""
from __future__ import annotations

import time


def test_worker_registered_and_alive():
    from server.routers import production as P
    from server.services import task_worker as W

    P._register_runners_once()   # 懒注册（真实启动路径也会调）
    W.start_worker()
    st = W.status()
    assert st["alive"] is True
    assert "generate_chapter" in st["registered_kinds"]


def test_submit_returns_immediately(client, auth, book, monkeypatch):
    """提交即返回：不等 LLM。用不等生成结果的判断——只看响应时延。"""
    from server.services import llm_service as L
    from server.services import task_worker as W

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    async def _submit(kind, book_id, payload, timeout_s=0):
        return {"ok": True, "task_id": "fake-task"}

    monkeypatch.setattr(L, "generation_readiness", _ready)
    monkeypatch.setattr(W, "submit_async", _submit)
    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "", "text": "起始"}, headers=auth)

    t0 = time.time()
    r = client.post(f"/api/books/{bid}/chapters/1/generate-async",
                    json={"instruction": "写一句", "check": False}, headers=auth)
    elapsed = time.time() - t0

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert r.json()["task_id"] == "fake-task"
    assert elapsed < 5.0, f"提交耗时 {elapsed:.2f}s，不是「立即返回」"


def test_cancel_pending_task(client, auth, book):
    """取消任务：状态变 cancelled，幂等键释放。"""
    bid = book["id"]
    r = client.post("/api/tasks", json={"kind": "cancelme", "book_id": bid,
                                        "payload": {"idem_key": "k-cancel-test"}}, headers=auth)
    tid = r.json()["task"]["id"]
    c = client.post(f"/api/tasks/{tid}/cancel", headers=auth)
    assert c.status_code == 200, c.text
    assert c.json()["task"]["status"] == "cancelled"
    # 重复取消 → 400
    assert client.post(f"/api/tasks/{tid}/cancel", headers=auth).status_code == 400


def test_task_list_isolation(client, auth, book):
    """任务列表只返回本人书的任务。"""
    bid = book["id"]
    client.post("/api/tasks", json={"kind": "iso", "book_id": bid, "payload": {}}, headers=auth)
    r = client.get("/api/tasks?limit=100", headers=auth)
    assert r.status_code == 200
    books = {b["id"] for b in client.get("/api/books", headers=auth).json()["books"]}
    for t in r.json()["tasks"]:
        if t["book_id"]:
            assert t["book_id"] in books


def test_worker_timeout_marks_failed(client, auth):
    """超时任务必须被判定 failed（不是只记日志）。"""
    from server.services import task_worker as W

    def slow(payload, hooks):
        # 只比 timeout_s=2 长一点：避免超时任务在后续用例里继续占住单线程 worker
        time.sleep(4)
        return {"done": True}

    W.register("slow_test", slow)
    W.start_worker()
    r = W.submit("slow_test", "", {}, timeout_s=2)
    assert r["ok"] is True
    tid = r["task_id"]

    final = None
    for _ in range(25):
        time.sleep(1)
        t = client.get(f"/api/tasks/{tid}", headers=auth)
        if t.status_code == 200:
            task = t.json()["task"]
            if task["status"] in ("failed", "succeeded", "cancelled"):
                final = task
                break
    assert final is not None, "超时任务没有结束"
    assert final["status"] == "failed", f"期望 failed，实际 {final['status']}"
    assert "超时" in (final.get("error") or "")


def test_cancel_running_task_stops_before_draft(client, auth, book, monkeypatch):
    """运行中的任务取消：模型调用即使已经发出并返回，也不能落草稿、不能记 succeeded。

    2026-12-02 复核：原 async runner 只检查「生成前」，取消发生在生成期间时
    仍会写 drafts/ 并继续质检，用户白烧 token。这里注入一个 1 秒后才返回的
    fake 生成器，取消后断言 drafts/ 为空。
    """
    import threading
    from pathlib import Path

    from server.routers import production as P
    from server.services import llm_service as L
    from server.services import scene_sim_service as S
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "", "text": "起始"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]
    started = threading.Event()
    called = {"n": 0}

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    monkeypatch.setattr(L, "generation_readiness", _ready)

    def fake_generate(ctx, root, number, instruction="", model="", hooks=None, **kw):
        called["n"] += 1
        started.set()
        # 模拟：请求已经压到上游，取消不能收回，1 秒后才返回
        for _ in range(20):
            time.sleep(0.05)
        return {"ok": True, "text": "这段不该落盘", "model": "fake",
                "tier": "fake", "degraded": False,
                "scene_sim": {"scene_count": 1, "turn_count": 1, "pov": "沈砚"}}

    monkeypatch.setattr(S, "run_scene_sim", fake_generate)

    r = W.submit("generate_chapter", bid,
                 {"user_id": uid, "chapter": 1, "book_id": bid,
                  "instruction": "写一句", "idem_key": "", "structure": "full"},
                 timeout_s=30)
    assert r.get("ok"), r
    tid = r["task_id"]
    assert started.wait(5), "runner 没有开始生成"
    assert called["n"] == 1

    c = client.post(f"/api/tasks/{tid}/cancel", headers=auth)
    assert c.status_code == 200, c.text

    # 等 runner 从 fake 生成里返回并走完取消分支
    time.sleep(2.5)
    task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
    assert task["status"] == "cancelled", task

    drafts = list((root / "drafts").glob("*.json")) if (root / "drafts").is_dir() else []
    assert drafts == [], f"取消后仍落了草稿：{[p.name for p in drafts]}"
