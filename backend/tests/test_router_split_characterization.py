"""P2-03 拆文件前的特征测试：记录 production / assets 公开路由的现有行为。

只验证 HTTP 状态码 + 响应结构与关键字段；不调真实模型。
模块级不 import lib.*/server.*，仅在函数内 import。
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def _root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    book = d.get("book") or d
    return Path(book["content_root"])


def _fake_ready_task_submit(monkeypatch):
    from server.services import llm_service as L
    from server.services import task_worker as W

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    captured: dict = {}

    async def _submit(kind, book_id, payload, timeout_s=0):
        captured.clear()
        captured.update({"kind": kind, "book_id": book_id, "payload": payload,
                         "timeout_s": timeout_s})
        return {"ok": True, "task_id": "fake-split-task"}

    monkeypatch.setattr(L, "generation_readiness", _ready)
    monkeypatch.setattr(W, "submit_async", _submit)
    monkeypatch.setattr(W, "start_worker", lambda: None)
    return captured


def test_production_adopt_route_contract(client, auth, book):
    """production：POST /drafts/{name}/adopt 响应结构与状态落库不变。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    d = root / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    text = "第1章正文。周砚合上册页。"
    (d / "ch01_char.json").write_text(json.dumps({
        "chapter": 1, "title": "第一章", "text": text,
        "check": {"pass": True, "p1_count": 0, "p2_count": 0},
    }, ensure_ascii=False), encoding="utf-8")

    r = client.post(f"/api/books/{bid}/drafts/ch01_char.json/adopt", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("ok", "adopted_to", "word_count", "chapter", "check_pass", "status",
                "archive", "assets_sync", "ledger_sync", "character_memory",
                "new_entities", "words_over_limit", "length_warning"):
        assert key in body, f"adopt 响应缺字段 {key}: {body}"
    assert body["ok"] is True
    assert body["adopted_to"] == "chapters/第01章.md"
    assert body["chapter"] == 1
    assert body["check_pass"] is True and body["status"] == "sealed"
    assert body["word_count"] > 0
    assert (root / "chapters" / "第01章.md").read_text(encoding="utf-8") == text


def test_production_generate_async_route_contract(client, auth, book, monkeypatch):
    """production：POST /chapters/{n}/generate-async 入队响应与 payload 不变。"""
    captured = _fake_ready_task_submit(monkeypatch)
    bid = book["id"]
    r = client.post(f"/api/books/{bid}/chapters/1/generate-async",
                    json={"instruction": "写第一章", "check": True, "force": True,
                          "repair_rounds": 1, "scene_sim": True}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"ok", "task_id", "poll", "note"}
    assert body["ok"] is True and body["task_id"] == "fake-split-task"
    assert body["poll"] == "/api/tasks/fake-split-task"
    assert captured["kind"] == "generate_chapter"
    assert captured["book_id"] == bid
    assert captured["payload"]["chapter"] == 1
    assert captured["payload"]["instruction"] == "写第一章"
    assert captured["payload"]["repair_rounds"] == 1
    assert captured["payload"]["scene_sim"] is True

    # scene-sim 显式入口复用同一链路，返回结构一致
    r2 = client.post(f"/api/books/{bid}/chapters/1/scene-sim",
                     json={"instruction": "写第一章", "check": True, "force": True},
                     headers=auth)
    assert r2.status_code == 200, r2.text
    assert set(r2.json()) >= {"ok", "task_id", "poll", "note"}
    assert captured["payload"]["scene_sim"] is True


def test_production_next_chapter_route_contract(client, auth, book, monkeypatch):
    """production：POST /next-chapter/generate-async 定位下一章 + auto_card/expand_short。"""
    captured = _fake_ready_task_submit(monkeypatch)
    bid = book["id"]
    r = client.post(f"/api/books/{bid}/next-chapter/generate-async",
                    json={"instruction": "写下一章", "check": True, "force": True,
                          "repair_rounds": 2, "scene_sim": True}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"ok", "task_id", "chapter", "auto_card", "expand_short", "poll", "note"}
    assert body["ok"] is True and body["chapter"] == 1
    assert body["auto_card"] is True and body["expand_short"] is True
    assert captured["kind"] == "generate_chapter"
    assert captured["payload"]["chapter"] == 1
    assert captured["payload"]["auto_apply"] is True
    assert captured["payload"]["auto_card"] is True
    assert captured["payload"]["expand_short"] is True
    assert captured["payload"]["repair_rounds"] == 2


def test_assets_list_detail_relations_search_contract(client, auth, book):
    """assets：列表/详情/关系增删查/跨章检索响应结构不变。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    a1 = client.post(f"/api/books/{bid}/assets", headers=auth, json={
        "kind": "place", "name": "雨夜城", "summary": "常年下雨",
        "text": "# 雨夜城\n\n常年下雨。\n", "tags": ["城"],
    })
    assert a1.status_code == 200, a1.text
    b1 = a1.json()
    assert b1["ok"] is True
    asset = b1["asset"]
    for key in ("id", "kind", "name", "rel_path", "summary", "hidden_from_ai",
                "reveal_volume", "aliases", "tags", "attributes", "updated_at"):
        assert key in asset, f"asset 缺字段 {key}: {asset}"
    assert asset["kind"] == "place" and asset["name"] == "雨夜城"
    assert asset["rel_path"] == "canon/place/雨夜城.md"
    aid = asset["id"]

    a2 = client.post(f"/api/books/{bid}/assets", headers=auth, json={
        "kind": "character", "name": "周砚", "summary": "主角"})
    assert a2.status_code == 200, a2.text
    aid2 = a2.json()["asset"]["id"]

    listed = client.get(f"/api/books/{bid}/assets", headers=auth)
    assert listed.status_code == 200, listed.text
    lb = listed.json()
    assert set(lb) >= {"ok", "assets", "counts"}
    assert lb["ok"] is True
    assert any(x["id"] == aid for x in lb["assets"])
    assert lb["counts"].get("place", 0) >= 1 and lb["counts"].get("character", 0) >= 1

    filt = client.get(f"/api/books/{bid}/assets?kind=place", headers=auth)
    assert filt.status_code == 200, filt.text
    assert all(x["kind"] == "place" for x in filt.json()["assets"])

    detail = client.get(f"/api/books/{bid}/assets/{aid}", headers=auth)
    assert detail.status_code == 200, detail.text
    db = detail.json()
    for key in ("ok", "asset", "text", "full_text", "focus", "is_own_file",
                "show_full_text", "readonly", "note"):
        assert key in db, f"详情响应缺字段 {key}: {db}"
    assert db["ok"] is True
    assert db["is_own_file"] is True and db["readonly"] is False
    assert "常年下雨" in db["text"]

    rel0 = client.get(f"/api/books/{bid}/assets/{aid}/relations", headers=auth)
    assert rel0.status_code == 200 and rel0.json() == {"ok": True, "relations": []}

    created = client.post(f"/api/books/{bid}/assets/{aid}/relations", headers=auth, json={
        "from_id": aid, "to_id": aid2, "label": "居住", "note": "住在雨夜城",
        "symmetric": False,
    })
    assert created.status_code == 200, created.text
    cb = created.json()
    assert cb["ok"] is True and set(cb["relation"]) >= {"id", "label", "to_id"}
    assert cb["relation"]["label"] == "居住" and cb["relation"]["to_id"] == aid2
    rid = cb["relation"]["id"]

    rels = client.get(f"/api/books/{bid}/assets/{aid}/relations", headers=auth)
    assert rels.status_code == 200, rels.text
    rows = rels.json()["relations"]
    assert len(rows) == 1
    for key in ("id", "direction", "label", "note", "symmetric", "other_id", "other_name"):
        assert key in rows[0], f"关系项缺字段 {key}: {rows[0]}"
    assert rows[0]["direction"] == "out" and rows[0]["other_id"] == aid2
    assert rows[0]["other_name"] == "周砚"

    deleted = client.delete(f"/api/books/{bid}/assets/{aid}/relations/{rid}", headers=auth)
    assert deleted.status_code == 200 and deleted.json() == {"ok": True}
    assert client.get(f"/api/books/{bid}/assets/{aid}/relations",
                      headers=auth).json()["relations"] == []

    # 跨章检索（纯文件扫描）
    ch = root / "chapters"
    ch.mkdir(parents=True, exist_ok=True)
    (ch / "第01章.md").write_text("周砚走进雨夜城，雨下得很大。", encoding="utf-8")
    se = client.get(f"/api/books/{bid}/search/entity?q=周砚", headers=auth)
    assert se.status_code == 200, se.text
    seb = se.json()
    assert set(seb) >= {"ok", "query", "found", "chapters", "first_chapter"}
    assert seb["ok"] is True and seb["found"] is True and seb["first_chapter"] == 1
    st = client.get(f"/api/books/{bid}/search/text?q=雨夜城", headers=auth)
    assert st.status_code == 200, st.text
    stb = st.json()
    assert set(stb) >= {"ok", "query", "found", "hits", "note"}
    assert stb["ok"] is True and stb["found"] is True and stb["hits"][0]["chapter"] == 1


def test_assets_promote_entity_route_contract(client, auth, book):
    """assets：POST /entities/promote 人审提升响应结构与落盘不变。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    p = root / "canon" / "待确认实体.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "version": 1, "updated_at": "2026-12-19T00:00:00",
        "items": [{"kind": "地点", "name": "县前街茶摊", "seen_in": [1],
                   "evidence_quotes": ["陈七把茶摊挪到县前街。"],
                   "possible_match": "", "status": "待确认", "confidence": "medium"}],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    r = client.post(f"/api/books/{bid}/entities/promote", headers=auth,
                    json={"kind": "地点", "name": "县前街茶摊"})
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("ok", "saved_to", "kind", "name", "pending_to", "card", "assets_sync"):
        assert key in body, f"promote 响应缺字段 {key}: {body}"
    assert body["ok"] is True
    assert body["saved_to"] == "canon/locations.json"
    assert body["kind"] == "地点" and body["name"] == "县前街茶摊"
    assert (root / "canon" / "locations.json").is_file()