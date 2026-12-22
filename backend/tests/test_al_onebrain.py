# -*- coding: utf-8 -*-
"""阶段AL · 单脑自规划 + 一次成稿实验模式单测。

覆盖：
- chapter_onebrain prompt v1（role=writer）注册与结构：精简总纲/本章 1 件事/章末停点/一句口气/
  心里按 5 拍（四槽位）再直接写正文；不出现 events/plan/narration/gate 禁止清单/态度词/数字阈值
- prepare_onebrain_inputs：总纲 ≤400 字、只 7 个输入键、口气取首行、缺 1 件事/总纲报错
- generate_chapter_onebrain：严格 1 次 writer 调用、同一消息里自规划、不写盘、记录模型/温度/effort
- structure=onebrain：normalize/is_onebrain/allowed；默认 full/minimal 零改动；路由显式拒绝 onebrain
全离线（fake chat），不调真模型。
"""
from __future__ import annotations

import pytest


def test_onebrain_prompt_registered_and_selfplan_structure():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    p = get_prompt("chapter_onebrain")
    assert p.version == "4"
    assert p.role == "writer"
    body = p.body
    for phrase in (
        "【精简总纲】", "【本章 1 件事】", "【章末停点】", "【一句口气】",
        "【规则代价】", "{{rule_cost_note}}", "{{prev_block}}",
        "只给效果不给代价不算立住规则",
        "先在心里按 5 拍", "事、看到什么、怎么掂量、说了什么", "缺一不可",
        "物理状态", "算盘", "规则露出", "不要输出 5 拍", "只输出本章正文",
    ):
        assert phrase in body, f"prompt 缺少必需结构: {phrase}"
    for banned in ("events.json", "plan.json", "narration.json", "声纹", "禁止清单", "态度词表", "数字阈值"):
        assert banned not in body, f"prompt 不应喂入: {banned}"
    assert get_prompt("chapter_sketch").version == "2"  # 旧速写 prompt 未被改动


def test_prepare_onebrain_inputs_outline_cap_and_keys():
    from server.services.onebrain_service import (
        ONEBRAIN_MAX_OUTLINE_CHARS, prepare_onebrain_inputs,
    )

    inputs = prepare_onebrain_inputs(
        title="建康生死簿", chapter=1,
        genre="历史权谋" * 40, seed="核心种子" * 80, protagonist="主角处境" * 80, rule="能力规则" * 80,
        chapter_event="公堂上抛出一本官册。", ending_stop="徐昭袖口露出户籍页。",
        tone="冷、实、带一点自嘲的盘算\n第二行不应进入输入", target_words=3000,
    )
    assert list(inputs.keys()) == [
        "title", "chapter", "outline", "chapter_event", "ending_stop", "tone", "target_words",
        "prev_state", "prev_tail", "prev_facts", "prev_block", "rule_cost_note",
    ]
    assert inputs["prev_state"] == "" and inputs["prev_tail"] == "" and inputs["prev_facts"] == "" and inputs["prev_block"] == ""
    assert inputs["rule_cost_note"].startswith("硬要求")
    assert len(inputs["outline"]) <= ONEBRAIN_MAX_OUTLINE_CHARS
    assert inputs["outline"].endswith("…")
    assert inputs["tone"] == "冷、实、带一点自嘲的盘算"
    assert inputs["chapter"] == "1" and inputs["target_words"] == "3000"
    for k in ("plan", "events", "narration", "voices", "gate", "style_quant"):
        assert k not in inputs

    short = prepare_onebrain_inputs(
        title="书", genre="历史权谋", seed="抄手记得死法", protagonist="被东家推出去顶罪",
        rule="看到名字有一行死法", chapter_event="公堂抛官册", ending_stop="袖口露户籍",
        tone="", chapter=2, target_words=999999,
    )
    assert len(short["outline"]) <= ONEBRAIN_MAX_OUTLINE_CHARS
    assert "题材：历史权谋" in short["outline"] and "能力规则：看到名字有一行死法" in short["outline"]
    assert short["tone"] and short["target_words"] == "12000"
    assert short["rule_cost_note"].startswith("按需")
    assert short["prev_state"] == "" and short["prev_tail"] == "" and short["prev_block"] == ""

    with pytest.raises(ValueError):
        prepare_onebrain_inputs(title="书", genre="历史", chapter_event="  ")
    with pytest.raises(ValueError):
        prepare_onebrain_inputs(title="书", chapter_event="有一件事")


def test_generate_onebrain_single_call_same_context_and_meta():
    from server.services.onebrain_service import (
        EFFORT_NOTE, ONEBRAIN_MAX_TOKENS, ONEBRAIN_PROMPT_ID, ONEBRAIN_PROMPT_VERSION,
        generate_chapter_onebrain,
    )

    calls: list[dict] = []

    def fake_chat(role, messages, **kwargs):
        calls.append({"role": role, "messages": messages, **kwargs})
        return {
            "ok": True, "text": "沈砚跪在建康县衙正堂的冷砖上。",
            "model": "deepseek-v4.1-flash", "tier_used": "workbuddy",
            "temperature": 0.8, "prompt_tokens": 0, "completion_tokens": 0,
        }

    r = generate_chapter_onebrain(
        title="建康生死簿", genre="历史权谋", seed="抄手记得死法",
        protagonist="被东家推出去顶罪", rule="看到名字有一行死法",
        chapter_event="公堂抛官册", ending_stop="袖口露户籍",
        tone="冷、实、带一点自嘲的盘算", chapter=1, target_words=3000,
        model="deepseek-v4.1-flash", chat_fn=fake_chat,
    )
    assert r["ok"] is True
    assert r["calls"] == 1 and len(calls) == 1
    c = calls[0]
    assert c["role"] == "writer"
    assert isinstance(c["messages"], list) and len(c["messages"]) == 1
    assert c["messages"][0]["role"] == "user"
    # 5 拍自规划与正文在同一个 prompt / 同一次调用里，没有分叉出第二次调用
    assert "先在心里按 5 拍" in c["messages"][0]["content"]
    assert c["max_tokens"] == ONEBRAIN_MAX_TOKENS == 8000
    assert c["model"] == "deepseek-v4.1-flash" and c["temperature"] is None
    assert r["prompt"] == c["messages"][0]["content"]
    assert r["model"] == "deepseek-v4.1-flash" and r["tier"] == "workbuddy"
    assert r["temperature"] == 0.8 and r["requested_temperature"] is None
    assert r["effort"] is None and r["effort_note"] == EFFORT_NOTE
    assert r["prompt_id"] == ONEBRAIN_PROMPT_ID and r["prompt_version"] == ONEBRAIN_PROMPT_VERSION
    assert r["text"] == "沈砚跪在建康县衙正堂的冷砖上。"
    for banned in ("events.json", "plan.json", "narration.json", "禁止清单"):
        assert banned not in r["prompt"]


def test_generate_onebrain_failure_and_empty_text():
    from server.services.onebrain_service import generate_chapter_onebrain

    base = dict(
        title="书", genre="历史", chapter_event="有一件事", ending_stop="停点",
        tone="冷", model="deepseek-v4.1-flash",
    )
    calls = {"n": 0}

    def fail_chat(role, messages, **kwargs):
        calls["n"] += 1
        return {"ok": False, "error": "上游限流"}

    bad = generate_chapter_onebrain(**base, chat_fn=fail_chat)
    assert bad["ok"] is False and bad["calls"] == 1 and calls["n"] == 1
    assert "上游限流" in bad["error"] and bad["text"] == ""

    def empty_chat(role, messages, **kwargs):
        return {"ok": True, "text": "   "}

    empty = generate_chapter_onebrain(**base, chat_fn=empty_chat)
    assert empty["ok"] is False and empty["calls"] == 1 and "空文本" in empty["error"]


def test_structure_mode_onebrain_parallel_and_default_zero_change():
    from server.services.structure_mode import (
        STRUCTURE_AM, STRUCTURE_AN, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_MODES, STRUCTURE_ONEBRAIN,
        STRUCTURE_PRODUCTION, allowed_structure, is_minimal, is_onebrain, normalize_structure,
    )

    assert STRUCTURE_MODES == (
        STRUCTURE_ONEBRAIN, STRUCTURE_PRODUCTION, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_AM, STRUCTURE_AN,
    )
    assert normalize_structure(None) == "onebrain"
    assert normalize_structure("") == "onebrain"
    assert normalize_structure("full") == "full"
    assert normalize_structure("bogus") == "onebrain"
    assert normalize_structure("minimal") == "minimal"
    assert normalize_structure("onebrain") == "onebrain"
    assert normalize_structure(" ONEBRAIN ") == "onebrain"
    assert normalize_structure("production") == "production"
    assert is_minimal("minimal") and not is_minimal("onebrain") and not is_minimal("full")
    assert is_onebrain("onebrain") and not is_onebrain("minimal") and is_onebrain(None)
    assert allowed_structure("") and allowed_structure("full") and allowed_structure("production")
    assert allowed_structure("minimal") and allowed_structure("onebrain")
    assert not allowed_structure("minmal") and not allowed_structure("one-brain")

    from fastapi import HTTPException

    from server.routers.books import OneClickIn
    from server.routers.production import GenerateIn, _structure_for_payload

    assert OneClickIn(name="书").structure == "onebrain"
    assert GenerateIn().structure == "onebrain"
    assert _structure_for_payload("full") == {"structure": "full"}
    assert _structure_for_payload("") == {"structure": "onebrain"}
    assert _structure_for_payload("onebrain") == {"structure": "onebrain"}
    assert _structure_for_payload("production") == {"structure": "production"}
    assert _structure_for_payload("minimal") == {"structure": "minimal"}
    # am/an 仍是独立实验模式：路由显式 400，不静默回落
    for raw in ("am", "an"):
        with pytest.raises(HTTPException) as ei:
            _structure_for_payload(raw)
        assert ei.value.status_code == 400
    with pytest.raises(HTTPException) as ei2:
        _structure_for_payload("minmal")
    assert ei2.value.status_code == 400