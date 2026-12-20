# -*- coding: utf-8 -*-
"""阶段V：叙事结构机检（V1 节拍落地 / V2 口头禅配额 / V3 在场人闭集 / V4 规则原词 / V5 章末钩子 / V6 误报）。

注意：模块级不 import lib.* / server.*，只在测试函数内 import。
"""
from __future__ import annotations

import json

import pytest


# ============================================================ V1 节拍落地

def _narration(beats_by_scene: dict) -> dict:
    return {"scenes": [
        {"scene_index": idx, "beats": beats}
        for idx, beats in beats_by_scene.items()
    ]}


def test_v1_beat_landing_positive_and_negative():
    from server.services.narrative_quality_service import run_beat_landing_check

    narration = _narration({
        1: [
            {"type": "voice", "text": "行，铁疙瘩你半夜叫魂，我耳朵伺候着。叫不全，谁也别想睡。"},
            {"type": "reasoning", "flip": True, "text": "他手指头冻得发木，电话打过去响了七八声，忙音。"},
            {"type": "cost", "text": "烟盒压平，在上面划出三个字只划了一半。"},
            {"type": "idle", "text": "二楼有个窗户被人推开半扇，探出个脑袋又缩回去。"},
            {"type": "observation", "text": "桌沿有一道新刻的浅痕，不像是旧伤。"},
        ],
        2: [
            {"type": "voice", "text": "鞋都替我摆上了，嘴上还往外撵，这楼道里规矩比外头大。"},
            {"type": "reasoning", "flip": True, "text": "她怕的是那册子，不是这张脸。"},
            {"type": "cost", "text": "他把名字写进册子，三个字只划出一半露在外面。"},
            {"type": "idle", "text": "楼道灯泡忽明忽暗，门缝底下塞着张送奶条子。"},
        ],
        3: [
            {"type": "reasoning", "flip": False, "text": "窗外有风。"},
        ],
    })
    body = (
        "门开了一条缝。周为民说：“行，铁疙瘩你半夜叫魂，我耳朵伺候着！叫不全，谁也别想睡。”\n"
        "他手指头冻得发木，电话拨过去响了七八声，忙音。烟盒压平，在上面划出三个字，只划了一半。\n"
        "楼道灯泡忽明忽暗，门缝底下塞着张送奶条子。\n"
    )
    r = run_beat_landing_check(body, narration)
    assert r["ok"] is True and r["status"] == "checked"
    missed = {(m["scene"], m["beat_kind"]) for m in r["missed"]}
    # 落地的：s1 voice（标点/语气词改写）、s1 推理（关键短语 ≥8 字）、s1 cost（高覆盖）、s2 idle（高覆盖）
    assert (1, "voice") not in missed
    assert (1, "reasoning_flip") not in missed
    assert (1, "cost") not in missed
    assert (2, "idle") not in missed
    # 未落地的：s2 voice / s2 推理 / s2 cost 都是 P1；s1 idle 是 P2
    assert (2, "voice") in missed
    assert (2, "reasoning_flip") in missed
    assert (2, "cost") in missed
    assert (1, "idle") in missed
    lv = {(m["scene"], m["beat_kind"]): lv_ for m in r["missed"]
          for lv_ in [next(i["level"] for i in r["result"] if m["excerpt"] in i["detail"])]}
    assert lv[(2, "voice")] == "P1"
    assert lv[(2, "reasoning_flip")] == "P1"
    assert lv[(2, "cost")] == "P1"
    assert lv[(1, "idle")] == "P2"
    # observation 与非 flip reasoning 不查
    assert all(m["type"] not in ("observation",) for m in r["missed"])
    assert all(m["beat_kind"] != "reasoning_flip" or m["scene"] != 3 for m in r["missed"])
    # detail 必须写清：场次 / beat 类型 / 原文前 30 字 / 覆盖率
    d = r["result"][0]["detail"]
    assert "覆盖率" in d and "原文前30字" in d and "第" in d and "场" in d
    assert r["p1"] == 3 and r["p2"] == 1


def test_v1_beat_landing_thresholds_and_short_beat():
    from server.services import narrative_quality_service as nq

    assert nq.BEAT_LANDING_COVERAGE_MIN == 0.55
    assert nq.BEAT_LANDING_LCS_MIN == 8
    # 短 beat（<4 字）：原样出现在正文即算落地，不出现即未落
    r = nq.run_beat_landing_check("账册落在地上，没人去捡。",
                                  _narration({1: [{"type": "voice", "text": "没人去捡"},
                                                  {"type": "voice", "text": "别动"}]}))
    missed = [m["excerpt"] for m in r["missed"]]
    assert "没人去捡" not in missed and "别动" in missed


def test_v1_beat_landing_unavailable_when_no_narration():
    from server.services.narrative_quality_service import run_beat_landing_check

    r = run_beat_landing_check("正文", {"foo": 1})
    assert r["ok"] is True and r["status"] == "unavailable" and r["result"] == []


# ============================================================ V2 口头禅配额 + 2-3 字词复读

def _book_with_roles(tmp_path):
    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "角色.md").write_text(
        "# 角色\n\n## 周为民\n- 声纹：句长中位8–14字；口头禅「先说好」；自称「我」\n\n"
        "## 米雪娥\n- 声纹：句长中位8–14字；口头禅「你记着点」；自称「我这把年纪」\n\n"
        "## 陈小满\n- 声纹：句长中位8–14字；口头禅「这事我签不了」；自称「我」\n",
        encoding="utf-8",
    )
    return root


def test_v2_catchphrase_quota_and_repeat_words(tmp_path):
    from server.services.narrative_quality_service import run_catchphrase_quota_check

    root = _book_with_roles(tmp_path)
    body = (
        "周为民说：“先说好，今晚就这一回。”米雪娥说：“你记着点。”"
        "周为民把红绳往门把手上绕了一圈，又绕一圈，红绳勒紧了。周为民看了一眼。"
        "“你记着点，”米雪娥又说，“你记着点。”陈小满说：“这事我签不了。”"
        "门把手上，红绳没动，红绳绷直了，红绳底下压着门牌。"
        "周为民没吭声，周为民把红绳解下来，红绳缠回手上。周为民走了。"
        "周为民回过头，周为民把门带上。"
    )
    r = run_catchphrase_quota_check(body, root)
    assert r["ok"] is True
    kinds = [i["kind"] for i in r["result"]]
    # 米雪娥「你记着点」3 次 > 2 → P2；周为民「先说好」1 次、陈小满「这事我签不了」1 次不报
    over = [i for i in r["result"] if i["kind"] == "声纹·口头禅超配额"]
    assert len(over) == 1 and "米雪娥" in over[0]["detail"] and "你记着点" in over[0]["detail"]
    assert over[0]["level"] == "P2"
    assert r["catchphrase_counts"]["米雪娥·你记着点"] == 3
    assert r["catchphrase_counts"]["周为民·先说好"] == 1
    # 红绳 7 次 <8？——上面正好 7 次；补齐到 8 验证 2-3 字词复读
    body2 = body + "红绳还在。"
    r2 = run_catchphrase_quota_check(body2, root)
    assert "声纹·2-3字词复读" in [i["kind"] for i in r2["result"]]
    top_words = [w["word"] for w in r2["repeat_words"]]
    assert "红绳" in top_words and top_words[0] == "红绳"
    assert r2["repeat_words"][0]["count"] == 8
    # 专名不进入 2-3 字复读（周为民出现 10 次不报）
    assert all(w["word"] != "周为民" for w in r2["repeat_words"])
    assert all("周为" not in w["word"] and "为民" not in w["word"] for w in r2["repeat_words"])
    # 1 字高频只进 metrics，不告警
    assert any(c["word"] == "绳" for c in r2["char_repeat_top"])
    assert all("绳" != i["kind"] for i in r2["result"])
    assert "声纹·口头禅超配额" in kinds


def test_v2_stop_chars_and_default_self_ref_not_flagged(tmp_path):
    from server.services.narrative_quality_service import run_catchphrase_quota_check

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "角色.md").write_text(
        "## 甲\n- 声纹：口头禅「」；自称「我」\n", encoding="utf-8")
    # 虚词高频：\"他的 / 一个 / 不是\" 不该进 2-3 字词复读
    body = "他的一个不是。" * 10 + "我我我我我我我我我我。"
    r = run_catchphrase_quota_check(body, root)
    assert r["result"] == []
    assert r["repeat_words"] == []


def test_v2_voices_injection_annotates_catchphrase():
    from server.routers.production_context import _annotate_catchphrase_quota

    v = "周为民：句长中位8–14字；口头禅「先说好」；自称「我」；脾气温吞"
    out = _annotate_catchphrase_quota(v)
    assert "口头禅「先说好」（全章至多 1 次）" in out
    # 幂等：第二次不重复加注
    assert _annotate_catchphrase_quota(out) == out
    # 没有口头禅的原样返回
    assert _annotate_catchphrase_quota("周为民：句长短，话少") == "周为民：句长短，话少"


def test_v2_prompts_quota_landed():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    cast = get_prompt("book_cast")
    comp = get_prompt("scene_composer")
    ch = get_prompt("scene_character")
    assert cast.version == "10" and comp.version == "15" and ch.version == "5"
    for s in ("至多 1 条", "每章最多用 1 次", "你记着点", "先说好", "两个角色的口头禅不得相同", "自称同章 ≤3 次"):
        assert s in cast.body, s
    assert "口头禅不是每句都能用的词" in comp.body
    assert "全章至多 1 次" in comp.body and "（全章至多 1 次）" in comp.body
    assert "口头禅不是每句都能用的词" in ch.body and "至多 3 次" in ch.body


# ============================================================ V3 在场人闭集

def test_v3_plan_presence_check_p1_and_p2():
    from server.services.narrative_quality_service import run_plan_presence_check

    known = ["周为民", "米雪娥", "陈小满"]
    plan = {"scenes": [
        {"id": "s1", "present": ["周为民", "米雪娥"],
         "conflict": "周为民拦住米雪娥要她交出登记册。", "turn": "米雪娥松口。",
         "result": "周为民拿到门牌号。", "must_hit": ["周为民逼米雪娥说出名字"]},
        {"id": "s2", "present": ["周为民", "陈小满"],
         "conflict": "陈小满正被住户往楼道外赶。", "turn": "周为民把门堵住。",
         "result": "陈小满站住。", "must_hit": ["家中住户把陈小满从楼道往外赶"]},
        {"id": "s3", "present": ["住户"],
         "conflict": "两人对峙。", "turn": "—", "result": "—", "must_hit": "—"},
        {"id": "s4", "present": [],
         "conflict": "无人。", "turn": "—", "result": "—", "must_hit": "—"},
    ]}
    r = run_plan_presence_check(plan, known)
    assert r["ok"] is True
    p1 = [i for i in r["result"] if i["level"] == "P1"]
    p2 = [i for i in r["result"] if i["level"] == "P2"]
    assert len(p1) == 2
    assert any("住户" in i["detail"] and "不在角色表" in i["detail"] for i in p1)
    assert any("present 为空" in i["detail"] for i in p1)
    assert len(p2) == 2
    assert all(i["kind"] == "在场人·不在场的人" for i in p2)
    assert all("住户" in i["detail"] for i in p2)
    assert p2[0]["detail"].count("s2") >= 1
    # s1 干净：只写 present 里的实名 → 不报
    assert all("s1）" not in i["detail"] for i in r["result"])


def test_v3_plan_presence_clean_and_no_known():
    from server.services.narrative_quality_service import run_plan_presence_check

    plan = {"scenes": [{"id": "s1", "present": ["甲", "乙"], "conflict": "甲推乙。",
                        "turn": "乙退。", "result": "甲赢。", "must_hit": ["甲逼乙签字"]}]}
    assert run_plan_presence_check(plan, ["甲", "乙"])["result"] == []
    # 没给角色表时不做 present 合法性判断，但仍扫称谓
    plan2 = {"scenes": [{"id": "s1", "present": ["甲"], "conflict": "邻居冲进来。"}]}
    r2 = run_plan_presence_check(plan2, None)
    assert [i["kind"] for i in r2["result"]] == ["在场人·不在场的人"]


def test_v3_scene_plan_prompt_landed():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    p = get_prompt("scene_plan")
    # 阶段AH：v6→v7（max_turns 每场下限 4 + 全章 ≥24 回合 + 正反例）
    assert p.version == "7"
    for s in ("在场人闭集", "住户", "邻居", "那人", "有人", "谁的、在哪、什么状态", "继承上一场的状态"):
        assert s in p.body, s


# ============================================================ V4 规则原词

def test_v4_rule_terms_ability_block_and_paraphrase_flag(tmp_path):
    from server.services.narrative_quality_service import (
        extract_rule_terms, run_rule_terms_check,
    )

    root = tmp_path / "book"
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    volume = (
        "# 第 1 卷卷纲\n\n## 三、阶段设计（四阶段）\n"
        "能力规则：每夜播报「三遍」；被点名者次日从他人记忆里「匀速剥落」；当街念全名一次「剥落加速」。\n"
    )
    (root / "outlines" / "01_大纲与规划" / "卷纲_第1卷.md").write_text(volume, encoding="utf-8")
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "## 二、必须扣留（信息边界）\n- 放行规则：每夜「三遍」、次日「匀速剥落」、「剥落加速」。\n",
        encoding="utf-8")
    ex = extract_rule_terms(volume)
    assert ex["source"] == "ability_block"
    assert ex["terms"] == ["三遍", "匀速剥落", "剥落加速"]

    # 正文三个原词全出现 → 不报
    good = "这名字每晚念三遍，第二日就从旁人记忆里匀速剥落，当街念全名一次剥落加速。"
    rg = run_rule_terms_check(good, root, 1)
    assert rg["result"] == []

    # 正文把「匀速剥落」写成「少一截」→ P2，detail 写出改写词
    bad = "这名字每晚念三遍，第二日就少一截，当街念全名一次剥落加速。"
    rb = run_rule_terms_check(bad, root, 1)
    kinds = [i["kind"] for i in rb["result"]]
    assert kinds == ["规则·原词没进正文"]
    assert rb["result"][0]["level"] == "P2"
    assert "匀速剥落" in rb["result"][0]["detail"]
    assert "少一截" in rb["result"][0]["detail"]
    assert "0 次" in rb["result"][0]["detail"]


def test_v4_fallback_on_legacy_volume_flags_shaoyijie(tmp_path):
    from server.services.narrative_quality_service import (
        extract_rule_terms, run_rule_terms_check,
    )

    root = tmp_path / "book"
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    volume = (
        "# 第 1 卷卷纲\n\n## 三、阶段设计（四阶段）\n"
        "- 释放的信息：硬规则三条——收音机每晚三点十七播三遍，被点名者次日从他人记忆里匀速剥落，当街念全名一次剥落加速。\n"
    )
    (root / "outlines" / "01_大纲与规划" / "卷纲_第1卷.md").write_text(volume, encoding="utf-8")
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "## 二、必须扣留（信息边界）\n- 放行规则：每晚三遍、次日剥落、念全名加速。\n", encoding="utf-8")
    ex = extract_rule_terms(volume)
    assert ex["source"] == "fallback_lexicon"
    assert ex["terms"] == ["三遍", "剥落", "加速"]
    body = "这名字每晚过三遍，隔天少一截，当街念全名就快一截。"
    r = run_rule_terms_check(body, root, 1)
    detail = " ".join(i["detail"] for i in r["result"])
    assert "「剥落」正文出现 0 次" in detail
    assert "少一截" in detail and "快一截" in detail
    assert "「三遍」" not in detail  # 三遍正文出现了


def test_v4_withheld_rule_terms_in_card_are_skipped(tmp_path):
    """章纲卡「二、必须扣留」里带扣留语义的规则原词＝本章特意扣留，不算没进正文。"""
    from server.services.narrative_quality_service import extract_rule_terms, run_rule_terms_check

    root = tmp_path / "book"
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    volume = (
        "# 第 1 卷卷纲\n\n**卷契约**：……读者读完这一卷应得的阶段性答案：能力规则：钟锤每夜整点只敲「一账」，"
        "先敲「三声警示」、后敲「三声姓名」，敲完需重新「上弦」，被敲中者「次日必忘」。"
        "钟为什么要敲、上头有没有「老爷」，这一卷一个字不答。\n"
    )
    (root / "outlines" / "01_大纲与规划" / "卷纲_第1卷.md").write_text(volume, encoding="utf-8")
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 章纲卡\n\n## 二、必须扣留（信息边界）\n"
        "- 「三声警示」「三声姓名」的顺序本章不许出现，只能到第 8 章。\n"
        "- 放行规则：每夜「一账」，敲完要重新「上弦」，被敲中者「次日必忘」。\n\n"
        "## 三、章末钩子\n他听见下一遍报出来的名字，是自己的。\n",
        encoding="utf-8")
    ex = extract_rule_terms(volume)
    assert ex["source"] == "ability_block"
    # 只取「能力规则：」到第一个「。」为止；后面反问句里的「老爷」不算规则原词
    assert ex["terms"] == ["一账", "三声警示", "三声姓名", "上弦", "次日必忘"]

    body = "一账只敲一夜，敲完要重新上弦；被敲中的人隔天就记不住。"
    r = run_rule_terms_check(body, root, 1)
    details = [i["detail"] for i in r["result"]]
    assert len(details) == 1 and "「次日必忘」正文出现 0 次" in details[0]
    assert r["term_stats"]["三声警示"]["withheld_in_card"] is True
    assert r["term_stats"]["一账"]["withheld_in_card"] is False

    # 全部原词都被本章扣留 → unavailable，不误报、不封门
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "## 二、必须扣留（信息边界）\n- 「一账」「三声警示」「三声姓名」「上弦」「次日必忘」本章都不放。\n",
        encoding="utf-8")
    r2 = run_rule_terms_check("随便写点什么。", root, 1)
    assert r2["status"] == "unavailable" and r2["result"] == []


def test_v4_prompts_rule_original_words_landed():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    vo = get_prompt("book_volume_outline")
    nxt = get_prompt("chapter_card_next")
    boot = get_prompt("chapter_bootstrap")
    comp = get_prompt("scene_composer")
    ch = get_prompt("scene_character")
    assert vo.version == "6"
    for s in ("能力规则：", "「」写死", "少一截", "快一截", "匀速剥落", "剥落加速"):
        assert s in vo.body, s
    for p in (nxt, boot):
        assert "原词" in p.body and "少一截" in p.body and "快一截" in p.body
        assert "不得把规则写成比喻" in p.body
    for p in (comp, ch):
        assert "规则原词不许改写" in p.body and "匀速剥落" in p.body and "少一截" in p.body


# ============================================================ V5 章末钩子

def _card_v5(hook: str = "他听见下一遍报出来的名字，是自己的。",
             heading: str = "## 三、章末钩子") -> str:
    return (
        "# 章纲卡 · 第01章《试音》\n\n"
        "## 一、本章必发生的 3 件事\n"
        "1. 周为民拧开旧收音机听三遍播报，堵门逼米雪娥当众说清规则「三遍」「匀速剥落」。（第1章位表）\n"
        "2. 陈小满被拦在楼道口。（章位表）\n"
        "3. 周为民抄下门牌号。（章位表）\n\n"
        "## 二、必须扣留（信息边界）\n"
        "- 只扣答案：谁在背后放播音。规则必须放行：每夜「三遍」、次日「匀速剥落」。\n"
        "- 周为民还不知道播音的是谁。\n\n"
        f"{heading}\n{hook}\n\n"
        "## 四、视角与 POV 不知道什么\n"
        "- POV：周为民\n- POV 本章不知道：1. 播音的是谁；2. 册子是谁的。\n\n"
        "## 五、给写手的口气与拍感\n"
        "脾气钩子「认账不认怂」：手上拧旋钮，嘴上带刺。母题句：「我这册子上不写活人的名字。」\n"
    )


def test_v5_card_required_new_heading_and_legacy_alias():
    from server.services.book_bootstrap_service import _normalize_card
    from server.services.book_bootstrap_content import _CARD_REQUIRED

    assert _CARD_REQUIRED[2] == "## 三、章末钩子"
    assert "## 三、章末停点" not in _CARD_REQUIRED
    core = {"protagonist": {"name": "周为民"}}
    # 新标题卡通过
    new = _normalize_card({"chapter_card_md": _card_v5(),
                           "chapter_cast": [{"name": "周为民"}, {"name": "米雪娥"}]}, core)
    assert "## 三、章末钩子" in new["chapter_card_md"]
    # 旧标题「三、章末停点」旧卡读回不崩（兼容）
    legacy = _normalize_card({"chapter_card_md": _card_v5(heading="## 三、章末停点"),
                              "chapter_cast": [{"name": "周为民"}, {"name": "米雪娥"}]}, core)
    assert "## 三、章末停点" in legacy["chapter_card_md"]
    # 第三节缺失（既无新标题也无旧标题）仍硬拒绝
    broken = _card_v5().replace("## 三、章末钩子\n他听见下一遍报出来的名字，是自己的。\n\n", "")
    try:
        _normalize_card({"chapter_card_md": broken,
                         "chapter_cast": [{"name": "周为民"}, {"name": "米雪娥"}]}, core)
    except ValueError as e:
        assert "## 三、章末钩子" in str(e)
    else:
        raise AssertionError("缺第三节必须报错")


def test_v5_check_card_hook_flags_closing_action_and_allows_hook():
    from server.services.book_consistency import check_card_hook

    # 正例：未解决的新信息 → 不报
    assert check_card_hook(_card_v5("他听见下一遍报出来的名字，是自己的。")) == []
    # 反例：收束动作 → P2 card_hook_closing_action
    bad = check_card_hook(_card_v5("陈小满攥着册子退了半步。"))
    assert len(bad) == 1 and bad[0]["code"] == "card_hook_closing_action"
    assert bad[0]["level"] == "P2" and "退" in bad[0]["message"]
    for closing in ("周为民把门关上了。", "楼道里灯灭了。", "周为民把三个字念了一遍。",
                    "米雪娥合上册子走了。"):
        assert check_card_hook(_card_v5(closing)), closing
    # 旧标题（三、章末停点）也能被检查到
    legacy_bad = check_card_hook(_card_v5("陈小满攥着册子退了半步。", heading="## 三、章末停点"))
    assert legacy_bad and legacy_bad[0]["code"] == "card_hook_closing_action"
    # 第三节正文为空 → P2 card_hook_missing
    miss = check_card_hook(_card_v5(""))
    assert miss and miss[0]["code"] == "card_hook_missing"
    # 旧 12 节卡（没有章末钩子/停点节）→ 不报、不崩
    assert check_card_hook("# 章纲卡\n\n## 一、章节作用\n立人设\n") == []


def test_v5_prompts_and_volume_outline_hook_landed():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    nxt = get_prompt("chapter_card_next")
    boot = get_prompt("chapter_bootstrap")
    vo = get_prompt("book_volume_outline")
    for p in (nxt, boot):
        assert "## 三、章末钩子" in p.body
        assert "## 三、章末停点" not in p.body
        assert "未解决的新问题" in p.body and "刚到手的新信息" in p.body and "刚冒出的威胁" in p.body
        assert "不接受收束动作" in p.body
        assert "他听见下一遍报出来的名字，是自己的" in p.body
        assert "陈小满攥着册子退了半步" in p.body
        # 5 节只改第三节名，未加回 12 节
        assert "## 一、本章必发生的 3 件事" in p.body
        assert "## 二、必须扣留（信息边界）" in p.body
        assert "## 四、视角与 POV 不知道什么" in p.body
        assert "## 五、给写手的口气与拍感" in p.body
    assert "不接受退半步、关门、灯灭、把字念一遍" in vo.body
    assert "未解决的新问题、刚到手的新信息或刚冒出的威胁" in vo.body


def test_v5_chapter_card_service_reads_previous_hook_both_headings(tmp_path):
    from server.services.chapter_card_service import _previous_state

    root = tmp_path / "book"
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    (root / "canon").mkdir(parents=True)
    # _previous_state 走连续性档案分支（有摘要）才会去读上一章章纲卡的钩子
    (root / "canon" / "chapter_continuity.json").write_text(
        json.dumps({"chapters": {"1": {"summary": "周为民听完三遍播报，堵门问清规则。"}}},
                   ensure_ascii=False), encoding="utf-8")
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(_card_v5(), encoding="utf-8")
    text = _previous_state(root, 2)
    assert "上一章章末钩子" in text
    assert "名字，是自己的" in text
    # 旧卡（三、章末停点）同样能读
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        _card_v5(heading="## 三、章末停点"), encoding="utf-8")
    text2 = _previous_state(root, 2)
    assert "上一章章末钩子" in text2 and "名字，是自己的" in text2


# ============================================================ V6 误报修复

def test_v6_modern_word_check_skips_modern_genres():
    from server.services.gate_service import run_modern_word_check
    from server.services import narrative_quality_service as nq

    text = "他掏出电话，又拿起塑料杯子喝了口水。"
    # 都市/现代/异能/系统 题材 → 跳过，不报 P1
    for g in ("都市异能", "现代言情", "古武异能", "系统流", "都市"):
        r = run_modern_word_check(text, genre=g)
        assert r["ok"] is True and r["status"] == "skipped"
        assert r["p1"] == 0 and r["result"] == []
        assert "不适用古装现代词黑名单" in r["skipped_reason"]
        assert nq.is_modern_genre(g) is True
    # 古装/历史题材或未给题材 → 照旧报 P1
    for g in ("历史", "古代言情", "玄幻", ""):
        r = run_modern_word_check(text, genre=g)
        assert r["ok"] is True and r["p1"] >= 1
        assert nq.is_modern_genre(g) is False


def test_v6_book_genre_read_and_run_all_uses_it(tmp_path):
    from server.services.gate_service import collect_issues, run_all
    from server.services.narrative_quality_service import book_genre

    root = tmp_path / "book"
    (root / "outlines" / "00_元数据").mkdir(parents=True)
    (root / "outlines" / "00_元数据" / "book.json").write_text(
        json.dumps({"genre": "都市异能"}, ensure_ascii=False), encoding="utf-8")
    assert book_genre(root) == "都市异能"
    text = "周为民掏出电话，拨了赵长根的号，听筒里全是塑料似的忙音。" * 6
    gates = run_all(text, "draft", root, "book")
    mw = gates["results"]["modern_word_check"]
    assert mw["status"] == "skipped" and mw["p1"] == 0
    all_issues = collect_issues(gates)
    assert "modern_word_check" not in [
        i["from"] for i in all_issues if i["level"] in ("P0", "P1")
    ]


def test_v6_speaker_attribution_check_absent_documented():
    """阶段V 核查结论：后端没有 `_dialogue_*` 说话人归属逻辑（对白只按引号做字数统计），
    归属错来自 LLM 质检/人读，已在回执写进遗留，不在代码里造假修复。"""
    import inspect
    from server.services import gate_service

    src = inspect.getsource(gate_service)
    assert "def _dialogue_" not in src
    assert "speaker" not in src.lower()