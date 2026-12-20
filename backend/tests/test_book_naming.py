"""阶段M：命名器（本地诗词典故库 + AI 扩展）测试——只读不写盘、候选带出处。"""
from __future__ import annotations

import os


def _install_fake_llm(monkeypatch, text: str, captured: dict | None = None):
    from server.services import llm_service as L

    async def fake_resolve_model(user_id, role):
        return "fake-name-model"

    async def fake_resolve_temp(user_id, role):
        return None

    def fake_chat(role, messages, **kwargs):
        if captured is not None:
            captured["role"] = role
            captured["messages"] = messages
            captured["kwargs"] = kwargs
        return {"ok": True, "text": text, "model": "fake-name-model", "tier_used": "fake"}

    monkeypatch.setattr(L, "resolve_model_for_role", fake_resolve_model)
    monkeypatch.setattr(L, "resolve_temperature_for_role", fake_resolve_temp)
    monkeypatch.setattr(L, "_chat", fake_chat)


def _chars_in_order(given: str, quote: str) -> bool:
    pos = -1
    for ch in given:
        pos = quote.find(ch, pos + 1)
        if pos < 0:
            return False
    return True


def test_local_library_has_at_least_200_sourced_names_and_valid_quotes():
    from server.services import naming_service as N

    entries = N.load_entries()
    assert len(entries) >= 200
    assert N.library_stats()["total"] >= 200
    kinds = {e["kind"] for e in entries}
    assert {"角色", "势力", "功法", "金手指", "地名"} <= kinds
    for e in entries:
        assert e["name"] and e["from"] and e["quote"]
        assert "《" in e["from"] and "》" in e["from"]
        assert e["gender"] in ("男", "女", "中性")
        given = e["given"] if e["kind"] == "角色" else e["name"]
        assert len(given) == 2, e
        assert _chars_in_order(given, e["quote"]), f"{e['name']} 的双字不在原句中：{e['quote']}"
    # 三类性别都有实际可用候选
    for g in ("男", "女", "中性"):
        assert len(N.local_candidates(kind="角色", gender=g, limit=12)) == 12
    for kind in ("势力", "功法", "金手指", "地名"):
        rows = N.local_candidates(kind=kind, limit=12)
        assert len(rows) == 12
        assert all(r["kind"] == kind and r["source"] == "local" and r["from"] and r["quote"] for r in rows)


def test_local_filter_by_kind_and_gender_and_preference():
    from server.services import naming_service as N

    female = N.local_candidates(kind="角色", gender="女", limit=12)
    assert len(female) == 12 and all(r["gender"] == "女" for r in female)
    male = N.local_candidates(kind="角色", gender="男", limit=12)
    assert len(male) == 12 and all(r["gender"] == "男" for r in male)
    # 偏好命中排序：偏好「雪」时首位（或前列）应含雪
    picked = N.local_candidates(kind="角色", preference="雪", limit=12)
    assert any("雪" in (r["name"] + r["quote"] + r["from"]) for r in picked[:3])


def test_assist_names_local_returns_12_sourced_and_writes_nothing(client, auth, monkeypatch):
    from lib.config import settings
    from server.services import llm_service as L

    called = {"n": 0}

    def fail_chat(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("角色类且无偏好不应调用 AI")

    monkeypatch.setattr(L, "_chat", fail_chat)
    before_files = {str(p) for p in settings.data_path.rglob("*")} if settings.data_path.exists() else set()
    before_books = client.get("/api/books", headers=auth).json().get("books", [])

    r = client.post("/api/books/assist/names",
                    json={"kind": "角色", "genre": "古言", "gender": "女", "preference": ""},
                    headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True and data["kind"] == "角色"
    assert data["ai_triggered"] is False and data["ai_candidates"] == []
    assert data["prompt"] is None and data["model"] == ""
    cands = data["candidates"]
    assert len(cands) == 12
    for c in cands:
        assert c["name"] and c["from"] and c["quote"]
        assert c["gender"] == "女" and c["kind"] == "角色" and c["source"] == "local"
    assert "未写入" in data["note"]
    assert data["library"]["total"] >= 200
    assert called["n"] == 0

    after_files = {str(p) for p in settings.data_path.rglob("*")} if settings.data_path.exists() else set()
    after_books = client.get("/api/books", headers=auth).json().get("books", [])
    assert after_files == before_files, "命名接口不得写任何文件"
    assert [b["id"] for b in after_books] == [b["id"] for b in before_books], "命名接口不得建书"


def test_assist_names_preference_triggers_ai_expansion(client, auth, monkeypatch):
    from server.prompting.registry import get_prompt

    names = ["顾雪衣", "陆清霜", "沈寒舟", "谢知雪", "裴疏影", "苏晚照", "温子衿", "宋青黛", "晏清欢", "柳如烟"]
    raw = "\n".join(f"{i}. {n}｜清冷女剑修，读音利落" for i, n in enumerate(names, 1))
    captured: dict = {}
    _install_fake_llm(monkeypatch, raw, captured)

    r = client.post("/api/books/assist/names", json={
        "kind": "角色", "genre": "古言", "gender": "女", "preference": "清冷孤傲的女剑修",
    }, headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ai_triggered"] is True
    assert len(data["candidates"]) == 12  # 本地底稿不断档
    assert len(data["ai_candidates"]) == 10
    assert all(c["source"] == "ai" and c["selling_point"] for c in data["ai_candidates"])
    assert [c["name"] for c in data["ai_candidates"]] == names
    assert data["prompt"]["id"] == "book_generate_names" and data["prompt"]["version"] == "1"
    assert captured["messages"][0]["content"] == get_prompt("book_generate_names").render()
    assert "偏好：清冷孤傲的女剑修" in captured["messages"][1]["content"]
    assert "类别：角色" in captured["messages"][1]["content"]
    assert "题材：古言" in captured["messages"][1]["content"]
    assert "性别：女" in captured["messages"][1]["content"]


def test_assist_names_non_role_kind_triggers_ai(client, auth, monkeypatch):
    raw = "\n".join(f"{i}. 沧浪诀{i}|水系功法，适合寒潭修炼" for i in range(1, 9))
    captured: dict = {}
    _install_fake_llm(monkeypatch, raw, captured)

    r = client.post("/api/books/assist/names", json={"kind": "功法", "genre": "仙侠"}, headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["kind"] == "功法" and data["gender"] == ""
    assert data["ai_triggered"] is True
    assert len(data["candidates"]) == 12  # 本地「功法」12 条
    assert len(data["ai_candidates"]) == 8
    assert all(c["kind"] == "功法" and c["source"] == "ai" for c in data["ai_candidates"])
    assert "类别：功法" in captured["messages"][1]["content"]


def test_assist_names_invalid_kind_or_gender_returns_400_without_model_call(client, auth, monkeypatch):
    from server.services import llm_service as L

    called = {"n": 0}

    def fail_chat(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("非法参数不应调用模型")

    monkeypatch.setattr(L, "_chat", fail_chat)
    r = client.post("/api/books/assist/names", json={"kind": "不存在的类"}, headers=auth)
    assert r.status_code == 400 and "不支持的命名类型" in r.json().get("detail", "")
    r = client.post("/api/books/assist/names", json={"kind": "角色", "gender": "未知"}, headers=auth)
    assert r.status_code == 400 and "不支持的性别" in r.json().get("detail", "")
    assert called["n"] == 0


def test_assist_names_ai_failure_keeps_local_candidates(client, auth, monkeypatch):
    from server.services import llm_service as L

    def fake_chat(*args, **kwargs):
        return {"ok": False, "error": "boom"}

    monkeypatch.setattr(L, "_chat", fake_chat)
    r = client.post("/api/books/assist/names", json={
        "kind": "角色", "genre": "玄幻", "gender": "男", "preference": "少年剑客",
    }, headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["candidates"]) == 12
    assert data["ai_candidates"] == []
    assert "boom" in data["ai_error"] or "生成失败" in data["ai_error"]


def test_names_prompt_registered():
    from server.prompting.registry import get_prompt

    p = get_prompt("book_generate_names")
    assert p.version == "1"
    assert "8~12" in p.body
    assert "名字｜一句话卖点" in p.body
    assert "不要编造古诗出处" in p.body
    assert "姓+名" in p.body