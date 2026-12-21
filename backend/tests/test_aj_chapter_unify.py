# -*- coding: utf-8 -*-
"""阶段AJ 单测：C1 读感统稿（chapter_unify prompt + refine_chapter 接入默认链路 + 开关/回退）。"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

ORIGINAL = ("周迟把抹布搭在滚筒边。他把账本翻到第三页，又把账本翻回第二页。"
            "“这日子是印好的，不是我拿笔改的。”罗细妹站在柜台后，没吭声。"
            "周迟又把账本翻到第三页。")
UNIFIED = ("周迟把抹布搭在滚筒边，翻开账本。“这日子是印好的，不是我拿笔改的。”"
           "罗细妹从柜台后抬头：“没号不开，这是规矩。”"
           "滚筒里传来三声闷响，像有人隔着铁皮敲门。周迟的手停在账本上。")

PROMPT_EXPECT = (
    "你刚写完一章草稿。现在通读自己写的全文，做一次统稿，输出整章重写稿（不是逐句 patch）：",
    "1. 砍掉重复",
    "2. 统一道具与称呼",
    "3. 把规则的代价说人话",
    "4. 保留已经写好的市井质感与算账细节，不要改成说明书。",
    "输出只有重写后的正文。",
)
PROMPT_FORBIDDEN = ("900", "感叹号", "态度词", "≥18", "style_library", "QUANT", "84 条", "对白≥", "机检")


def _han(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


class _Hooks:
    task_id = "stage-aj-unify-test"

    def __init__(self):
        self.checkpoints = []
        self.progresses = []
        self._cancelled = False

    def cancelled(self):
        return self._cancelled

    def progress(self, *args):
        self.progresses.append(args)

    def checkpoint(self, d):
        self.checkpoints.append(dict(d))


def _uid():
    from lib.db import get_session_factory
    from lib.models import User
    from sqlalchemy import select

    async def _run():
        factory = get_session_factory()
        async with factory() as s:
            return (await s.execute(select(User).limit(1))).scalar_one().id

    return asyncio.run(_run())


def _make_book(client, auth, name: str):
    r = client.post("/api/books", json={"name": name, "genre": "都市异能"}, headers=auth)
    assert r.status_code == 200, r.text
    book = r.json().get("book") or r.json()
    return book["id"], Path(book["content_root"])


def _ctx() -> dict:
    return {"parts": [
        {"label": "章纲卡（写手指令）", "text": "## 一、本章必发生的 1 件事\n1. 周迟靠滚筒敲门收第一单消息费。\n"},
        {"label": "卷纲（第1卷目标与弧表）", "text": "规则：滚筒用人把东西遗在里头，敲出三巷门牌号。"},
        {"label": "出场人物声纹", "text": "- 周迟：口头禅「没号不开」。\n- 罗细妹：短句，爱算账。"},
        {"label": "文风指纹", "text": "市井算账，短句。"},
    ]}


def _patch_pipeline(monkeypatch, gen_text: str = ORIGINAL):
    """打桩模型/场景模拟/质检/机检，只留统稿（llm_service._chat）给用例自己接。"""
    from server.services import gate_service, llm_service, scene_sim_service

    async def ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    async def resolve_model(_uid, role="writer"):
        return "fake-writer-model" if role == "writer" else "fake-qc-model"

    monkeypatch.setattr(llm_service, "generation_readiness", ready)
    monkeypatch.setattr(llm_service, "resolve_model_for_role", resolve_model)

    gen = {
        "ok": True, "text": gen_text, "model": "fake-struct", "tier": "fake",
        "scene_sim": {"scene_count": 1, "turn_count": 1},
        "scenes": [{
            "scene": {"title": "夜班洗衣店", "present": ["周迟", "罗细妹"], "props": ["账本", "抹布"]},
            "events": [
                {"seq": 1, "actor": "周迟", "target": "罗细妹",
                 "line": "这日子是印好的，不是我拿笔改的。", "action": "周迟把抹布搭在滚筒边。"},
            ],
        }],
    }
    monkeypatch.setattr(scene_sim_service, "run_scene_sim", lambda *_a, **_k: gen)
    seen_check = {}

    def fake_check(ctx, text, **kw):
        seen_check["text"] = text
        return {"ok": True, "pass": True, "p1_count": 0, "p2_count": 0, "issues": [], "summary": "ok"}

    monkeypatch.setattr(llm_service, "check_chapter", fake_check)
    monkeypatch.setattr(gate_service, "run_all", lambda **_k: {"ok": True})
    monkeypatch.setattr(gate_service, "apply_word_window", lambda g, _t: g)
    monkeypatch.setattr(gate_service, "count_gate_levels", lambda _g: (0, 0))
    monkeypatch.setattr(gate_service, "count_gate_p0", lambda _g: 0)
    return llm_service, seen_check, gen


# ---------------------------------------------------------------------------
# 1. prompt 注册制：v1 / writer / 无 vars / 只有读感任务，不堆禁令与数字阈值
# ---------------------------------------------------------------------------

def test_aj1_unify_prompt_registered_readability_only():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    asset = get_prompt("chapter_unify")
    assert asset.id == "chapter_unify"
    assert asset.version == "1"
    assert asset.role == "writer"
    assert list(asset.vars) == []
    for token in PROMPT_EXPECT:
        assert token in asset.body, token
    for bad in PROMPT_FORBIDDEN:
        assert bad not in asset.body, bad
    # 渲染不需变量，且不留占位符
    rendered = asset.render()
    assert "{{" not in rendered and rendered.startswith("你刚写完一章草稿。")


# ---------------------------------------------------------------------------
# 2. refine_chapter(review_prompt_id=chapter_unify)：只调 1 次；messages 带真实上一稿；
#    不喂机检 issues、不贴数字清单；输出即整章重写稿
# ---------------------------------------------------------------------------

def test_aj2_refine_chapter_with_unify_prompt_once_and_messages_echo(monkeypatch):
    from server.prompting.registry import get_prompt
    from server.services import llm_service, self_refine_service

    calls = []

    def fake_chat(role, messages, **kw):
        calls.append({"role": role, "messages": [dict(m) for m in messages], "kw": kw})
        return {"ok": True, "text": UNIFIED, "model": "fake-unify", "tier_used": "fake",
                "prompt_tokens": 100, "completion_tokens": 80}

    monkeypatch.setattr(llm_service, "_chat", fake_chat)
    res = self_refine_service.refine_chapter(
        ORIGINAL, _ctx(),
        gate_issues=[{"level": "P1", "kind": "对白未落地", "detail": "842<900"}],
        model="fake-writer-model", rounds=1, chapter=1,
        trace_messages=True, review_prompt_id=self_refine_service.UNIFY_PROMPT_ID,
    )
    assert res["ok"] is True and res["final_text"] == UNIFIED
    assert res["prompt_ids"] == {"draft": "chapter_self_draft", "review": "chapter_unify"}
    assert len(calls) == 1 and calls[0]["role"] == "writer"
    assert calls[0]["kw"].get("model") == "fake-writer-model"
    ms = calls[0]["messages"]
    assert [m["role"] for m in ms] == ["user", "assistant", "user"]
    # 真实上一稿放在 assistant 消息里（不是伪造摘要）
    assert ms[1] == {"role": "assistant", "content": ORIGINAL}
    # 统稿指令 = chapter_unify.md 正文，不透传机检 issues / 数字清单 / 态度词表
    prompt = ms[-1]["content"]
    assert prompt == get_prompt("chapter_unify").body
    assert "对白未落地" not in prompt and "842<900" not in prompt and "【自审清单】" not in prompt
    # 证据：trace 与 calls 记录 echo 校验
    assert res["messages_trace"][0]["messages"][1]["content"] == ORIGINAL
    c = next(x for x in res["calls"] if x.get("stage") == "self_review")
    assert c["assistant_echo_equals_prev"] is True
    assert c["review_prompt_id"] == "chapter_unify"
    assert res["refine_rounds"] == 1


# ---------------------------------------------------------------------------
# 3. 默认开关与测试会话开关
# ---------------------------------------------------------------------------

def test_aj3_settings_default_true_and_test_session_off():
    from lib.config import Settings, settings

    assert Settings.model_fields["chapter_unify_enabled"].default is True
    assert settings.chapter_unify_enabled is False  # conftest 关掉，避免污染旧用例


# ---------------------------------------------------------------------------
# 4. 链路开启：统稿被调用一次、草稿落统稿稿、审计文件含初稿+messages_trace、
#    质检拿到统稿稿、不写正式章
# ---------------------------------------------------------------------------

def test_aj4_chain_enabled_applies_unify_and_audits(client, auth, monkeypatch):
    from lib.config import settings
    from server.routers import production
    from server.prompting.registry import get_prompt

    monkeypatch.setattr(settings, "chapter_unify_enabled", True)
    llm_service, seen_check, _gen = _patch_pipeline(monkeypatch)
    chat_calls = []

    def fake_chat(role, messages, **kw):
        chat_calls.append({"role": role, "messages": [dict(m) for m in messages], "kw": kw})
        return {"ok": True, "text": UNIFIED, "model": "fake-unify-model", "tier_used": "fake"}

    monkeypatch.setattr(llm_service, "_chat", fake_chat)
    bid, root = _make_book(client, auth, "阶段AJ 统稿开启")
    hooks = _Hooks()
    res = asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 1, "instruction": "写第一章",
        "idem_key": "", "user_id": _uid(), "structure": "full",
    }, hooks))
    assert not res.get("_failed"), res
    assert len(chat_calls) == 1
    ms = chat_calls[0]["messages"]
    assert ms[1] == {"role": "assistant", "content": ORIGINAL}
    assert ms[-1]["content"] == get_prompt("chapter_unify").body
    u = res["unify"]
    assert u["requested"] is True and u["ok"] is True and u["applied"] is True
    assert u["model"] == "fake-unify-model" and u["prompt_id"] == "chapter_unify" and u["prompt_version"] == "1"
    assert u["initial_han"] == _han(ORIGINAL) and u["final_han"] == _han(UNIFIED)
    assert u["messages_trace_calls"] == 1 and u["assistant_echo_equals_prev"] is True
    # 质检看到的是统稿稿
    assert seen_check["text"] == UNIFIED
    # 草稿 JSON 落统稿稿
    draft = json.loads((root / res["draft"]).read_text(encoding="utf-8"))
    assert draft["text"] == UNIFIED
    assert draft["unify_applied"] is True and draft["unify"]["applied"] is True
    assert draft["unify_audit_file"] == u["audit_file"]
    # 审计文件：初稿 + 统稿稿 + messages_trace（assistant 是初稿）
    audit_path = root / u["audit_file"]
    assert audit_path.is_file() and u["audit_file"].startswith("drafts/unify_ch01_")
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert audit["initial_text"] == ORIGINAL and audit["final_text"] == UNIFIED
    assert audit["prompt_id"] == "chapter_unify" and audit["prompt_version"] == "1"
    tr = audit["messages_trace"]
    assert len(tr) == 1 and tr[0]["messages"][1] == {"role": "assistant", "content": ORIGINAL}
    assert tr[0]["messages"][-1]["content"] == get_prompt("chapter_unify").body
    assert audit["drafts_meta"][0]["stage"] == "provided_draft"
    # 不覆盖正式章（未自动采纳）
    assert res["auto_adopted"] is False
    assert not (root / "chapters" / "第01章.md").is_file()
    assert any("统稿" in str(p[2]) for p in hooks.progresses)
    assert any("unify" in cp for cp in hooks.checkpoints)
    client.delete(f"/api/books/{bid}", headers=auth)


# ---------------------------------------------------------------------------
# 5. 链路开启但统稿失败/异常：回退原草稿，不阻断
# ---------------------------------------------------------------------------

def test_aj5_chain_unify_failure_and_exception_fallback(client, auth, monkeypatch):
    from lib.config import settings
    from server.routers import production
    from server.services import self_refine_service

    monkeypatch.setattr(settings, "chapter_unify_enabled", True)
    llm_service, seen_check, _gen = _patch_pipeline(monkeypatch)

    # 5a 模型调用失败（refine_chapter 返回 partial_error，保留上一稿）
    monkeypatch.setattr(llm_service, "_chat", lambda *_a, **_k: {"ok": False, "error": "上游 502", "text": ""})
    bid, root = _make_book(client, auth, "阶段AJ 统稿失败回退")
    res = asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 1, "instruction": "写第一章",
        "idem_key": "", "user_id": _uid(), "structure": "full",
    }, _Hooks()))
    assert not res.get("_failed"), res
    u = res["unify"]
    assert u["requested"] is True and u["applied"] is False
    assert "502" in (u.get("partial_error") or "") or "502" in (u.get("error") or "")
    assert seen_check["text"] == ORIGINAL
    draft = json.loads((root / res["draft"]).read_text(encoding="utf-8"))
    assert draft["text"] == ORIGINAL and draft["unify_applied"] is False
    audit = json.loads((root / u["audit_file"]).read_text(encoding="utf-8"))
    assert audit["initial_text"] == ORIGINAL and audit["final_text"] == ORIGINAL
    client.delete(f"/api/books/{bid}", headers=auth)

    # 5b refine_chapter 直接抛异常 → 捕获并回退
    def _boom(*_a, **_k):
        raise RuntimeError("统稿通道炸了")

    monkeypatch.setattr(self_refine_service, "refine_chapter", _boom)
    bid2, root2 = _make_book(client, auth, "阶段AJ 统稿异常回退")
    res2 = asyncio.run(production._async_generate({
        "book_id": bid2, "chapter": 1, "instruction": "写第一章",
        "idem_key": "", "user_id": _uid(), "structure": "full",
    }, _Hooks()))
    assert not res2.get("_failed"), res2
    assert res2["unify"]["applied"] is False and "统稿异常" in res2["unify"]["error"]
    assert seen_check["text"] == ORIGINAL
    draft2 = json.loads((root2 / res2["draft"]).read_text(encoding="utf-8"))
    assert draft2["text"] == ORIGINAL and draft2["unify_applied"] is False
    client.delete(f"/api/books/{bid2}", headers=auth)


# ---------------------------------------------------------------------------
# 6. 开关关闭：不调统稿、不写 unify 键/审计文件，链路与旧版逐字一致
# ---------------------------------------------------------------------------

def test_aj6_switch_off_is_byte_identical_to_old_chain(client, auth, monkeypatch):
    from lib.config import settings
    from server.routers import production

    monkeypatch.setattr(settings, "chapter_unify_enabled", False)
    llm_service, seen_check, _gen = _patch_pipeline(monkeypatch)

    def boom(*_a, **_k):
        raise AssertionError("chapter_unify_enabled=False 时不应调用 llm_service._chat（统稿）")

    monkeypatch.setattr(llm_service, "_chat", boom)
    bid, root = _make_book(client, auth, "阶段AJ 开关关闭")
    res = asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 1, "instruction": "写第一章",
        "idem_key": "", "user_id": _uid(), "structure": "full",
    }, _Hooks()))
    assert not res.get("_failed"), res
    assert "unify" not in res
    assert seen_check["text"] == ORIGINAL
    draft = json.loads((root / res["draft"]).read_text(encoding="utf-8"))
    assert draft["text"] == ORIGINAL
    for k in ("unify", "unify_applied", "unify_audit_file"):
        assert k not in draft, k
    assert not list((root / "drafts").glob("unify_*.json"))
    assert all("统稿" not in str(p[2]) for p in _Hooks().progresses)
    client.delete(f"/api/books/{bid}", headers=auth)


# ---------------------------------------------------------------------------
# 7. 与 polish 并存：先统稿后精修，精修拿到统稿稿，最终落精修稿
# ---------------------------------------------------------------------------

def test_aj7_unify_then_polish_order(client, auth, monkeypatch):
    from lib.config import settings
    from server.routers import production

    monkeypatch.setattr(settings, "chapter_unify_enabled", True)
    llm_service, seen_check, _gen = _patch_pipeline(monkeypatch)
    order = []

    def fake_chat(role, messages, **kw):
        order.append("unify")
        return {"ok": True, "text": UNIFIED, "model": "fake-unify", "tier_used": "fake"}

    polished_text = UNIFIED + "（精修过）"

    def fake_polish(ctx, draft_text, facts_boundary, model="", **kw):
        order.append("polish")
        assert draft_text == UNIFIED  # 精修拿到的是统稿稿
        return {"ok": True, "text": polished_text, "model": "fake-polish", "error": ""}

    monkeypatch.setattr(llm_service, "_chat", fake_chat)
    monkeypatch.setattr(llm_service, "polish_chapter", fake_polish)
    bid, root = _make_book(client, auth, "阶段AJ 统稿+精修")
    res = asyncio.run(production._async_generate({
        "book_id": bid, "chapter": 1, "instruction": "写第一章",
        "idem_key": "", "user_id": _uid(), "polish": True, "structure": "full",
    }, _Hooks()))
    assert not res.get("_failed"), res
    assert order == ["unify", "polish"]
    assert res["unify"]["applied"] is True and res["polish"]["applied"] is True
    draft = json.loads((root / res["draft"]).read_text(encoding="utf-8"))
    assert draft["text"] == polished_text
    client.delete(f"/api/books/{bid}", headers=auth)