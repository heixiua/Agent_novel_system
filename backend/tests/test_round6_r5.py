"""第六轮 targeted：R5-A3 伏笔状态 / R5-A4 上下文装配 / R5-A1 三态。

只读 `backend/tests/fixtures/round5_book`（从第五轮证据归档提取的 25 文件精简 fixture），
写操作全部发生在 pytest 的临时 data_dir（conftest 保证）。
"""
from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).resolve().parent / "fixtures" / "round5_book"


def _copy_fixture(dst: Path) -> None:
    for name in ("canon", "chapters", "drafts", "materials", "outlines"):
        src = FIX / name
        if src.is_dir():
            shutil.copytree(src, dst / name, dirs_exist_ok=True)


def test_foreshadow_meta_fixture_round5():
    from server.services.canon_sync import parse_foreshadow_md, parse_foreshadow_meta

    items = parse_foreshadow_md((FIX / "canon" / "伏笔.md").read_text(encoding="utf-8"))
    assert len(items) == 8
    metas = [parse_foreshadow_meta(it["body"]) for it in items]
    assert all(m["status"] == "计划回收" for m in metas)
    assert sum(1 for m in metas if m["status"] != "已回收") >= 7
    assert all(m["planted_volume"] == 1 and m["planted_chapter"] == 0 for m in metas)
    assert all(m["planned_recover_chapter"] == 0 for m in metas)
    assert [m["planned_recover_volume"] for m in metas] == [3, 3, 2, 3, 2, 2, 2, 2]


def test_context_and_assets_from_fixture(client, auth):
    r = client.post("/api/books", json={"name": "第六轮 fixture 装配", "genre": "悬疑"}, headers=auth)
    assert r.status_code == 200, r.text
    book = r.json().get("book") or r.json()
    bid = book["id"]
    root = Path(book["content_root"])
    _copy_fixture(root)

    rb = client.post(f"/api/books/{bid}/archive/rebuild", headers=auth)
    assert rb.status_code == 200, rb.text
    assert rb.json().get("foreshadows") == 8
    assert rb.json().get("assets_synced", {}).get("ok") is True

    fj = json.loads((root / "canon" / "foreshadow.json").read_text(encoding="utf-8"))
    assert len(fj["items"]) == 8
    assert all(x["status"] == "计划回收" for x in fj["items"])
    assert all(x["planted_volume"] == 1 for x in fj["items"])
    assert all(x["planned_recover_chapter"] == 0 for x in fj["items"])
    assert sorted({x["planned_recover_volume"] for x in fj["items"]}) == [2, 3]

    for n in (2, 3):
        d = client.get(f"/api/books/{bid}/chapters/{n}/context", headers=auth).json()
        assert d["ok"] is True
        assert d["missing"] == [], f"第{n}章 required 仍缺：{d['missing']}"
        assert d["total_bytes"] > 2912
        by = {p["label"]: p for p in d["parts"]}
        for label in ("上一章状态（衔接）", "出场人物声纹", "本章相关伏笔"):
            assert by[label]["bytes"] > 0, (n, label, by[label])
            assert by[label]["missing"] is False
        assert by["文风指纹"]["optional"] is True
        assert by["口径表（硬约束）"]["optional"] is True
        assert "文风指纹" not in d["missing"]
        assert "口径表（硬约束）" not in d["missing"]

    assets = client.get(f"/api/books/{bid}/assets", headers=auth).json()["assets"]
    susp = [a for a in assets if a["kind"] == "suspense"]
    assert len(susp) == 8
    assert all("计划回收" in a["summary"] for a in susp)
    assert not any("状态：已回收" in a["summary"] for a in susp)


def test_generate_async_checkpoint_uses_same_context(client, auth, monkeypatch):
    """generate-async 的 checkpoint 必须与 GET /context 同一份装配结果。"""
    from server.routers import production
    from server.services import gate_service, llm_service, scene_sim_service

    r = client.post("/api/books", json={"name": "第六轮 checkpoint", "genre": "悬疑"}, headers=auth)
    book = r.json().get("book") or r.json()
    bid = book["id"]
    root = Path(book["content_root"])
    _copy_fixture(root)
    client.post(f"/api/books/{bid}/archive/rebuild", headers=auth)
    ctx = client.get(f"/api/books/{bid}/chapters/2/context", headers=auth).json()

    async def ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    monkeypatch.setattr(llm_service, "generation_readiness", ready)
    monkeypatch.setattr(
        scene_sim_service, "run_scene_sim",
        lambda *_a, **_k: {"ok": True, "text": "第六轮 checkpoint 测试正文。" * 20,
                           "model": "fake", "scene_sim": {"scene_count": 1, "turn_count": 1}},
    )
    monkeypatch.setattr(llm_service, "check_chapter", lambda *_a, **_k: {"ok": True, "pass": True})
    monkeypatch.setattr(gate_service, "run_all", lambda **_k: {"ok": True})

    class Hooks:
        task_id = "round6-checkpoint"

        def __init__(self):
            self.cp = None

        def cancelled(self):
            return False

        def progress(self, *_a, **_k):
            return None

        def checkpoint(self, d):
            self.cp = dict(d)

    from lib.db import get_session_factory
    from lib.models import User
    from sqlalchemy import select

    async def _uid():
        factory = get_session_factory()
        async with factory() as s:
            return (await s.execute(select(User).limit(1))).scalar_one().id

    hooks = Hooks()
    asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 2, "instruction": "继续写",
        "idem_key": "", "user_id": asyncio.run(_uid()),
    }, hooks))

    assert hooks.cp is not None
    assert hooks.cp["context_bytes"] == ctx["total_bytes"]
    assert hooks.cp["context_bytes"] > 2912
    assert hooks.cp["context_missing"] == []
    client.delete(f"/api/books/{bid}", headers=auth)


def test_test_data_dir_guard(monkeypatch, tmp_path):
    """测试进程指向真实库必须拒绝启动；临时目录放行。"""
    from server.app import _guard_test_data_dir

    monkeypatch.setenv("MOAN_TEST", "1")
    monkeypatch.delenv("DATA_DIR", raising=False)
    with pytest.raises(RuntimeError, match="必须显式设置 DATA_DIR"):
        _guard_test_data_dir()

    local = tmp_path / "LocalAppData"
    real = local / "MoAn"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("DATA_DIR", str(real))
    with pytest.raises(RuntimeError, match="真实库"):
        _guard_test_data_dir()

    monkeypatch.setenv("DATA_DIR", str(real / "book-under-real"))
    with pytest.raises(RuntimeError, match="真实库"):
        _guard_test_data_dir()

    temp = tmp_path / "temp" / "fixture"
    temp.mkdir(parents=True)
    monkeypatch.setenv("DATA_DIR", str(temp))
    _guard_test_data_dir()


def test_web_account_three_states():
    from server.services.web_ai_gateway import _account_state

    assert _account_state({"enabled": True})[0] == "未登录"
    assert _account_state({"enabled": True, "cookie": "x"})[0] == "已登录未验证"
    assert _account_state({"enabled": True, "cookie": "x", "health": "ok", "checked_at": 1})[0] == "已验证可用"
    assert _account_state({"enabled": True, "cookie": "x", "health": "expired", "checked_at": 1})[0] == "未登录"


def test_agnes_readiness_three_states(monkeypatch):
    from server.services import llm_service

    tier = {
        "name": "agnes_3_flash",
        "model": "agnes-3.0-flash",
        "base": "http://agnes.test/v1",
        "keys": ["AGNES_API_KEY"],
    }

    async def fake_resolve(_uid, _role="writer"):
        return "agnes-3.0-flash"

    monkeypatch.setattr(llm_service, "resolve_model_for_role", fake_resolve)
    monkeypatch.setattr(llm_service, "_tier_for_model", lambda _m: [tier])
    monkeypatch.setattr(llm_service, "model_ready", lambda _m, _e: (True, ""))

    monkeypatch.setattr(llm_service, "_load_env", lambda: {"AGNES_API_KEY": "k"})
    monkeypatch.setattr(llm_service, "_probe_agnes", lambda _t, _e: {"status": "ok"})
    good = asyncio.run(llm_service.generation_readiness("u", "writer"))
    assert good["ready"] is True
    assert good["agnes_key_present"] is True
    assert good["channels"][0]["state"] == "已验证可用"

    monkeypatch.setattr(llm_service, "_load_env", lambda: {})
    monkeypatch.setattr(llm_service, "model_ready", lambda _m, _e: (False, "缺密钥"))
    miss = asyncio.run(llm_service.generation_readiness("u", "writer"))
    assert miss["ready"] is False
    assert miss["agnes_key_present"] is False
    assert "缺密钥" in miss["hint"]

    monkeypatch.setattr(llm_service, "_load_env", lambda: {"AGNES_API_KEY": "bad"})
    monkeypatch.setattr(llm_service, "model_ready", lambda _m, _e: (True, ""))
    monkeypatch.setattr(llm_service, "_probe_agnes", lambda _t, _e: {"status": "auth", "detail": "HTTP 401"})
    bad = asyncio.run(llm_service.generation_readiness("u", "writer"))
    assert bad["ready"] is False
    assert bad["channels"][0]["state"] == "密钥无效"
