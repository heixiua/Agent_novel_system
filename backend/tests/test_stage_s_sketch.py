# -*- coding: utf-8 -*-
"""阶段S：单 agent 速写通道（chapter_sketch）单测。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ctx(card="## 一、本章必发生的 3 件事\n1. 送面丢三分钟。\n", vol="", voices=""):
    parts = [
        {"label": "章纲卡（写手指令）", "text": card},
        {"label": "卷纲（第1卷目标与弧表）", "text": vol},
        {"label": "出场人物声纹", "text": voices},
    ]
    return {"ok": True, "parts": parts}


def test_s1_sketch_prompt_registered_and_only_three_redlines():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    a = get_prompt("chapter_sketch")
    assert a.version == "2" and a.role == "writer"
    assert set(a.vars) == {
        "chapter", "volume", "chapter_card", "prev_or_core", "style_name", "target_words", "tone",
    }
    b = a.body
    assert "先在内部想清楚这一章的拍、每个人物的生计口气和章末停点，再落笔" in b
    assert "对白照角色卡的生计口气写" in b  # 阶段T：口气根从脾气钩子换成生计口气
    assert "不新增事实、数字、人物、道具、承诺" in b
    assert "不换 POV" in b
    assert "不提前说出「必须扣留」里的信息" in b
    # 明确不给：量化阈值 / 态度词表 / 正反例 / 「不许/必须」条款 / beat 日志
    assert "不许" not in b
    assert b.replace("必须扣留", "").count("必须") == 0
    for banned in ("2200", "2800", "900", "55%", "CV", "态度词", "正例", "反例", "beat", "量化"):
        assert banned not in b, banned
    # 旧 chapter_draft 未被覆盖（仍是旧 v6 多段指令）
    assert get_prompt("chapter_draft").version == "6"


def test_s1_prepare_inputs_from_context(tmp_path: Path):
    from server.services import chapter_sketch_service as S

    root = tmp_path
    (root / "outlines" / "00_元数据").mkdir(parents=True)
    (root / "outlines" / "00_元数据" / "book.json").write_text(json.dumps({
        "protagonist": "陈渡",
        "one_line_idea": "骑手追查被借走的三分钟。",
        "chapter_seed": {"opening_event": "深夜送面到302。"},
    }, ensure_ascii=False), encoding="utf-8")
    long_vol = "第一卷卷契约：找回三分钟。\n" + ("无关背景。" * 200) + "\n| 1 | 送面丢三分钟 | 主线01 |\n"
    ctx = _ctx(vol=long_vol, voices="陈渡：句长4–9字；脾气钩子「越急越嘴硬，手上先把电驴支稳」；态度样本「行，那我自己来。」")
    inp = S.prepare_sketch_inputs(ctx, 1, style_name="fanqie_dialian", target_words=2500, root=root)
    assert len(inp["volume"]) <= 800
    assert "| 1 |" in inp["volume"]
    assert inp["style_name"] == "番茄爽文·打脸升级流"
    assert inp["target_words"] == "2500"
    assert "越急越嘴硬" in inp["tone"] and "陈渡" in inp["tone"]
    assert inp["prev_or_core"].startswith("核心卡（首章）：")
    assert "骑手追查被借走的三分钟" in inp["prev_or_core"]


def test_s1_prev_tail_300_chars_for_chapter_gt1(tmp_path: Path):
    from server.services import chapter_sketch_service as S

    ch = tmp_path / "chapters"
    ch.mkdir()
    text = "开头内容" * 40 + "结尾最后一句话。" * 10
    (ch / "第01章.md").write_text(text, encoding="utf-8")
    inp = S.prepare_sketch_inputs(_ctx(), 2, style_name="x", root=tmp_path)
    assert inp["prev_or_core"].startswith("上一章结尾：")
    tail = inp["prev_or_core"].split("\n", 1)[1]
    assert len(tail) <= 300
    assert "结尾最后一句话" in tail


def test_s1_generate_single_call_and_no_quant_leak(tmp_path: Path):
    from server.services import chapter_sketch_service as S

    calls: list[dict] = []

    def fake_chat(role, messages, **kw):
        calls.append({"role": role, "messages": messages, **kw})
        return {"ok": True, "text": "```text\n正文第一段。\n\n“行，那我自己来。”\n```",
                "model": "fake-model", "tier_used": "fake-tier"}

    ctx = _ctx(
        card="## 一、本章必发生的 3 件事\n1. 送面。\n## 二、必须扣留（信息边界）\n- 不说破。",
        voices="陈渡：脾气钩子「越急越嘴硬」；态度样本「行。」",
    )
    res = S.generate_chapter_sketch(
        ctx, 1, style_name="fanqie_dialian", target_words=2500,
        root=tmp_path, model="fake-model", chat_fn=fake_chat,
    )
    assert res["ok"] is True
    assert res["calls"] == 1 and len(calls) == 1
    assert calls[0]["role"] == "writer"
    assert calls[0]["model"] == "fake-model"
    prompt = calls[0]["messages"][0]["content"]
    assert "送面。" in prompt and "必须扣留" in prompt
    assert "越急越嘴硬" in prompt and "番茄爽文·打脸升级流" in prompt
    assert "2200" not in prompt and "55%" not in prompt and "态度词" not in prompt
    assert res["text"].startswith("正文第一段。")

    bad = S.generate_chapter_sketch(ctx, 1, chat_fn=lambda *a, **k: {"ok": False, "error": "boom"})
    assert bad["ok"] is False and bad["calls"] == 1 and "boom" in bad["error"]


def test_s1_not_wired_into_default_pipeline():
    sim = (ROOT / "backend/server/services/scene_sim_service.py").read_text(encoding="utf-8")
    bs = (ROOT / "backend/server/services/book_bootstrap_service.py").read_text(encoding="utf-8")
    assert "chapter_sketch" not in sim
    assert "generate_chapter_sketch" not in bs
    assert (ROOT / "backend/server/prompting/prompts/chapter_sketch.md").is_file()