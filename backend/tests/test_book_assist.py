"""阶段J：建书辅助（生成书名/简介候选）——迁移旧 gen_title/gen_intro，只返回候选不落盘。"""
from __future__ import annotations

import os


def _install_fake_llm(monkeypatch, text: str, captured: dict | None = None):
    from server.services import llm_service as L

    async def fake_resolve_model(user_id, role):
        if captured is not None:
            captured.setdefault("roles", []).append(role)
        return "fake-assist-model"

    async def fake_resolve_temp(user_id, role):
        return None

    def fake_chat(role, messages, **kwargs):
        if captured is not None:
            captured["role"] = role
            captured["messages"] = messages
            captured["kwargs"] = kwargs
        return {"ok": True, "text": text, "model": "fake-assist-model", "tier_used": "fake"}

    monkeypatch.setattr(L, "resolve_model_for_role", fake_resolve_model)
    monkeypatch.setattr(L, "resolve_temperature_for_role", fake_resolve_temp)
    monkeypatch.setattr(L, "_chat", fake_chat)


def test_assist_prompts_registered_and_migrated():
    from server.prompting.registry import get_prompt

    title = get_prompt("book_generate_title")
    intro = get_prompt("book_generate_intro")
    assert title.version == "1" and intro.version == "1"
    # 真源迁移：旧 workbench-legacy/prompting/assets/generate.py 的核心要求仍在
    assert "网文起名助手" in title.body
    assert "生成 5 个书名候选" in title.body
    assert "5 个要走不同路子" in title.body
    assert "网文简介助手" in intro.body
    assert "150~220" in intro.body
    assert "只输出 3 版简介正文" in intro.body


def test_assist_title_returns_5_candidates_and_writes_nothing(client, auth, monkeypatch):
    from lib.config import settings
    from server.prompting.registry import get_prompt
    from server.services import llm_service as L

    captured: dict = {}
    _install_fake_llm(
        monkeypatch,
        "1. 《骑缝》\n2. 缺页供词\n3. 刀说的那一行\n4. 抄书吏\n5. 最后一页",
        captured,
    )
    before_files = {str(p) for p in settings.data_path.rglob("*")} if settings.data_path.exists() else set()
    before_books = client.get("/api/books", headers=auth).json().get("books", [])

    r = client.post("/api/books/assist/title",
                    json={"brief": "抄书吏发现卷宗缺页，被卷入必死案子", "genre": "悬疑"},
                    headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True and data["kind"] == "title"
    assert data["candidates"] == ["骑缝", "缺页供词", "刀说的那一行", "抄书吏", "最后一页"]
    assert "未写入" in data["note"]
    assert data["prompt"]["id"] == "book_generate_title" and data["prompt"]["version"] == "1"
    # 走的是 system+user 的既有 AI 通道，prompt 来自注册表
    assert captured["role"] == "assistant"
    assert captured["messages"][0]["role"] == "system"
    assert captured["messages"][0]["content"] == get_prompt("book_generate_title").render()
    assert "题材：悬疑" in captured["messages"][1]["content"]
    assert "抄书吏发现卷宗缺页" in captured["messages"][1]["content"]

    after_files = {str(p) for p in settings.data_path.rglob("*")} if settings.data_path.exists() else set()
    after_books = client.get("/api/books", headers=auth).json().get("books", [])
    assert after_files == before_files, "assist 接口不得写任何文件"
    assert [b["id"] for b in after_books] == [b["id"] for b in before_books], "assist 接口不得建书"


def test_assist_intro_returns_3_candidates(client, auth, monkeypatch):
    long_a = "沈砚是档案房的抄书吏，誊到第十七页时发现骑缝差半毫米，底卷缺了一页，缺的正是死囚陆九翻供那一段。他借来库房钥匙对底卷，封柜浆糊还没干，柜子早有人开过。"
    long_b = "沈砚只会认墨，却在一本必死的案卷里数出三十二页缺了第十七页。他顺着纸毛找到东市纸铺，每一步都要拿现钱或人情去换。他查得越深，替他挡锁的人先挨了罚。"
    long_c = "抄书吏沈砚在死囚案卷里发现一页缺失，位置恰好是翻供那一段。他要在十日期限内补上那页，否则自己顶上自毁卷宗；补成了，又成了伪造。那页纸到底被谁抽走，柜门新换的牙模留了半个指印。"
    raw = f"1. {long_a}\n2. {long_b}\n3. {long_c}"
    captured: dict = {}
    _install_fake_llm(monkeypatch, raw, captured)

    r = client.post("/api/books/assist/intro",
                    json={"brief": "抄书吏替人抄供词，发现案卷缺页", "genre": "古代悬疑"},
                    headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True and data["kind"] == "intro"
    assert len(data["candidates"]) == 3
    assert data["candidates"][0] == long_a
    assert data["candidates"][1] == long_b
    assert data["candidates"][2] == long_c
    assert data["prompt"]["id"] == "book_generate_intro"
    assert "古代悬疑" in captured["messages"][1]["content"]


def test_assist_empty_brief_returns_400(client, auth, monkeypatch):
    from server.services import llm_service as L

    called = {"n": 0}

    def fail_chat(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("空 brief 不应调用模型")

    monkeypatch.setattr(L, "_chat", fail_chat)
    for path in ("/api/books/assist/title", "/api/books/assist/intro"):
        r = client.post(path, json={"brief": "   ", "genre": "悬疑"}, headers=auth)
        assert r.status_code == 400, r.text
        assert "请先填写" in r.json().get("detail", "")
    assert called["n"] == 0


def test_assist_parses_code_fence_and_unnumbered_lines(client, auth, monkeypatch):
    _install_fake_llm(monkeypatch, "```\n1. 甲书名\n2. 乙书名\n3. 丙书名\n4. 丁书名\n5. 戊书名\n```")
    r = client.post("/api/books/assist/title", json={"brief": "一个关于考成簿的故事"}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["candidates"] == ["甲书名", "乙书名", "丙书名", "丁书名", "戊书名"]


def test_one_click_accepts_optional_intro_as_premise_supplement(client, auth, monkeypatch):
    from server.routers import production as P
    from server.services import quota_service as Q
    from server.services import task_worker as W

    async def fake_ready(user_id, role="writer"):
        return {"ready": True}

    async def fake_quota(session, user):
        return None

    captured: dict = {}

    async def fake_submit(kind, book_id, payload, timeout_s=0):
        captured.update({"kind": kind, "book_id": book_id, "payload": payload})
        return {"ok": True, "task_id": "fake-assist-task"}

    monkeypatch.setattr(P, "_ensure_model_ready", fake_ready)
    monkeypatch.setattr(P, "ensure_generation_worker", lambda: None)
    monkeypatch.setattr(Q, "assert_quota", fake_quota)
    monkeypatch.setattr(W, "submit_async", fake_submit)

    name = f"测试简介书-{os.urandom(4).hex()}"
    r = client.post("/api/books/one-click", json={
        "name": name,
        "genre": "悬疑",
        "style": "冷峻",
        "premise": "一句话设定：抄书吏发现案卷缺页。",
        "intro": "这是人工确认后填入的简介正文。",
        "target_words": 100000,
    }, headers=auth)
    assert r.status_code == 200, r.text
    bid = r.json()["book"]["id"]
    try:
        assert captured["kind"] == "book_bootstrap"
        premise = captured["payload"]["premise"]
        assert "一句话设定：抄书吏发现案卷缺页。" in premise
        assert "【作品简介】" in premise
        assert "这是人工确认后填入的简介正文。" in premise
    finally:
        client.delete(f"/api/books/{bid}", headers=auth)