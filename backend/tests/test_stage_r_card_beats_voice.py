# -*- coding: utf-8 -*-
"""阶段R：章纲卡 5 节 + beats 松绑（idle）+ 声纹防复读/逐角色钩子。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_r1_card_required_five_sections_and_prompts():
    from server.prompting.registry import get_prompt, reload_prompts
    from server.services.book_bootstrap_service import _CARD_REQUIRED

    want = (
        "## 一、本章必发生的 3 件事",
        "## 二、必须扣留（信息边界）",
        "## 三、章末钩子",
        "## 四、视角与 POV 不知道什么",
        "## 五、给写手的口气与拍感",
    )
    assert tuple(_CARD_REQUIRED) == want
    reload_prompts()
    for pid in ("chapter_card_next", "chapter_bootstrap"):
        body = get_prompt(pid).body
        for h in want:
            assert h in body, (pid, h)
        assert "≤ 900 汉字" in body
        assert "必须扣留" in body
        assert "数字配额" in body
        assert "脾气钩子" in body


def test_r1_legacy_twelve_section_card_read_compatible(tmp_path: Path):
    from server.services.book_consistency import check_tone_leaks
    from server.services.chapter_card_service import has_chapter_card

    legacy = "# 章纲卡 · 第01章\n\n## 一、章节作用\n立人设。\n\n## 十二、信息边界\n只说缺页。\n"
    p = tmp_path / "outlines" / "02_章纲卡" / "第01章.md"
    p.parent.mkdir(parents=True)
    p.write_text(legacy, encoding="utf-8")
    assert has_chapter_card(tmp_path, 1) is True
    assert check_tone_leaks(chapter_card_md=legacy) == []


def test_r2_prompts_beat_relax_and_detail_rights():
    from server.prompting.registry import get_prompt, reload_prompts
    from server.prompting.style_library import QUANT

    reload_prompts()
    narr = get_prompt("scene_narration").body
    assert "idle" in narr and "全章 idle ≥2" in narr
    assert "voice 不再硬性每场 1 条" in narr
    assert all(k in narr for k in ("毒舌", "自嘲", "油滑"))
    assert QUANT["reasoning_flips_lo"] == 1 and QUANT["cost_paras_lo"] == 1
    assert QUANT["voice_beats_lo"] == 2 and QUANT["idle_beats_lo"] == 2
    assert QUANT["voice_beats_per_scene"] == 0

    comp = get_prompt("scene_composer").body
    assert "只禁新增事实、数字、人物、道具、承诺" in comp
    assert "允许新增感官细节、比喻、动作过程、半句闲话/回嘴" in comp
    assert "每段 1–2 个动作，留弹性" in comp
    assert "`[idle]` 是活气闲笔" in comp

    ch = get_prompt("scene_character").body
    assert "允许扩写动作过程" in ch and "扩肉不换骨" in ch

    plan = get_prompt("scene_plan").body
    assert "本章必发生的 3 件事" in plan and "必须扣留（信息边界）" in plan
    assert "只拆章纲卡里已经写出的场景拍" not in plan


def test_r3_phrase_repeat_triggers_and_does_not():
    from server.services.gate_service import run_voice_repetition_check

    text8 = "。".join(["账上写着"] * 8) + "。"
    r = run_voice_repetition_check(text8)
    assert r["p2"] == 1 and r["p1"] == 0
    assert any(p["phrase"] == "账上写着" and p["count"] >= 8 for p in r["phrases"])
    assert any(i["kind"] == "声纹·短语复读" for i in r["result"])

    text7 = "。".join(["账上写着"] * 7) + "。他又翻了一页，墨迹不同。"
    r2 = run_voice_repetition_check(text7)
    assert r2["p2"] == 0 and r2["phrases"] == []


def test_r3_self_ref_repeat_and_collision_trigger(tmp_path: Path):
    from server.services.gate_service import run_voice_repetition_check

    canon = tmp_path / "canon"
    canon.mkdir()
    (canon / "characters.json").write_text(json.dumps({"characters": [
        {"name": "甲", "voice": "自称「小的」；脾气钩子「嘴硬心软」；态度样本「小的认账。」"},
        {"name": "乙", "voice": "自称「小的」；脾气钩子「油滑」；态度样本「小的不知道。」"},
    ]}, ensure_ascii=False), encoding="utf-8")
    body = "小的翻册。" + "小的应声。" * 7 + "窗外风紧，灯芯一跳，谁也没再开口。"
    r = run_voice_repetition_check(body, tmp_path, 1)
    kinds = [i["kind"] for i in r["result"]]
    assert "声纹·自称复读" in kinds
    assert "声纹·自称撞车" in kinds
    assert r["self_ref_counts"]["小的"] > 6
    assert any(c["ref"] == "小的" and set(c["characters"]) == {"甲", "乙"}
               for c in r["self_ref_collisions"])


def test_r3_default_self_ref_and_single_owner_do_not_trigger(tmp_path: Path):
    from server.services.gate_service import run_voice_repetition_check

    canon = tmp_path / "canon"
    canon.mkdir()
    (canon / "characters.json").write_text(json.dumps({"characters": [
        {"name": "甲", "voice": "自称「我」；脾气钩子「嘴硬」"},
        {"name": "乙", "voice": "自称「我」；脾气钩子「油滑」"},
        {"name": "丙", "voice": "自称「哥们」；脾气钩子「自嘲」"},
    ]}, ensure_ascii=False), encoding="utf-8")
    body = "我推门，我坐下，我看着他，我又起身，我心里发紧，我把纸摊开，我压低声音，我往后退了半步，我听见外头脚步，我攥住册角，我抬头。"
    r = run_voice_repetition_check(body, tmp_path, 1)
    assert r["p2"] == 0, r["result"]
    assert r["self_ref_collisions"] == []


def test_r3_per_character_hook_reports_missing_and_passes(tmp_path: Path):
    from server.services.gate_service import run_voice_repetition_check

    canon = tmp_path / "canon"
    canon.mkdir()
    (canon / "characters.json").write_text(json.dumps({"characters": [
        {"name": "甲", "voice": "脾气钩子「嘴硬心软」；态度样本「行，我认。」"},
        {"name": "乙", "voice": "句长4–9字；自称「小的」；没有写脾气样儿。"},
        {"name": "丙", "voice": "脾气钩子「油滑」；态度样本「您抬抬手。」"},
    ]}, ensure_ascii=False), encoding="utf-8")
    (canon / "chapter_cast_第01章.md").write_text(
        "| 角色 | 等级 | 作用 |\n|---|---|---|\n| 甲 | A | POV |\n| 乙 | B | 挡路 |\n| 丙 | C | 递线索 |\n",
        encoding="utf-8",
    )
    body = "甲把册页翻过去。\n\n“行，我认。”甲说。\n\n窗外风紧，灯芯一跳，谁也没再开口。\n"
    r = run_voice_repetition_check(body, tmp_path, 1)
    assert r["missing_hooks"] == ["乙"]
    assert any(i["kind"] == "声纹·角色缺脾气钩子" and "乙" in i["detail"] for i in r["result"])

    # 补齐乙的钩子后不再报
    (canon / "characters.json").write_text(json.dumps({"characters": [
        {"name": "甲", "voice": "脾气钩子「嘴硬心软」"},
        {"name": "乙", "voice": "脾气钩子「被逼急了先笑再骂」"},
        {"name": "丙", "voice": "脾气钩子「油滑」"},
    ]}, ensure_ascii=False), encoding="utf-8")
    r2 = run_voice_repetition_check(body, tmp_path, 1)
    assert r2["missing_hooks"] == [] and r2["p2"] == 0


def test_r3_q_sample_phrase_caught():
    from server.services.gate_service import find_repeated_phrases

    p = ROOT / "backend" / "tests" / "fixtures" / "stage_q_sample.txt"
    assert p.is_file(), f"缺少阶段Q样张：{p}"
    phrases = find_repeated_phrases(p.read_text(encoding="utf-8"))
    assert any(x["phrase"] == "账上写着" and x["count"] >= 8 for x in phrases), phrases
