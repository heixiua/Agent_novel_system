"""一键下一章 + 自动修复闭环（2026-12-07）。

不走真实模型：注入 fake 生成/质检/修稿，验证
- 第一稿 P1 → 自动修 1 轮 → 第二稿通过
- 自动写入第 2 章（文件 + 索引），不需要人工采纳
- 结果带 auto_adopted / repair_history
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _fake_model_ready(monkeypatch):
    """这些用例注入 fake LLM，不应被“本机没选模型”挡在 worker 外。"""
    from server.services import llm_service as L

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    monkeypatch.setattr(L, "generation_readiness", _ready)


def test_next_chapter_endpoint_submits_auto_apply(client, auth, book, monkeypatch):
    """接口层：下一章号、auto_apply、repair_rounds 都进 payload。"""
    from server.services import llm_service as L
    from server.services import task_worker as W

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    captured = {}

    async def _submit(kind, book_id, payload, timeout_s=0):
        captured.update({"kind": kind, "book_id": book_id, "payload": payload})
        return {"ok": True, "task_id": "fake-task"}

    monkeypatch.setattr(L, "generation_readiness", _ready)
    monkeypatch.setattr(W, "submit_async", _submit)

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "", "text": "第1章正文。"}, headers=auth)

    r = client.post(
        f"/api/books/{bid}/next-chapter/generate-async",
        json={"instruction": "写第2章", "check": True, "force": True, "repair_rounds": 2},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    assert r.json()["chapter"] == 2
    assert captured["kind"] == "generate_chapter"
    assert captured["payload"]["chapter"] == 2
    assert captured["payload"]["auto_apply"] is True
    assert captured["payload"]["repair_rounds"] == 2


def test_next_chapter_auto_card_when_no_instruction(client, auth, book, monkeypatch):
    """没有章纲卡、也没给指令：不再 400，入队先自动补卡（1A）+ 低字数扩写（2A）。"""
    from server.services import llm_service as L
    from server.services import task_worker as W

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    captured = {}

    async def _submit(kind, book_id, payload, timeout_s=1200):
        captured.update({"kind": kind, "book_id": book_id, "payload": payload})
        return {"ok": True, "task_id": "fake-task"}

    monkeypatch.setattr(L, "generation_readiness", _ready)
    monkeypatch.setattr(W, "submit_async", _submit)

    r = client.post(
        f"/api/books/{book['id']}/next-chapter/generate-async",
        json={"instruction": "", "check": True, "force": True, "repair_rounds": 2},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["auto_card"] is True
    assert body["expand_short"] is True
    assert captured["kind"] == "generate_chapter"
    assert captured["payload"]["auto_card"] is True
    assert captured["payload"]["expand_short"] is True


def test_next_chapter_auto_repair_and_apply(client, auth, book, monkeypatch):
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    calls = {"gen": 0, "check": 0, "repair": 0}
    from server.services import scene_sim_service as S
    good_text = "第2章正文。沈砚推开门，屋里没有人。他看见桌上有一封信。"

    def fake_generate(ctx, root, number, instruction="", model="", hooks=None, **kw):
        calls["gen"] += 1
        return {"ok": True, "text": "第2章坏稿。沈砚推开门，屋里没有人。",
                "model": "fake", "tier": "fake", "degraded": False,
                "scene_sim": {"scene_count": 1, "turn_count": 1, "pov": "沈砚"}}

    def fake_check(ctx, draft_text, model="", cancel_check=None):
        calls["check"] += 1
        if calls["check"] == 1:
            return {"ok": True, "pass": False, "p1_count": 1, "p2_count": 0,
                    "issues": [{"level": "P1", "type": "场景拍", "quote": "坏稿",
                                "why": "漏场景拍", "fix": "补一个动作"}],
                    "summary": "第一稿有硬伤"}
        return {"ok": True, "pass": True, "p1_count": 0, "p2_count": 0,
                "issues": [], "summary": "通过"}

    def fake_repair(ctx, draft_text, issues, model="", cancel_check=None):
        calls["repair"] += 1
        return {"ok": True, "text": good_text, "model": "fake", "tier": "fake"}

    def fake_gates(text, task, book_dir, book_slug, baseline="", **kw):
        return {"ok": True, "problems": [], "results": {
            "positive_check": {"ok": True, "result": []},
            "fanqie": {"ok": True, "result": []},
            "style_guard": {"ok": True},
            "word_range": {"ok": True},
        }, "all_available": True, "checks": {}, "passed": [], "failed": []}

    monkeypatch.setattr(S, "run_scene_sim", fake_generate)
    monkeypatch.setattr(L, "check_chapter", fake_check)
    monkeypatch.setattr(L, "repair_chapter", fake_repair)
    monkeypatch.setattr(G, "run_all", fake_gates)

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "写第2章", "idem_key": "",
        "auto_apply": True, "repair_rounds": 1, "structure": "full",
    }, timeout_s=60)
    assert r.get("ok"), r
    tid = r["task_id"]

    final = None
    for _ in range(40):
        time.sleep(0.5)
        task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final is not None, "任务没有结束"
    assert final["status"] == "succeeded", final
    result = __import__("json").loads(final["result"])
    assert result["auto_adopted"] is True, result
    assert result["repair_history"] and result["repair_history"][0]["ok"] is True
    assert result["machine_p1"] == 0, result
    assert calls == {"gen": 1, "check": 2, "repair": 1}, calls

    ch2 = root / "chapters" / "第02章.md"
    assert ch2.is_file(), "自动写入没有落盘"
    assert ch2.read_text(encoding="utf-8") == good_text
    listed = client.get(f"/api/books/{bid}/chapters", headers=auth).json()["chapters"]
    assert any(c["number"] == 2 for c in listed), listed


def test_next_chapter_p1_remains_does_not_write(client, auth, book, monkeypatch):
    """自动修 1 轮仍有 P1：草稿保留，但绝不自动写进正文。"""
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import scene_sim_service as S
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "第一章", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    def fake_generate(ctx, root, number, instruction="", model="", hooks=None, **kw):
        return {"ok": True, "text": "第2章坏稿。沈砚推开门。",
                "model": "fake", "tier": "fake", "degraded": False,
                "scene_sim": {"scene_count": 1, "turn_count": 1, "pov": "沈砚"}}

    def fake_check(ctx, draft_text, model="", cancel_check=None):
        return {"ok": True, "pass": False, "p1_count": 1, "p2_count": 0,
                "issues": [{"level": "P1", "type": "场景拍", "why": "仍漏场景拍"}],
                "summary": "仍有硬伤"}

    def fake_repair(ctx, draft_text, issues, model="", cancel_check=None):
        return {"ok": True, "text": "第2章修过仍有问题。沈砚推开门。",
                "model": "fake", "tier": "fake"}

    def fake_gates(text, task, book_dir, book_slug, baseline="", **kw):
        return {"ok": True, "problems": [], "results": {}, "all_available": True,
                "checks": {}, "passed": [], "failed": []}

    monkeypatch.setattr(S, "run_scene_sim", fake_generate)
    monkeypatch.setattr(L, "check_chapter", fake_check)
    monkeypatch.setattr(L, "repair_chapter", fake_repair)
    monkeypatch.setattr(G, "run_all", fake_gates)

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "写第2章", "idem_key": "",
        "auto_apply": True, "repair_rounds": 1, "structure": "full",
    }, timeout_s=60)
    assert r.get("ok"), r
    tid = r["task_id"]

    final = None
    for _ in range(40):
        time.sleep(0.5)
        task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final is not None and final["status"] == "succeeded", final
    result = __import__("json").loads(final["result"])
    assert result["auto_adopted"] is False, result
    assert result["auto_apply_blocked"] is True, result
    assert result["needs_attention"] is True, result
    assert not (root / "chapters" / "第02章.md").is_file(), "P1 未通过却自动写了正文"
    assert (root / "chapters" / "第01章.md").read_text(encoding="utf-8") == "第1章正文。"


def test_machine_p1_blocks_auto_apply(client, auth, book, monkeypatch):
    """LLM 质检说通过，但机检有 P1：仍不得自动写正文。"""
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "第一章", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    from server.services import scene_sim_service as S

    monkeypatch.setattr(S, "run_scene_sim", lambda ctx, root, number, instruction="", model="", hooks=None, **k: {
        "ok": True, "text": "第2章。沈砚推开门。", "model": "fake", "tier": "fake", "degraded": False,
        "scene_sim": {"scene_count": 1, "turn_count": 1, "pov": "沈砚"}})
    monkeypatch.setattr(L, "check_chapter", lambda *a, **k: {
        "ok": True, "pass": True, "p1_count": 0, "p2_count": 0, "issues": [], "summary": "通过"})
    monkeypatch.setattr(L, "repair_chapter", lambda *a, **k: {
        "ok": True, "text": "不应调用", "model": "fake", "tier": "fake"})
    monkeypatch.setattr(G, "run_all", lambda *a, **k: {
        "ok": True, "problems": [], "results": {
            "positive_check": {"ok": True, "result": [
                {"level": "P1", "kind": "章末像总结", "detail": "他知道，接下来..."}]},
            "fanqie": {"ok": True, "result": []},
        }, "all_available": True, "checks": {}, "passed": [], "failed": []})

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "写第2章", "idem_key": "",
        "auto_apply": True, "repair_rounds": 0, "structure": "full",
    }, timeout_s=60)
    assert r.get("ok"), r
    tid = r["task_id"]

    final = None
    for _ in range(40):
        time.sleep(0.5)
        task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final is not None and final["status"] == "succeeded", final
    result = __import__("json").loads(final["result"])
    assert result["auto_adopted"] is False, result
    assert result["auto_apply_blocked"] is True, result
    assert result["needs_attention"] is True, result
    assert result["machine_p1"] == 1, result
    assert not (root / "chapters" / "第02章.md").is_file(), "机检 P1 却自动写了正文"


def test_machine_unavailable_blocks_auto_apply(client, auth, book, monkeypatch):
    """机检本身失败（不是 P1，而是没跑起来）：也不得自动写正文。"""
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "第一章", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    from server.services import scene_sim_service as S

    monkeypatch.setattr(S, "run_scene_sim", lambda ctx, root, number, instruction="", model="", hooks=None, **k: {
        "ok": True, "text": "第2章。沈砚推开门。", "model": "fake", "tier": "fake", "degraded": False,
        "scene_sim": {"scene_count": 1, "turn_count": 1, "pov": "沈砚"}})
    monkeypatch.setattr(L, "check_chapter", lambda *a, **k: {
        "ok": True, "pass": True, "p1_count": 0, "p2_count": 0, "issues": [], "summary": "通过"})
    monkeypatch.setattr(L, "repair_chapter", lambda *a, **k: {
        "ok": True, "text": "不应调用", "model": "fake", "tier": "fake"})
    monkeypatch.setattr(G, "run_all", lambda *a, **k: {
        "ok": False, "problems": ["正判据不可用：engine 加载失败"],
        "results": {}, "all_available": False, "checks": {}, "passed": [], "failed": []})

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "写第2章", "idem_key": "",
        "auto_apply": True, "repair_rounds": 0, "structure": "full",
    }, timeout_s=60)
    assert r.get("ok"), r
    tid = r["task_id"]

    final = None
    for _ in range(40):
        time.sleep(0.5)
        task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final is not None and final["status"] == "succeeded", final
    result = __import__("json").loads(final["result"])
    assert result["auto_adopted"] is False, result
    assert result["auto_apply_blocked"] is True, result
    assert result["needs_attention"] is True, result
    assert "机检" in result["auto_apply_note"], result
    assert not (root / "chapters" / "第02章.md").is_file(), "机检不可用却自动写了正文"

