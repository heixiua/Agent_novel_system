# -*- coding: utf-8 -*-
"""阶段Q：量化撤出写手 prompt（方案3）+ 断卷纲/章纲卡口气链（方案1）+ book_world 章号冲突修复。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _composer_body() -> str:
    return (ROOT / "backend" / "server" / "prompting" / "prompts" / "scene_composer.md").read_text(encoding="utf-8")


def test_q1_scene_composer_numeric_threshold_lines_le_4():
    body = _composer_body()
    # 只数“给写手的数字硬线”（≥/≤/数字–数字+汉字），正文编号不计
    pat = re.compile(r"(?:≥|≤)\s*\d|\d+\s*[–-]\s*\d+\s*个?(?:汉字|字)|\d+\s*个汉字")
    hits = [ln.strip() for ln in body.splitlines() if pat.search(ln)]
    assert len(hits) <= 4, hits
    assert len(hits) == 4, hits
    joined = "\n".join(hits)
    assert "2200–2800" in joined and "≥900" in joined and "≤120" in joined and "≤2" in joined
    for old in ("活气量化", "态度词/千字", "情绪对白", "单段中位数", "900–1500",
                "旁白每 100 字", "感叹号全章 **2 个**", "至少 2、至多 2"):
        assert old not in body, old


def test_q1_writer_limits_only_four_items():
    from server.prompting.style_library import QUANT, WRITER_LIMITS, _render_quant, render_style_contract

    assert len(WRITER_LIMITS) == 4
    assert WRITER_LIMITS == {
        "chapter_words": (QUANT["chapter_words_lo"], QUANT["chapter_words_hi"]),
        "dialogue_han_min": QUANT["dialogue_han_lo"],
        "para_longest": QUANT["para_longest_max"],
        "exclamation_max": QUANT["exclamation_max"],
    }
    rendered = "\n".join(_render_quant())
    for forbidden in ("活气契约", "态度词", "情绪对白", "CV", "短段", "模板", "deai_"):
        assert forbidden not in rendered, forbidden
    contract = render_style_contract("冷峻")
    assert "活气契约" not in contract and "deai_" not in contract
    assert "态度词/千字" not in contract and "情绪对白占比" not in contract
    assert "交付硬线（写手只记这 4 条）" in contract


def test_q1_dialogue_floor_only_reports_shortfall_without_inserting():
    from server.services import scene_sim_service as S

    text = "他推开门。\n\n“就这点？”他把账册一推。"
    scenes = [{"events": [
        {"seq": 1, "actor": "甲", "line": "这是一句还没有出现在正文里的关键台词"},
        {"seq": 2, "actor": "乙", "line": "这是第二句还没有出现在正文里的关键台词"},
    ]}]
    out, shortfall = S._ensure_dialogue_floor(text, scenes, floor=900)
    assert out == text, "阶段Q：不得插句/改正文"
    assert shortfall > 0
    assert "低声接了一句" not in out
    assert shortfall == 900 - S._dialogue_hanzi(text)


def test_q1_alive_check_p2_alert_and_no_exclaim_lower(monkeypatch):
    from server.services import gate_service as G

    # 全篇无感叹号也不该报“感叹号不足”（下限已取消）
    r = G.run_alive_check("他推开门，走到桌边坐下。桌上放着一只旧碗。")
    assert r["ok"] is True and r["p1"] == 0
    kinds = [i["kind"] for i in r["result"]]
    assert not any("感叹号" in k for k in kinds), kinds
    assert all(i["level"] == "P2" for i in r["result"])
    assert r["p2"] == len(r["result"])
    assert "exclaim_lo" not in r["metrics"]["thresholds"]


def test_q1_compress_if_over_only_trims_to_hard_cap(monkeypatch):
    """压缩只按时长上限裁剪，不再因为对白比例拒收（不偏置先删叙述）。"""
    from server.services import scene_sim_service as S

    long_text = "甲" * 2600 + "\n\n“短。”"   # 2600 汉字，超过 2800? 改长一点
    long_text = "甲" * 2900 + "\n\n“短。”"

    def fake_chat(role, messages, **kw):
        return {"ok": True, "text": "乙" * 2400 + "\n\n“短。”", "model": "fake"}

    monkeypatch.setattr(S, "_scene_chat", fake_chat, raising=False)
    # 直接调用时 chat_fn 是参数，不依赖全局 llm
    out = S._compress_if_over(long_text, 1, model="fake", chat_fn=fake_chat, cancel_check=None)
    assert S._hanzi_count(out) <= 2800
    assert S._hanzi_count(out) < S._hanzi_count(long_text)


def test_q2_tone_leak_volume_positive_and_negative():
    from server.services.book_consistency import check_tone_leaks

    bad = "## 〇、卷契约与对标回看\n卷契约：本卷末交账。\n对标回看：不学《冒姓琅琊》，本卷对白冷硬，报价先于抱怨。"
    hits = check_tone_leaks(volume_md=bad)
    assert len(hits) == 1 and hits[0]["code"] == "volume_tone_leak"
    assert hits[0]["level"] == "P2" and "卷纲写了口气指令" in hits[0]["message"]

    good = "## 〇、卷契约与对标回看\n对标回看：不学它每章都靠插科打诨收尾，不学它靠信息碾压推进；人物口气由风格与角色声纹决定。"
    assert check_tone_leaks(volume_md=good) == []

    with_hook = "## 〇、卷契约与对标回看\n对标回看：不学它靠语气压人；人物脾气钩子「嘴硬心软」。"
    assert check_tone_leaks(volume_md=with_hook) == []


def test_q2_tone_leak_chapter_card_positive_and_negative():
    from server.services.book_consistency import check_tone_leaks

    bad = "## 五、给写手的口气与拍感\n- 声纹：冷硬克制，像在算账，报价先于抱怨。\n## 六、本章禁止\n- 不许说破"
    hits = check_tone_leaks(chapter_card_md=bad)
    assert len(hits) == 1 and hits[0]["code"] == "card_tone_leak"
    assert hits[0]["level"] == "P2" and "声纹抄了冷硬模板" in hits[0]["message"]

    good = "## 五、给写手的口气与拍感\n- 声纹：句长4–9字；脾气钩子「嘴上占便宜、手上先护人」。\n## 六、本章禁止\n- 不许说破"
    assert check_tone_leaks(chapter_card_md=good) == []

    assert check_tone_leaks(chapter_card_md="## 五、给写手的口气与拍感\n- 禁语：冷硬模板\n- 声纹：脾气钩子「自嘲」") == []

    # 阶段R：旧 12 节卡仍读回兼容（不删旧卡支持）
    legacy = "## 四、给写手的硬规则\n- 声纹：冷硬克制，像在算账，报价先于抱怨。\n## 五、本章禁止\n- 不许说破"
    assert len(check_tone_leaks(chapter_card_md=legacy)) == 1


def test_q3_world_prompt_volume_goal_has_no_chapter_number_conflict():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    world = get_prompt("book_world")
    assert "卷目标只写卷级概括" in world.body
    assert "一律不写「第N章」" in world.body
    assert "章号只允许出现在独立生成的 `卷纲_第1卷.md` 的章位表与第 1 卷卷弧里" in world.body
    assert "第40–43章" not in world.body
    # 旧冲突句：同段要求卷目标三卷 + 所有第N章必须≤chapter_count
    assert "所有出现的「第N章」必须在第 1–{{chapter_count}} 章内" not in world.body