"""阶段E：自定义 Persona（人设注入顺序）+ 流程停点（pause_at / paused / continue）。"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path


def _me_id(client, auth) -> str:
    return client.get("/api/auth/me", headers=auth).json()["user"]["id"]


def test_persona_official_templates_crud_and_readback(client, auth, book):
    from lib.config import settings

    bid = book["id"]
    r = client.get(f"/api/books/{bid}/chat/personas", headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    ids = [p["id"] for p in data["personas"]]
    for oid in (
        "official_deai_master", "official_tomato_style", "official_zhihu_style",
        "official_golden_three", "official_blend_imitation",
    ):
        assert oid in ids, f"缺官方模板 {oid}"
    official = [p for p in data["personas"] if p["official"]]
    assert len(official) == 5
    assert data["agents"].get("deai") == "去AI味"
    assert data["agents"].get("assistant")

    # 落盘真源：storage/<user>/personas.json，读回核对
    pfile = settings.data_path / _me_id(client, auth) / "personas.json"
    assert pfile.is_file(), "personas.json 未落盘"
    raw = json.loads(pfile.read_text(encoding="utf-8"))
    assert len(raw["official"]) == 5

    # 官方模板不可改、不可删
    assert client.patch(f"/api/books/{bid}/chat/personas/official_deai_master",
                        json={"title": "想改官方"}, headers=auth).status_code == 400
    assert client.delete(f"/api/books/{bid}/chat/personas/official_deai_master",
                         headers=auth).status_code == 400

    # 新建自定义
    title = "我的去AI味-" + os.urandom(3).hex()
    c = client.post(f"/api/books/{bid}/chat/personas", json={
        "title": title, "prompt": "人设提示词ABC", "agents": ["deai"], "doc_ids": [],
    }, headers=auth)
    assert c.status_code == 200, c.text
    p = c.json()["persona"]
    assert p["official"] is False and p["agents"] == ["deai"]
    raw2 = json.loads(pfile.read_text(encoding="utf-8"))
    saved = next(x for x in raw2["custom"] if x["id"] == p["id"])
    assert saved["prompt"] == "人设提示词ABC" and saved["title"] == title

    # 改自定义
    u = client.patch(f"/api/books/{bid}/chat/personas/{p['id']}", json={
        "title": title + "改", "agents": ["deai", "assistant"],
    }, headers=auth)
    assert u.status_code == 200, u.text
    assert u.json()["persona"]["title"] == title + "改"
    assert u.json()["persona"]["agents"] == ["deai", "assistant"]
    raw3 = json.loads(pfile.read_text(encoding="utf-8"))
    assert any(x["id"] == p["id"] and x["title"] == title + "改" for x in raw3["custom"])

    # 复制官方 → 新自定义
    dup = client.post(f"/api/books/{bid}/chat/personas/official_deai_master/duplicate", headers=auth)
    assert dup.status_code == 200, dup.text
    dp = dup.json()["persona"]
    assert dp["official"] is False and dp["title"].startswith("去AI味大师")
    assert "去AI味大师" in dp["prompt"]

    # 清理自定义
    assert client.delete(f"/api/books/{bid}/chat/personas/{p['id']}", headers=auth).status_code == 200
    assert client.delete(f"/api/books/{bid}/chat/personas/{dp['id']}", headers=auth).status_code == 200
    raw4 = json.loads(pfile.read_text(encoding="utf-8"))
    assert all(x["id"] not in (p["id"], dp["id"]) for x in raw4["custom"])


def test_deai_persona_injection_order_and_log(client, auth, book, monkeypatch):
    """最小闭环：建 persona（绑定去AI味 + 关联文档）→ 用 deai 技能发消息 → 核对注入顺序与日志。"""
    from lib.config import settings
    from server.services import llm_service as L

    bid = book["id"]
    ar = client.post(f"/api/books/{bid}/assets", json={
        "kind": "setting", "name": "人设关联设定", "text": "关联文档正文MARK90",
    }, headers=auth)
    assert ar.status_code == 200, ar.text
    aid = ar.json()["asset"]["id"]

    c = client.post(f"/api/books/{bid}/chat/personas", json={
        "title": "去AI味定制-" + os.urandom(2).hex(),
        "prompt": "人设提示词MARK42",
        "agents": ["deai"],
        "doc_ids": [aid],
    }, headers=auth)
    assert c.status_code == 200, c.text
    pid = c.json()["persona"]["id"]

    s = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "注入顺序测试", "materials": {}},
                    headers=auth)
    assert s.status_code == 200, s.text
    sid = s.json()["session_id"]

    captured: dict = {}

    def fake_chat(role, messages, **kw):
        captured["system"] = messages[0]["content"]
        return {"ok": True, "text": "好的，只做减法。", "model": "fake-assistant", "task_id": ""}

    monkeypatch.setattr(L, "_chat", fake_chat)

    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages", json={
        "content": "对当前章做去AI味", "agent": "deai",
    }, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    log = body["injection_log"]
    assert log["order"] == ["persona", "agent_prompt", "docs"], log
    assert log["agent"] == "deai"
    assert log["persona_id"] == pid
    assert log["docs"] and log["docs"][0]["id"] == aid

    sys_text = captured["system"]
    # 顺序：人设（最前）→ Agent 原系统提示词 → 关联文档（末尾）
    i_persona = sys_text.index("人设提示词MARK42")
    i_agent = sys_text.index("小说创作工作台的 AI 助手")
    i_doc = sys_text.index("关联文档正文MARK90")
    assert i_persona < i_agent < i_doc, (i_persona, i_agent, i_doc)
    assert sys_text.startswith("## 人设（最前"), sys_text[:40]
    doc_idx = sys_text.index("## 关联文档（末尾附加")
    assert doc_idx > i_agent
    assert log["system_sha256"] == hashlib.sha256(sys_text.encode("utf-8")).hexdigest()

    # 注入日志落盘读回（storage/<user>/persona_injections.jsonl）
    log_file = settings.data_path / _me_id(client, auth) / "persona_injections.jsonl"
    assert log_file.is_file(), "注入顺序日志未落盘"
    last = json.loads(log_file.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert last["order"] == ["persona", "agent_prompt", "docs"]
    assert last["persona_id"] == pid and last["system_sha256"] == log["system_sha256"]

    # 会话顶栏标签同步为人设标题
    detail = client.get(f"/api/books/{bid}/chat/sessions/{sid}", headers=auth).json()
    assert detail["session"]["persona"] == c.json()["persona"]["title"]

    # 显式 persona_id 覆盖自动绑定（选官方番茄文风）
    r2 = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages", json={
        "content": "再发一条", "agent": "deai", "persona_id": "official_tomato_style",
    }, headers=auth)
    assert r2.status_code == 200, r2.text
    assert r2.json()["injection_log"]["persona_id"] == "official_tomato_style"
    assert r2.json()["injection_log"]["order"] == ["persona", "agent_prompt"]

    # 清理
    client.delete(f"/api/books/{bid}/chat/personas/{pid}", headers=auth)


def test_generate_pauses_at_check_and_continue_runs_to_end(client, auth, book, monkeypatch):
    """停点：worker 跑到 check 置 paused → 前端可见 → continue 从 check 接着跑完。"""
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import quota_service as Q
    from server.services import scene_sim_service as S

    async def fake_ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    async def fake_resolve(_uid, _role):
        return "fake-model"

    async def fake_quota(_s, _u):
        return None

    def fake_scene(ctx, root, number, instruction="", model="", hooks=None, **_kw):
        return {"ok": True, "text": "第1章正文草稿，足够长的一段测试文本。" * 30,
                "model": "fake-scene", "tier": "fake", "degraded": False,
                "scene_sim": {"scene_count": 1, "turn_count": 2, "pov": "沈砚"}}

    calls = {"check": 0}

    def fake_check(ctx, draft_text, model="", cancel_check=None):
        calls["check"] += 1
        return {"ok": True, "pass": True, "p1_count": 0, "p2_count": 0, "issues": [], "summary": "通过"}

    def fake_gates(text, task, book_dir, book_slug, baseline="", **kw):
        return {"ok": True, "problems": [], "results": {}, "all_available": True,
                "checks": {}, "passed": [], "failed": []}

    monkeypatch.setattr(L, "generation_readiness", fake_ready)
    monkeypatch.setattr(L, "resolve_model_for_role", fake_resolve)
    monkeypatch.setattr(L, "check_chapter", fake_check)
    monkeypatch.setattr(S, "run_scene_sim", fake_scene)
    monkeypatch.setattr(G, "run_all", fake_gates)
    monkeypatch.setattr(Q, "assert_quota", fake_quota)
    P.ensure_generation_worker()

    bid = book["id"]
    r = client.post(f"/api/books/{bid}/chapters/1/generate-async", json={
        "instruction": "写第一章", "pause_at": ["check"], "force": True, "structure": "full",
    }, headers=auth)
    assert r.status_code == 200, r.text
    tid = r.json()["task_id"]

    paused = None
    for _ in range(100):
        time.sleep(0.1)
        t = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if t["status"] in ("paused", "failed", "succeeded", "cancelled"):
            paused = t
            break
    assert paused is not None, "任务没有在超时内进入等待态"
    assert paused["status"] == "paused", paused
    assert paused["step"] == "check"
    assert calls["check"] == 0, "停在 check 前不应调用质检"
    res = json.loads(paused["result"])
    assert res["_paused"] is True and res["paused_at"] == "check"
    rel = res["draft"]
    assert rel.startswith("drafts/ch01_")
    assert paused["checkpoint"]["paused_at"] == "check"
    assert paused["checkpoint"]["draft"] == rel
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    assert (root / rel).is_file(), "暂停断点草稿没有落盘"

    # 事件流里有等待确认记录
    ev = client.get(f"/api/tasks/{tid}", headers=auth).json()["events"]
    assert any("等待作者确认" in e["message"] for e in ev), ev

    # 继续：新任务 pending → worker 从 check 接着跑
    c = client.post(f"/api/tasks/{tid}/continue", headers=auth)
    assert c.status_code == 200, c.text
    body = c.json()
    assert body["ok"] is True and body["paused_at"] == "check"
    assert body["queued"] is True, body
    new_tid = body["task"]["id"]
    assert new_tid != tid
    npay = body["task"]["payload"]
    assert npay["_resume_from_pause"] == "check"
    assert npay["_resume_draft"] == rel
    assert "check" not in (npay.get("pause_at") or [])

    done = None
    for _ in range(150):
        time.sleep(0.1)
        t = client.get(f"/api/tasks/{new_tid}", headers=auth).json()["task"]
        if t["status"] in ("failed", "succeeded", "cancelled", "paused"):
            done = t
            break
    assert done is not None and done["status"] == "succeeded", done
    assert calls["check"] == 1, "续跑应恰好跑一次质检"
    out = json.loads(done["result"])
    assert out["draft"] == rel and out["check_pass"] is True

    # 同一个 paused 任务不能重复继续（已有续跑分支）
    again = client.post(f"/api/tasks/{tid}/continue", headers=auth)
    assert again.status_code == 400, again.text


def test_pause_at_unknown_step_rejected(client, auth, book):
    bid = book["id"]
    r = client.post("/api/tasks", json={"kind": "x", "book_id": bid, "pause_at": ["nope"]}, headers=auth)
    assert r.status_code == 400

    t = client.post("/api/tasks", json={"kind": "x", "book_id": bid, "pause_at": ["check"]}, headers=auth)
    assert t.status_code == 200, t.text
    assert t.json()["task"]["payload"]["pause_at"] == ["check"]


def test_continue_rejects_non_paused_task(client, auth, book):
    bid = book["id"]
    r = client.post("/api/tasks", json={"kind": "x", "book_id": bid, "payload": {}}, headers=auth)
    tid = r.json()["task"]["id"]
    c = client.post(f"/api/tasks/{tid}/continue", headers=auth)
    assert c.status_code == 400, c.text