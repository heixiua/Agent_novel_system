"""阶段24：B 方案章后精修 pass（chapter_polish）测试。

覆盖：prompt 注册/渲染、polish_chapter 成功与回退、链路开关、facts_boundary 构造。
注意：本模块只许在函数/fixture 内 import lib.* / server.*（避免 pytest 收集阶段固化真实库）。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path


def _uid():
    from lib.db import get_session_factory
    from lib.models import User
    from sqlalchemy import select

    async def _run():
        factory = get_session_factory()
        async with factory() as s:
            return (await s.execute(select(User).limit(1))).scalar_one().id

    return asyncio.run(_run())


class _Hooks:
    task_id = "stage24-polish-test"

    def __init__(self):
        self.checkpoints = []
        self.progresses = []

    def cancelled(self):
        return False

    def progress(self, *args):
        self.progresses.append(args)

    def checkpoint(self, d):
        self.checkpoints.append(dict(d))


def _make_book(client, auth, name: str):
    r = client.post("/api/books", json={"name": name, "genre": "悬疑"}, headers=auth)
    assert r.status_code == 200, r.text
    book = r.json().get("book") or r.json()
    return book["id"], Path(book["content_root"])


def _patch_pipeline(monkeypatch):
    """把模型/场景模拟/质检/机检全部打桩，只验证生成链自身的 polish 接线。"""
    from server.services import gate_service, llm_service, scene_sim_service

    async def ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    monkeypatch.setattr(llm_service, "generation_readiness", ready)

    gen = {
        "ok": True,
        "text": "结构稿正文第一段。" * 20,
        "model": "fake-struct",
        "scene_sim": {"scene_count": 1, "turn_count": 1},
        "scenes": [{
            "scene": {"title": "值房夹纸", "present": ["周砚", "老钱"], "props": ["薄纸"]},
            "events": [
                {"seq": 1, "actor": "周砚", "target": "老钱", "line": "三斗折二钱一分，三日为限。",
                 "action": "周砚从第九页夹出薄纸。"},
            ],
        }],
    }
    monkeypatch.setattr(scene_sim_service, "run_scene_sim", lambda *_a, **_k: gen)
    monkeypatch.setattr(llm_service, "check_chapter", lambda *_a, **_k: {"ok": True, "pass": True})
    monkeypatch.setattr(gate_service, "run_all", lambda **_k: {"ok": True})
    return llm_service


# ---------------------------------------------------------------------------
# a: prompt 注册制：vars 一致、渲染变量齐全
# ---------------------------------------------------------------------------


def test_chapter_polish_prompt_registered_and_renders():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    asset = get_prompt("chapter_polish")
    assert asset.id == "chapter_polish"
    assert asset.version == "1"
    assert asset.role == "writer"
    assert set(asset.vars) == {
        "draft_text", "facts_boundary", "chapter_card", "voice_samples", "instruction",
    }
    # 5 条爽文要求全部在模板里（数字/期限用通用表述，不绑旧书专名 G-02）
    for token in ("毒舌", "至少 3 处", "数字隐匿", "关键数字", "期限", "日期",
                  "不超过 3 次", "对白像真人", "口语毛边", "观察 → 推理", "代价", "只改表达，不改事实"):
        assert token in asset.body, token
    rendered = asset.render(
        draft_text="原始结构稿内容",
        facts_boundary="事实：三斗、二钱一分、周砚、老钱、薄纸",
        chapter_card="章纲卡四拍内容",
        voice_samples="周砚：这账不对，先看数。",
        instruction="额外要求：多写毒舌",
    )
    assert "{{" not in rendered and "}}" not in rendered
    for val in ("原始结构稿内容", "事实：三斗", "章纲卡四拍内容", "周砚：这账不对", "额外要求：多写毒舌"):
        assert val in rendered, val
    assert "不要标题" in rendered and "不要解释" in rendered


# ---------------------------------------------------------------------------
# b: polish_chapter 调用 fake chat 成功返回精修稿
# ---------------------------------------------------------------------------


def test_polish_chapter_success_with_fake_chat(tmp_path, monkeypatch):
    from server.services import llm_service

    root = tmp_path
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(json.dumps({
        "characters": [{
            "id": "周砚", "voice": "短句带刺",
            "voice_samples": ["三斗是册上的数，二钱一分是你报的价。", "这账不对，先看数。"],
        }],
    }, ensure_ascii=False), encoding="utf-8")

    seen = {}

    def fake_chat(role, messages, **kw):
        seen["role"] = role
        seen["messages"] = messages
        seen["kw"] = kw
        return {"ok": True, "text": "```\n精修正文第一段。\n```", "model": "fake-writer",
                "tier_used": "fake-tier", "prompt_tokens": 10, "completion_tokens": 20}

    monkeypatch.setattr(llm_service, "_chat", fake_chat)
    ctx = {"parts": [
        {"label": "章纲卡（写手指令）", "text": "本章四拍：夹纸、试纸、领差、收账。"},
        {"label": "出场人物声纹", "text": "周砚：短句带刺。"},
    ]}
    res = llm_service.polish_chapter(
        ctx, "原始结构稿正文", "事实：三斗、二钱一分、周砚、老钱、薄纸",
        model="writer-model-x", root=root, instruction="毒舌多两处",
    )
    assert res["ok"] is True
    assert res["text"] == "精修正文第一段。"
    assert res["model"] == "fake-writer"
    assert res["tier"] == "fake-tier"
    assert seen["role"] == "writer"
    prompt = seen["messages"][0]["content"]
    assert seen["kw"].get("model") == "writer-model-x"
    assert seen["kw"].get("max_tokens") == 16000
    for token in ("事实：三斗、二钱一分", "三斗是册上的数", "本章四拍", "毒舌多两处",
                  "原始结构稿正文", "只改表达，不改事实"):
        assert token in prompt, token


# ---------------------------------------------------------------------------
# c: 精修失败 / 空返回 → 回退原稿、不阻断
# ---------------------------------------------------------------------------


def test_polish_chapter_failure_and_empty_fallback(monkeypatch):
    from server.services import llm_service

    ctx = {"parts": [{"label": "章纲卡", "text": "章纲"}]}
    original = "原始结构稿，不能丢。"

    monkeypatch.setattr(llm_service, "_chat", lambda *_a, **_k: {
        "ok": False, "error": "上游 502", "text": "",
    })
    r1 = llm_service.polish_chapter(ctx, original, "事实边界", model="m1")
    assert r1["ok"] is False
    assert r1["text"] == original
    assert "502" in r1["error"]

    monkeypatch.setattr(llm_service, "_chat", lambda *_a, **_k: {
        "ok": True, "text": "   \n```\n```  ", "model": "m2",
    })
    r2 = llm_service.polish_chapter(ctx, original, "事实边界", model="m2")
    assert r2["ok"] is False
    assert r2["text"] == original
    assert "空" in r2["error"]

    monkeypatch.setattr(llm_service, "_chat", lambda *_a, **_k: {
        "ok": False, "cancelled": True, "error": "用户取消", "text": "",
    })
    r3 = llm_service.polish_chapter(ctx, original, "事实边界", model="m3")
    assert r3["ok"] is False and r3.get("cancelled") is True
    assert r3["text"] == original

    def _raise(*_a, **_k):
        raise RuntimeError("通道炸了")

    monkeypatch.setattr(llm_service, "_chat", _raise)
    r4 = llm_service.polish_chapter(ctx, original, "事实边界", model="m4")
    assert r4["ok"] is False
    assert r4["text"] == original
    assert "异常" in r4["error"]


# ---------------------------------------------------------------------------
# d: polish=False（默认）不调精修，现有行为不变
# ---------------------------------------------------------------------------


def test_polish_false_does_not_call_polish(client, auth, monkeypatch):
    from server.routers import production

    _patch_pipeline(monkeypatch)
    from server.services import llm_service

    def boom(*_a, **_k):
        raise AssertionError("polish=False 时不应调用 polish_chapter")

    monkeypatch.setattr(llm_service, "polish_chapter", boom)

    bid, root = _make_book(client, auth, "阶段24 默认关")
    hooks = _Hooks()
    res = asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 1, "instruction": "写第一章",
        "idem_key": "", "user_id": _uid(), "structure": "full",
    }, hooks))
    assert not res.get("_failed"), res
    assert res["polish"]["requested"] is False
    assert res["polish"]["applied"] is False
    assert all("polish" not in cp for cp in hooks.checkpoints)
    draft = json.loads((root / res["draft"]).read_text(encoding="utf-8"))
    assert draft["polish_applied"] is False
    assert draft["polish"] is None
    assert draft["text"].startswith("结构稿正文第一段。")
    client.delete(f"/api/books/{bid}", headers=auth)


# ---------------------------------------------------------------------------
# e: facts_boundary 构造：events 文本化含关键数字/人物/道具/动作
# ---------------------------------------------------------------------------


def test_build_facts_boundary_from_scenes_and_events_file(tmp_path):
    from server.services.chapter_polish_service import build_facts_boundary

    gen = {
        "scenes": [{
            "scene": {
                "title": "值房夹纸", "location": "户房值房", "time": "九月十二卯时三刻",
                "present": ["周砚", "老钱"], "props": ["秋税册", "薄纸"],
                "must_hit": ["夹出薄纸"], "result": "他把薄纸夹回册页",
            },
            "events": [
                {"seq": 1, "actor": "周砚", "target": "老钱", "kind": "speak",
                 "line": "三斗折二钱一分，三日为限。", "action": "周砚从第九页夹出薄纸。"},
                {"seq": 2, "actor": "老钱", "target": "周砚", "kind": "speak",
                 "line": "又对上了？", "action": "老钱搓手，没接纸。", "visibility": "private"},
            ],
        }],
        "scene_sim": {"events_path": "drafts/not_used.json"},
    }
    fb = build_facts_boundary(gen)
    for token in ("场景1：值房夹纸", "周砚", "老钱", "秋税册", "薄纸", "硬动作：夹出薄纸",
                  "三斗", "二钱一分", "三日", "第九页", "夹出薄纸", "又对上了", "（私下）"):
        assert token in fb, token

    # gen 没带内存 scenes 时，从 events_path 指向的 JSON 兜底读取
    (tmp_path / "drafts").mkdir()
    (tmp_path / "drafts" / "e.json").write_text(json.dumps({
        "scenes": [{
            "title": "茶摊试纸", "location": "陈七茶摊", "time": "午时",
            "present": ["周砚", "陈七"], "props": ["茶碗"],
            "events": [{"seq": 1, "actor": "陈七", "target": "周砚",
                        "line": "四文了，上回两文还挂着呢。", "action": "陈七拿纸对着日头照。"}],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    fb2 = build_facts_boundary({"scene_sim": {"events_path": "drafts/e.json"}}, root=tmp_path)
    for token in ("茶摊试纸", "陈七", "茶碗", "四文", "日头"):
        assert token in fb2, token


# ---------------------------------------------------------------------------
# f: polish=True 时链路替换正文、记 checkpoint 与 polish_applied
# ---------------------------------------------------------------------------


def test_polish_true_replaces_text_and_records_checkpoint(client, auth, monkeypatch):
    from server.routers import production

    llm_service = _patch_pipeline(monkeypatch)
    calls = {}

    def fake_polish(ctx, draft_text, facts_boundary, model="", **kw):
        calls["draft_text"] = draft_text
        calls["facts_boundary"] = facts_boundary
        calls["model"] = model
        calls["instruction"] = kw.get("instruction")
        return {"ok": True, "text": "精修后的正文，毒舌补了三处。" * 10,
                "model": "fake-polish-model", "error": ""}

    monkeypatch.setattr(llm_service, "polish_chapter", fake_polish)

    bid, root = _make_book(client, auth, "阶段24 开启精修")
    hooks = _Hooks()
    res = asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 1, "instruction": "写第一章，补爽感",
        "idem_key": "", "user_id": _uid(), "polish": True, "structure": "full",
    }, hooks))
    assert not res.get("_failed"), res
    assert res["polish"] == {"requested": True, "ok": True, "applied": True,
                              "model": "fake-polish-model", "error": ""}
    assert calls["draft_text"].startswith("结构稿正文第一段。")
    assert "三斗" in calls["facts_boundary"] and "二钱一分" in calls["facts_boundary"]
    assert "周砚" in calls["facts_boundary"] and "薄纸" in calls["facts_boundary"]
    assert calls["instruction"] == "写第一章，补爽感"
    # checkpoint 保留上下文信息并带 polish 结果
    cp = [c for c in hooks.checkpoints if "polish" in c][-1]
    assert cp["polish"]["ok"] is True and cp["polish"]["applied"] is True
    assert cp["polish"]["model"] == "fake-polish-model"
    assert "context_bytes" in cp
    # 草稿正文是精修稿
    draft = json.loads((root / res["draft"]).read_text(encoding="utf-8"))
    assert draft["polish_applied"] is True
    assert draft["text"].startswith("精修后的正文")
    assert draft["polish"]["model"] == "fake-polish-model"
    assert any("精修" in str(p[2]) for p in hooks.progresses)
    client.delete(f"/api/books/{bid}", headers=auth)


# ---------------------------------------------------------------------------
# g: API / payload 透传 polish（generate-async / scene-sim / next-chapter）
# ---------------------------------------------------------------------------


def test_polish_api_param_passthrough(client, auth, monkeypatch):
    from server.services import llm_service, task_worker

    async def ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    captured = {}

    async def _submit(kind, book_id, payload, timeout_s=0):
        captured.clear()
        captured.update({"kind": kind, "payload": payload})
        return {"ok": True, "task_id": "fake-polish-api-task"}

    monkeypatch.setattr(llm_service, "generation_readiness", ready)
    monkeypatch.setattr(task_worker, "submit_async", _submit)
    monkeypatch.setattr(task_worker, "start_worker", lambda: None)

    from server.routers.production import GenerateIn

    assert GenerateIn().polish is False
    assert GenerateIn(polish=True).polish is True

    bid, _root = _make_book(client, auth, "阶段24 API 透传")
    r1 = client.post(f"/api/books/{bid}/chapters/1/generate-async",
                     json={"instruction": "写第一章", "polish": True, "force": True},
                     headers=auth)
    assert r1.status_code == 200, r1.text
    assert captured["payload"]["polish"] is True

    r2 = client.post(f"/api/books/{bid}/chapters/1/scene-sim",
                     json={"instruction": "写第一章", "polish": True, "force": True},
                     headers=auth)
    assert r2.status_code == 200, r2.text
    assert captured["payload"]["polish"] is True

    r3 = client.post(f"/api/books/{bid}/next-chapter/generate-async",
                     json={"instruction": "写下一章", "polish": True, "force": True},
                     headers=auth)
    assert r3.status_code == 200, r3.text
    assert captured["payload"]["polish"] is True
    client.delete(f"/api/books/{bid}", headers=auth)