# -*- coding: utf-8 -*-
"""阶段AV 单测：onebrain 跨章衔接（prev_state / prev_tail / prev_block / rule_cost_note）+ 第1章空安全。"""
from __future__ import annotations

import re


def _card2() -> str:
    return (
        "# 章纲卡 · 第02章《试》\n\n"
        "## 一、本章必发生的 3 件事\n"
        "1. 沈砚被徐昭单独提审，逼他交出官册来历。\n\n"
        "## 三、章末钩子\n"
        "徐昭把一页户籍压在茶盏下，推到他面前。\n\n"
        "## 五、给写手的口气与拍感\n"
        "冷、紧、带算盘；短句。\n"
    )


def test_av_inputs_chapter1_empty_safe_and_neutral_tone():
    from server.services.onebrain_service import (
        NEUTRAL_TONE_FALLBACK, inputs_from_context, render_onebrain_prompt,
    )

    ctx = {"parts": [
        {"label": "上一章状态（衔接）", "text": "不该被第1章带上的上一章状态"},
        {"label": "总纲（书级卖点/冲突引擎/主角弧）", "text": "总纲内容"},
    ]}
    inp = inputs_from_context(book_name="书", chapter=1, ctx=ctx, card_text="")
    assert inp["chapter"] == "1"
    assert inp["prev_state"] == "" and inp["prev_tail"] == "" and inp["prev_block"] == ""
    assert inp["rule_cost_note"].startswith("硬要求")
    assert inp["tone"] == NEUTRAL_TONE_FALLBACK
    assert "冷、实" not in inp["tone"] and "自嘲" not in inp["tone"]

    prompt = render_onebrain_prompt(inp)
    assert "上一章" not in prompt
    assert "第 1 章金手指" not in prompt and "第 1 章核心规则" not in prompt
    assert "硬要求：" in prompt and "{{" not in prompt


def test_av_inputs_chapter2_prev_state_and_tail_render():
    from server.services.onebrain_service import (
        _INPUT_KEYS, _normalize_prepared_inputs, inputs_from_context,
        ONEBRAIN_PREV_TAIL_CHARS, render_onebrain_prompt,
    )

    prev_text = "旧事开头。" * 20 + "\n\n" + "县衙灯影。" * 50 + "\n\n最后一句停在灯影里。"
    compact = re.sub(r"\s+", " ", prev_text).strip()
    card = _card2()
    state = "时间：酉时 → 戌时\n主场景：县衙\n出场：沈砚、徐昭"
    ctx = {"parts": [
        {"label": "章纲卡（写手指令）", "text": card},
        {"label": "总纲（书级卖点/冲突引擎/主角弧）", "text": "总纲内容" * 100},
        {"label": "上一章状态（衔接）", "text": state},
        {"label": "文风指纹", "text": "冷硬白描"},
    ]}
    inp = inputs_from_context(book_name="书", chapter=2, instruction="",
                              ctx=ctx, card_text=card, book_root=None)
    # 没有传书根时：状态有、末尾空，不报错
    assert inp["prev_state"] == state
    assert inp["prev_tail"] == ""
    assert "【上一章状态（衔接）】" in inp["prev_block"]
    assert "【上一章末尾（原文）】" not in inp["prev_block"]
    assert "【承接要求】" in inp["prev_block"]

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "chapters").mkdir()
        (root / "chapters" / "第01章.md").write_text(prev_text, encoding="utf-8")
        inp2 = inputs_from_context(book_name="书", chapter=2, ctx=ctx, card_text=card, book_root=root)
    assert inp2["prev_state"] == state
    assert inp2["prev_tail"] == compact[-ONEBRAIN_PREV_TAIL_CHARS:]
    assert 200 <= len(inp2["prev_tail"]) <= 300
    assert inp2["prev_tail"].endswith("最后一句停在灯影里。")
    assert "【上一章末尾（原文）】" in inp2["prev_block"]
    assert "【承接要求】" in inp2["prev_block"]
    assert inp2["rule_cost_note"].startswith("按需")
    assert "第 1 章" not in inp2["rule_cost_note"]

    prompt = render_onebrain_prompt(inp2)
    assert "【上一章状态（衔接）】" in prompt and state in prompt
    assert "【上一章末尾（原文）】" in prompt and inp2["prev_tail"] in prompt
    assert "【承接要求】" in prompt
    assert "第 1 章" not in prompt and "{{" not in prompt
    assert "按需：" in prompt and "硬要求：" not in prompt

    # 白名单含新键，normalize 不丢
    for k in ("prev_state", "prev_tail", "prev_facts", "prev_block", "rule_cost_note"):
        assert k in _INPUT_KEYS
    assert set(inp2.keys()) == set(_INPUT_KEYS)
    # 第 1 章即使被塞入上一章变量也被清空（空安全）
    cleared = _normalize_prepared_inputs({**inp2, "chapter": "1"})
    assert cleared["prev_state"] == "" and cleared["prev_tail"] == "" and cleared["prev_facts"] == "" and cleared["prev_block"] == ""
    assert cleared["rule_cost_note"].startswith("硬要求")


def test_av_inputs_prev_tail_fallback_and_prepare_compat():
    from server.services.onebrain_service import prepare_onebrain_inputs

    # prepare 旧的 7 键调用兼容：不传 prev_* 仍可调用
    old = prepare_onebrain_inputs(
        title="书", genre="历史", seed="种子", protagonist="主角", rule="规则",
        chapter_event="有一件事", ending_stop="停点", tone="", chapter=2,
    )
    assert old["prev_state"] == "" and old["prev_tail"] == "" and old["prev_block"] == ""
    assert old["rule_cost_note"].startswith("按需")
    assert old["tone"] == "（按主角处境自然生长，不贴通用口语）"

    # 显式传 prev_state / prev_tail：第 2+ 章生成衔接块
    nxt = prepare_onebrain_inputs(
        title="书", genre="历史", seed="种子", protagonist="主角", rule="规则",
        chapter_event="下一件事", ending_stop="停点", tone="冷", chapter=2,
        prev_state="主场景：县衙", prev_tail="最后一句停在灯影里。",
    )
    assert "【上一章状态（衔接）】" in nxt["prev_block"]
    assert "【上一章末尾（原文）】" in nxt["prev_block"]
    assert "最后一句停在灯影里。" in nxt["prev_block"]

    # 第 1 章传了上一章变量也不渲染
    first = prepare_onebrain_inputs(
        title="书", genre="历史", seed="种子", protagonist="主角", rule="规则",
        chapter_event="第一件事", ending_stop="停点", tone="冷", chapter=1,
        prev_state="不该出现", prev_tail="不该出现",
    )
    assert first["prev_block"] == "" and first["prev_state"] == "" and first["prev_tail"] == "" and first["prev_facts"] == ""