"""P1-01：resume/retry 必须真正入队执行（不是只 commit 一条 pending 任务）。"""
from __future__ import annotations

import queue
import threading
import time


def _make_failed_task(client, auth, book, kind: str, payload: dict) -> str:
    r = client.post("/api/tasks", json={"kind": kind, "book_id": book["id"], "payload": payload},
                    headers=auth)
    assert r.status_code == 200, r.text
    tid = r.json()["task"]["id"]
    p = client.patch(f"/api/tasks/{tid}", json={"status": "failed", "error": "fake failure"},
                     headers=auth)
    assert p.status_code == 200, p.text
    return tid


def _wait_task(client, auth, tid: str, timeout_s: float = 15.0) -> dict:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        r = client.get(f"/api/tasks/{tid}", headers=auth)
        assert r.status_code == 200, r.text
        last = r.json()["task"]
        if last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"任务 {tid} 未在 {timeout_s}s 内结束：{last}")


def test_resume_enqueues_and_runs(client, auth, book):
    """用例 a：resume 创建的新任务入队并被 worker 真正执行完成。"""
    from server.services import task_worker as W

    kind = "resume_enq_test_a"
    marker = "resume-marker-a"
    done = threading.Event()
    seen = []

    def runner(payload, hooks):
        seen.append(payload)
        hooks.progress("draft", 50)
        done.set()
        return {"ok": True, "marker": payload.get("marker")}

    W.register(kind, runner)
    W.start_worker()

    old_tid = _make_failed_task(client, auth, book, kind, {"marker": marker, "keep": 7})
    r = client.post(f"/api/tasks/{old_tid}/resume", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["queued"] is True
    assert body["queue_error"] is None
    assert "重新入队" in body["note"]
    new_tid = body["task"]["id"]
    assert new_tid != old_tid
    assert body["task"]["status"] == "pending"

    assert done.wait(15), "resume 的新任务没有被 worker 执行"
    final = _wait_task(client, auth, new_tid)
    assert final["status"] == "succeeded", final
    assert final["progress"] == 100
    assert len(seen) == 1
    assert seen[0]["marker"] == marker
    assert seen[0]["keep"] == 7
    assert seen[0]["_resume_of"] == old_tid
    assert "_resume_at_progress" in seen[0]


def test_retry_enqueues_and_runs(client, auth, book):
    """用例 b：retry 创建的新任务入队并被 worker 真正执行完成。"""
    from server.services import task_worker as W

    kind = "resume_enq_test_b"
    marker = "retry-marker-b"
    done = threading.Event()
    seen = []

    def runner(payload, hooks):
        seen.append(payload)
        done.set()
        return {"ok": True, "marker": payload.get("marker")}

    W.register(kind, runner)
    W.start_worker()

    old_tid = _make_failed_task(client, auth, book, kind, {"marker": marker})
    r = client.post(f"/api/tasks/{old_tid}/retry", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["queued"] is True
    assert body["queue_error"] is None
    assert "重新入队" in body["note"]
    new_tid = body["task"]["id"]
    assert new_tid != old_tid

    assert done.wait(15), "retry 的新任务没有被 worker 执行"
    final = _wait_task(client, auth, new_tid)
    assert final["status"] == "succeeded", final
    assert len(seen) == 1
    assert seen[0]["marker"] == marker
    assert seen[0]["_retry_of"] == old_tid
    assert seen[0]["_resume_of"] == old_tid


def test_enqueue_existing_missing_task():
    """用例 c：不存在的 task_id 返回错误、不抛异常。"""
    from server.services import task_worker as W

    r = W.enqueue_existing("no-such-task-id-000")
    assert r["ok"] is False
    assert "不存在" in r["error"]


def test_enqueue_existing_queue_full_preserves_status(client, auth, book):
    """队列满时返回 {"ok": False, "error": "队列已满"}，不改任务状态（仍 pending）。"""
    from server.services import task_worker as W

    r = client.post("/api/tasks", json={"kind": "queue_full_test", "book_id": book["id"],
                                        "payload": {}}, headers=auth)
    assert r.status_code == 200, r.text
    tid = r.json()["task"]["id"]

    def _full(_tid):
        raise queue.Full

    orig_put = W._QUEUE.put_nowait
    W._QUEUE.put_nowait = _full
    try:
        res = W.enqueue_existing(tid)
    finally:
        W._QUEUE.put_nowait = orig_put
    assert res == {"ok": False, "error": "队列已满"}
    t = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
    assert t["status"] == "pending"


def test_resume_reports_queue_failure_and_keeps_pending(client, auth, book, monkeypatch):
    """入队失败时响应如实给出 queued=false / queue_error，新任务仍落库为 pending。"""
    from server.services import task_worker as W

    monkeypatch.setattr(W, "enqueue_existing", lambda _tid: {"ok": False, "error": "队列已满"})
    old_tid = _make_failed_task(client, auth, book, "resume_enq_test_fail", {"marker": "f"})
    r = client.post(f"/api/tasks/{old_tid}/resume", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["queued"] is False
    assert body["queue_error"] == "队列已满"
    assert "pending" in body["note"]
    new_tid = body["task"]["id"]
    t = client.get(f"/api/tasks/{new_tid}", headers=auth).json()["task"]
    assert t["status"] == "pending"