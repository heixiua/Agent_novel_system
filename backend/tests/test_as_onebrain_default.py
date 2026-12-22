# -*- coding: utf-8 -*-
"""阶段AS 单测：A'' 单脑直出为默认 + prompt v2 规则代价 + 温度硬校验 0.8 + AK/AO 只记 P2 提示。"""
from __future__ import annotations

import pytest

INPUTS = {
    "title": "建康生死簿",
    "chapter": "1",
    "outline": "题材：历史权谋；主角：抄手沈砚；规则：看到人名翻到死法。",
    "chapter_event": "公堂上东家把罪推给沈砚，沈砚抛出甲字第三帙。",
    "ending_stop": "徐昭临走袍袖带出户籍页。",
    "tone": "冷、实、带一点自嘲的盘算",
    "target_words": "3000",
}


def _fake_ok(text: str, calls: list[dict]):
    def fake(role, messages, **kw):
        calls.append({"role": role, "messages": messages, "kw": dict(kw)})
        return {
            "ok": True, "text": text, "tier_used": "amd", "model": "DeepSeek-V4.1-Flash",
            "temperature": 0.8, "temperature_sent": True, "request_temperature": 0.8,
        }
    return fake


def test_as_prompt_v2_requires_rule_cost_slot_and_physical_beats():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    p = get_prompt("chapter_onebrain")
    assert p.version == "4" and p.role == "writer"
    assert "prev_block" in p.vars and "prev_facts" in p.vars and "rule_cost_note" in p.vars
    body = p.body
    for phrase in (
        "【规则代价】",
        "{{rule_cost_note}}",
        "{{prev_block}}",
        "只给效果不给代价不算立住规则",
        "物理状态", "算盘", "规则露出", "先在心里按 5 拍", "只输出本章正文",
    ):
        assert phrase in body, f"prompt v3 缺少: {phrase}"
    # 模板不再把“第 1 章首次亮相”写死，改为按章注入 rule_cost_note
    assert "第 1 章" not in body and "第1章" not in body
    # 与 chapter_beats_out v2 第 3 条口径一致
    beats = get_prompt("chapter_beats_out").body
    assert "必须写清至少一个触发条件或代价/边界" in beats
    assert "只写“会翻页能看到死期”不算立住规则" in beats
    for banned in ("events.json", "plan.json", "narration.json", "声纹", "禁止清单", "态度词表", "数字阈值"):
        assert banned not in body


def test_as_default_onebrain_and_old_modes_kept():
    from fastapi import HTTPException

    from server.routers.books import OneClickIn
    from server.routers.production import GenerateIn, _structure_for_payload
    from server.services.structure_mode import (
        DEFAULT_STRUCTURE, allowed_structure, is_onebrain, is_production, normalize_structure,
    )

    assert DEFAULT_STRUCTURE == "onebrain"
    for raw in (None, "", "bogus", "onebrain", " ONEBRAIN "):
        assert normalize_structure(raw) == "onebrain"
        assert is_onebrain(raw)
    for raw in ("production", "am", "an", "full", "minimal"):
        assert normalize_structure(raw) == raw and allowed_structure(raw)
    assert is_production("production") and not is_production(None)
    assert OneClickIn(name="书").structure == "onebrain"
    assert GenerateIn().structure == "onebrain"
    assert _structure_for_payload("") == {"structure": "onebrain"}
    assert _structure_for_payload("onebrain") == {"structure": "onebrain"}
    assert _structure_for_payload("production") == {"structure": "production"}
    assert _structure_for_payload("full") == {"structure": "full"}
    assert _structure_for_payload("minimal") == {"structure": "minimal"}
    for raw in ("am", "an"):
        with pytest.raises(HTTPException) as ei:
            _structure_for_payload(raw)
        assert ei.value.status_code == 400


def test_as_run_onebrain_chapter_temp_08_verified_and_p2_hints_only():
    from server.services.onebrain_service import run_onebrain_chapter

    calls: list[dict] = []
    # 故意带 3 次「咽回」+ 3 次「八十文」：AK 应报 P2，但只提示、不返工（只允许 1 次调用）
    draft = (
        "沈砚把话咽了回去，低头看那本账。\n\n"
        "他记得八十文。\n\n"
        "徐昭说话时，他又把话咽了回去。\n\n"
        "账上还差八十文。\n\n"
        "退堂时沈砚把话咽了回去。\n\n"
        "那本官册值八十文。\n"
    )
    r = run_onebrain_chapter(INPUTS, model="DeepSeek-V4.1-Flash", chat_fn=_fake_ok(draft, calls),
                             card_text="", chapter_number=1)
    assert r["ok"] is True and r["temperature_verified"] is True
    assert r["temperature_expected"] == 0.8 and r["temperature_actual"] == ["0.8"]
    assert r["temperature_audit"][0]["verified"] is True and r["temperature_audit"][0]["temperature_sent"] is True
    assert r["temperature_warning"] == ""
    assert r["calls_count"] == 1 and len(calls) == 1
    assert calls[0]["kw"]["temperature"] == 0.8
    assert r["final_text"] == draft.strip()
    assert r["structure"] == "onebrain"
    # AK 六类 + AO 账本只记 P2 提示，不注入返工
    assert r["p2_hint_count"] >= 2 and r["p2_hint_count"] == len(r["p2_hints"])
    assert all(h["level"] == "P2" for h in r["p2_hints"])
    assert r["mental_template_repeat_count"] >= 1
    assert r["amount_motif_repeat_count"] >= 1
    kinds = {h["kind"] for h in r["p2_hints"]}
    assert "心理模板复读" in kinds and "账目复读" in kinds
    assert (r["final_debug"].get("counts") or {}).get("mental_template_repeat") >= 1
    assert (r["final_ledger"].get("counts") or {}).get("amount_motif_repeat", 0) == 0  # AO 是跨场账本，不是金额计频
    assert len(calls) == 1  # 无第二次返工调用


def test_as_run_onebrain_chapter_silent_fallback_blocks_draft():
    from server.services.onebrain_service import TEMP_VERIFY_FAIL_MSG, run_onebrain_chapter

    for sent, actual in ((False, None), (True, 0.7), (None, 0.8)):
        calls: list[dict] = []

        def fake(role, messages, _sent=sent, _actual=actual, **kw):
            calls.append({"role": role, "kw": dict(kw)})
            return {
                "ok": True, "text": "沈砚低头抄完最后一页。", "tier_used": "workbuddy",
                "model": "DeepSeek-V4.1-Flash", "temperature_sent": _sent,
                "request_temperature": _actual,
            }

        r = run_onebrain_chapter(INPUTS, model="DeepSeek-V4.1-Flash", chat_fn=fake)
        assert r["ok"] is False and r["blocked"] is True
        assert r["final_text"] == "" and r["temperature_verified"] is False
        assert TEMP_VERIFY_FAIL_MSG in r["error"]
        assert r["temperature_warning"] and len(r["temperature_audit"]) == 1
        assert r["temperature_audit"][0]["verified"] is False
        assert len(calls) == 1
        assert r["p2_hint_count"] == 0 and r["p2_hints"] == []


def test_as_inputs_from_context_parses_card_and_trims_outline():
    from server.services.onebrain_service import ONEBRAIN_MAX_OUTLINE_CHARS, inputs_from_context

    card = (
        "# 章纲卡 · 第02章《试》\n\n"
        "## 一、本章必发生的 3 件事\n"
        "1. 沈砚被徐昭单独提审，逼他交出官册来历。\n"
        "2. 他当堂翻出徐昭的死法，却不能说出口。\n\n"
        "## 二、必须扣留（信息边界）\n- 不许提前说出死法全文。\n\n"
        "## 三、章末钩子\n"
        "徐昭把一页户籍压在茶盏下，推到他面前。\n\n"
        "## 四、视角与 POV 不知道什么\n- POV：沈砚。\n\n"
        "## 五、给写手的口气与拍感\n"
        "冷、紧、带算盘；短句。\n第二行不要进口气\n"
    )
    ctx = {"parts": [
        {"label": "章纲卡（写手指令）", "text": card},
        {"label": "总纲（书级卖点/冲突引擎/主角弧）", "text": "总纲内容" * 200},
        {"label": "文风指纹", "text": "冷硬白描"},
    ]}
    inp = inputs_from_context(book_name="建康生死簿", chapter=2, instruction="这一章要压着写。",
                              ctx=ctx, card_text=card)
    assert list(inp.keys()) == ["title", "chapter", "outline", "chapter_event",
                                "ending_stop", "tone", "target_words",
                                "prev_state", "prev_tail", "prev_facts", "prev_block", "rule_cost_note"]
    assert inp["chapter"] == "2" and inp["title"] == "建康生死簿"
    assert inp["prev_state"] == "" and inp["prev_tail"] == "" and inp["prev_facts"] == "" and inp["prev_block"] == ""
    assert inp["rule_cost_note"].startswith("按需")
    assert len(inp["outline"]) <= ONEBRAIN_MAX_OUTLINE_CHARS and inp["outline"].endswith("…")
    assert "沈砚被徐昭单独提审" in inp["chapter_event"]
    assert "补充要求：这一章要压着写。" in inp["chapter_event"]
    assert inp["ending_stop"] == "徐昭把一页户籍压在茶盏下，推到他面前。"
    assert inp["tone"] == "冷、紧、带算盘；短句。"
    assert inp["target_words"] == "3000"
    for k in ("plan", "events", "narration", "voices", "gate", "style_quant"):
        assert k not in inp

    # 默认上下文有总纲 + 世界观「规则与代价」时：精简总纲必须给规则代价留位置
    ctx2 = {"parts": [
        {"label": "总纲（书级卖点/冲突引擎/主角弧）", "text": "总纲内容" * 200},
        {"label": "世界观设定（世界本身）", "text": "## 一、力量体系\n修炼。\n\n## 五、规则与代价\n每次翻页耗一滴心头血；没有名字的人查不到；查错会反噬三日。\n"},
    ]}
    inp2 = inputs_from_context(book_name="书", chapter=1, ctx=ctx2, card_text="")
    assert len(inp2["outline"]) <= ONEBRAIN_MAX_OUTLINE_CHARS
    assert "规则与代价：" in inp2["outline"]
    assert "每次翻页耗一滴心头血" in inp2["outline"]