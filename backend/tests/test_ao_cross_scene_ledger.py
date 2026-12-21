# -*- coding: utf-8 -*-
"""阶段AO：跨场状态账本四类（时间环境/角色状态/身份标签/招牌动作）各 2 例（触发/不触发）
+ 两条假 C 真工程（规则无代价 / 结尾套话）各 2 例 + prompt 硬约束落盘。
"""
from __future__ import annotations


def _codes(issues):
    return [i["code"] for i in issues]


def test_ao_time_light_conflict_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    bad = (
        "太清元年冬，巳时三刻。\n\n"
        "建康县衙大堂里的天光是从西边高窗斜劈下来的，落在地上像一柄冷刀。\n"
    )
    got = check_cross_scene_ledger(bad, characters=["沈砚"])
    assert "time_light_conflict" in _codes(got), got
    assert any(i["kind"] == "时间与环境" and "西边高窗" in i["detail"] for i in got)

    good = (
        "太清元年冬，未时三刻。\n\n"
        "书铺里的天光从西边高窗斜照进来，落在案上那本旧账上。\n"
    )
    assert "time_light_conflict" not in _codes(check_cross_scene_ledger(good, characters=["沈砚"]))


def test_ao_time_jump_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    bad = (
        "巳时三刻，大堂上问完话，沈砚被带到廊下候签。\n\n"
        "在廊下候签候了小半个时辰，签才下来。\n\n"
        "未时过后，天色发白，沈砚回到城南书铺。\n"
    )
    got = check_cross_scene_ledger(bad, characters=["沈砚"])
    codes = _codes(got)
    assert "time_jump" in codes, got
    j = [i for i in got if i["code"] == "time_jump"][0]
    assert "巳时三刻" in j["detail"] and "未时过后" in j["detail"] and "小半个时辰" in j["detail"]

    good = (
        "巳时三刻，大堂上问完话，沈砚被带到廊下候签。\n\n"
        "在廊下候签候了小半个时辰。\n\n"
        "午时，饭送来了，签还没下来。\n"
    )
    assert "time_jump" not in _codes(check_cross_scene_ledger(good, characters=["沈砚"]))


def test_ao_weather_conflict_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    bad = "清早下着细雨，他撑伞出门。\n\n到了午后，天上落起大雪，檐下积了薄薄一层。\n"
    assert "weather_conflict" in _codes(check_cross_scene_ledger(bad, characters=["沈砚"]))

    good = "清早下着细雨，他撑伞出门。\n\n到了午后，雨还没停，檐水滴在石阶上。\n"
    assert "weather_conflict" not in _codes(check_cross_scene_ledger(good, characters=["沈砚"]))


def test_ao_custody_state_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    bad = (
        "徐昭说：“暂封卷，人犯暂押，择日再审。”\n\n"
        "未时过后，沈砚回到城南书铺，桌上的砚台还留着今早研的墨。\n"
    )
    got = check_cross_scene_ledger(bad, characters=["沈砚", "徐昭"])
    assert "custody_missing_release" in _codes(got), got
    assert any("暂押" in i["detail"] and "书铺" in i["detail"] for i in got)

    good = (
        "徐昭说：“暂封卷，人犯暂押，择日再审。”\n\n"
        "当堂具保之后，沈砚回到城南书铺，桌上的砚台还留着今早研的墨。\n"
    )
    assert "custody_missing_release" not in _codes(check_cross_scene_ledger(good, characters=["沈砚", "徐昭"]))


def test_ao_location_teleport_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    bad = (
        "沈砚在县衙大堂里跪下，膝盖硌在青砖上。\n\n"
        "过了一会，沈砚在书铺里坐下，案上摊着旧账。\n"
    )
    got = check_cross_scene_ledger(bad, characters=["沈砚"])
    assert "location_teleport" in _codes(got), got

    good = (
        "沈砚在县衙大堂里跪下，膝盖硌在青砖上。\n\n"
        "随后他被衙役带回城南书铺，案上摊着旧账。\n"
    )
    assert "location_teleport" not in _codes(check_cross_scene_ledger(good, characters=["沈砚"]))


def test_ao_identity_label_late_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    filler = "沈砚低头抄写户籍，一页一页描过去，手边的墨锭磨得发亮。\n\n" * 30
    bad = filler + "到了午后，他才想起原身这具皮囊里还藏着另一段记忆。\n"
    got = check_cross_scene_ledger(bad, characters=["沈砚"])
    assert "identity_label_late" in _codes(got), got
    assert any("原身" in i["detail"] and "硬贴" in i["detail"] for i in got)

    good = "他穿来半年，早已习惯脑子里那部书。\n\n" + filler
    assert "identity_label_late" not in _codes(check_cross_scene_ledger(good, characters=["沈砚"]))


def test_ao_signature_action_repeat_positive_and_negative():
    from server.services.cross_scene_ledger import check_cross_scene_ledger

    bad = (
        "徐昭的手指压在卷面上，指节发白。\n\n"
        "徐昭抬手，又压住卷边，像怕它被风吹走。\n\n"
        "徐昭垂眼，压册不语，只把茶盏往旁边推了推。\n"
    )
    got = check_cross_scene_ledger(bad)  # 不传 characters：自动抽高频人名 徐昭
    hits = [i for i in got if i["code"] == "signature_action_repeat"]
    assert hits, got
    assert "徐昭" in hits[0]["detail"] and "压卷册" in hits[0]["detail"] and "3 次" in hits[0]["detail"]

    good = "徐昭的手指压在卷面上。\n\n徐昭抬手，又压册不语。\n"
    assert "signature_action_repeat" not in _codes(check_cross_scene_ledger(good))


def test_ao_card_rule_cost_positive_and_negative():
    from server.services.cross_scene_ledger import check_card_rule_cost

    good = (
        "## 一、本章必发生的 3 件事\n"
        "1. 沈砚试出书页能看见死期，但每翻一页要耗一枚墨钱，查错还会招来反噬。（第1章位表）\n"
        "## 二、必须扣留（信息边界）\n"
        "- 规则必须放行：翻页耗墨钱。\n"
        "- 孙茂还不知道沈砚有这本书。\n"
    )
    assert check_card_rule_cost(good, chapter_number=1) == []

    bad = (
        "# 章纲卡 · 第01章《生死簿》\n"
        "## 一、本章必发生的 3 件事\n"
        "1. 沈砚在堂上发现书页会翻，能看到县官的死期。（第1章位表）\n"
        "## 二、必须扣留（信息边界）\n"
        "- 规则必须放行：书页会翻页，能看到死期。\n"
        "- 孙茂还不知道沈砚有这本书。\n"
    )
    got = check_card_rule_cost(bad, chapter_number=1)
    assert len(got) == 1 and got[0]["code"] == "card_rule_no_cost"
    assert got[0]["kind"] == "规则无代价" and "触发条件" in got[0]["detail"]
    # 第 2 章不套第 1 章金手指代价约束
    assert check_card_rule_cost(bad, chapter_number=2) == []


def test_ao_ending_cliche_positive_and_negative():
    from server.services.cross_scene_ledger import check_ending_cliche

    bad_aph = "他把纸折起来烧成灰，自语了一句：\n\n“一笔墨钱，换来一页户籍。值不值，明天才知道。”\n"
    got = check_ending_cliche(bad_aph)
    assert got and any("对仗金句" in i["detail"] for i in got)

    bad_power = "他搁下笔。明天去籍库，是明棋。卷宗、户籍页、甲字第三帙，都是暗棋。谁在背后递刀？\n"
    got2 = check_ending_cliche(bad_power)
    details = " ".join(i["detail"] for i in got2)
    assert "权谋套话" in details and "摘要式清单" in details, got2

    good = "他把纸凑到灯上烧了，吹了吹指尖的灰，把砚台推回原位。\n"
    assert check_ending_cliche(good) == []

    # 套话在结尾 200 字之外（后面还有具体动作）→ 不报
    tail = "他把纸折好塞进袖里，又伸手把砚台推到桌角，低头吹了吹指尖沾着的墨灰，起身把门闩插上。" * 5
    assert check_ending_cliche("值不值，明天才知道。\n\n" + tail) == []


def test_ao_run_cross_scene_ledger_structure_and_p2_only():
    from server.services.cross_scene_ledger import run_cross_scene_ledger

    text = "巳时三刻，沈砚在县衙大堂里跪下。\n\n过了一会，沈砚在书铺里坐下。\n"
    card = "## 二、必须扣留\n- 规则必须放行：书页能翻，看得到死期。\n"
    r = run_cross_scene_ledger(text, card_text=card, characters=["沈砚"])
    assert r["p0"] == 0 and r["p1"] == 0 and r["p2"] == len(r["issues"])
    assert all(i["level"] == "P2" and i["source"] == "cross_scene_ledger" for i in r["issues"])
    for k in ("time_environment", "character_state", "identity_tags", "signature_actions",
              "ending_cliche", "card_rule_cost"):
        assert k in r["counts"] and k in r["checks"]
    assert r["ledger"]["scenes"], r["ledger"]
    assert r["counts"]["card_rule_cost"] == 1 and r["counts"]["character_state"] >= 1
    # 不给 card_text 时规则代价标 unknown，不硬报
    r2 = run_cross_scene_ledger(text, characters=["沈砚"])
    assert r2["checks"]["card_rule_cost"] == "unknown" and r2["counts"]["card_rule_cost"] == 0


def test_ao3_prompts_rule_cost_and_ending_forbidden_landed():
    from server.prompting.registry import get_prompt, reload_prompts
    from server.services.am_service import AM_PROMPT_VERSION

    reload_prompts()
    nxt = get_prompt("chapter_card_next")
    boot = get_prompt("chapter_bootstrap")
    comp = get_prompt("scene_composer")
    beats = get_prompt("chapter_beats_out")
    fromb = get_prompt("chapter_from_beats")
    review = get_prompt("chapter_targeted_review")

    assert nxt.version == "11" and boot.version == "8" and comp.version == "16"
    assert beats.version == "2" and fromb.version == "2" and review.version == "2"
    assert AM_PROMPT_VERSION == "2"

    for p in (nxt, boot):
        assert "必须同时写清至少一个触发条件或代价/边界" in p.body
        assert "只写「会翻页能看到死期」不算立住规则" in p.body
    assert "触发条件或代价/边界" in beats.body and "只写“会翻页能看到死期”不算立住规则" in beats.body
    for p in (comp, fromb, review):
        assert "明棋/暗棋/递刀/谁在背后" in p.body
        assert "尾" in p.body and ("具体动作或具体物象" in p.body)
    assert "结尾风格禁区（硬规则）" in comp.body and "结尾段落禁止" in fromb.body
    assert "结尾段落（最后一段）只许停在具体动作或具体物象上" in review.body
    assert "第 1 章金手指/核心规则首次亮相必须带出触发条件或代价/边界" in fromb.body