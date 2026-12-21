# -*- coding: utf-8 -*-
"""阶段U：修「第1章设计」——主角做成事 / 给规则不给怪事 / 同场要有活人。

覆盖：
1. 三份 prompt 版本与硬要求落盘（卷纲 v6、章纲卡 v10 / chapter_bootstrap v7；阶段V 起第三节更名「章末钩子」）；
2. check_chapter1_design 三条 P2 机检的正例/负例；
3. 被动句（被……）不得被误判成主动获益。
注意：模块级不 import lib.* / server.*，只在测试函数内 import。
"""
from __future__ import annotations


def _card_md(first_item: str, cast_line: str = "") -> str:
    return (
        "# 章纲卡 · 第01章《试音》\n\n"
        "## 一、本章必发生的 3 件事\n"
        f"1. {first_item}（第1章位表）\n"
        "2. 陈渡撞上门里的人，被支使去跑腿（章位表）\n"
        "3. 押金条被抽走，少三分钟（章位表）\n\n"
        "## 二、必须扣留（信息边界）\n"
        "- 读者必须知道：借用三分钟要留押金条，这是硬规则。\n"
        "- 陈渡还不知道谁在门里。\n\n"
        "## 三、章末钩子\n"
        "他把收据折进兜里，门外那份名单上多了一个名字。\n\n"
        "## 四、视角与 POV 不知道什么\n"
        "- POV：陈渡\n"
        "- POV 本章不知道：1. 门里是谁；2. 楼是什么。\n\n"
        "## 五、给写手的口气与拍感\n"
        "脾气钩子「认账不认怂」：手上数钱，嘴上带刺。" + cast_line + "\n"
    )


def _volume(ch1_event: str, ch2_event: str = "陈渡识破对方口音，拿回押金条。",
            ch1_node: str = "主线/01（大兑现）") -> str:
    return (
        "# 第 1 卷卷纲\n\n"
        "## 二、卷内章位表（逐章一行）\n"
        "这张表是落章顺序，不是章纲。\n\n"
        "| 章 | 必须完成的事 | 线/节点 |\n"
        "|---|---|---|\n"
        f"| 1 | {ch1_event} | {ch1_node} |\n"
        f"| 2 | {ch2_event} | 支线/01 |\n"
    )


# ---------------------------------------------------------------- 1) prompt 落盘

def test_u1_volume_outline_prompt_chapter1_design_rules():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    vo = get_prompt("book_volume_outline")
    assert vo.version == "6"
    body = vo.body
    assert "主角主动做成的一件事" in body
    assert "主角主动获益" in body and "大兑现" in body
    assert "规则本身不扣" in body or "必须放行规则" in body
    assert "第 1 章至少写明 1 条硬规则" in body or "第 1 章至少写明 1 条硬规则给读者" in body
    assert "同场至少 2 个具名角色" in body
    assert "有来有回" in body
    # 既有八段标题不动
    for h in ("## 〇、卷契约与对标回看", "## 一、卷级核心问题（八项）",
              "## 二、卷内章位表（逐章一行）", "## 三、阶段设计（四阶段）",
              "## 四、卷纲→章纲接口（四块×九项）", "## 五、群像背景声音",
              "## 六、本卷严禁提前释放的底牌", "## 七、写手硬口径"):
        assert h in body


def test_u2_card_prompts_first_deed_rule_and_motif_line():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    five = (
        "## 一、本章必发生的 3 件事",
        "## 二、必须扣留（信息边界）",
        "## 三、章末钩子",
        "## 四、视角与 POV 不知道什么",
        "## 五、给写手的口气与拍感",
    )
    next_card = get_prompt("chapter_card_next")
    boot_card = get_prompt("chapter_bootstrap")
    assert next_card.version == "11"
    assert boot_card.version == "8"
    for p in (next_card, boot_card):
        for h in five:
            assert h in p.body, (p.id, h)
        assert "主角主动做成的动作 + 结果" in p.body
        assert "不是遭遇，不是被动挨打" in p.body
        assert "只扣答案与真相" in p.body and "不扣规则" in p.body
        assert "至少" in p.body and "条硬规则" in p.body
        assert "母题句" in p.body
        assert "同场至少 2 个具名角色" in p.body
        # 既有硬约束没有被冲掉
        assert "≤ 900 汉字" in p.body and "必须扣留" in p.body and "数字配额" in p.body


# ---------------------------------------------------------------- 2) 主动动词识别

def test_u3_active_deed_not_fooled_by_passive_sentences():
    from server.services.book_consistency import _has_active_deed

    # 负例：阶段R 式纯被动挨打
    assert _has_active_deed("陈渡被隔门支使去送面，押金条被抽走，还少了三分钟") is False
    assert _has_active_deed("陈渡被人拦住，押金条被抽走") is False
    assert _has_active_deed("他被房东堵在门口，押金条被收走") is False
    assert _has_active_deed("陈渡遭人逼问，只能退两步") is False
    assert _has_active_deed("") is False

    # 正例：主角主动做成
    assert _has_active_deed("陈渡试出对方的发音破绽，当场拿到押金条") is True
    assert _has_active_deed("陈渡反问一句，把老周问得哑口，押金条要了回来") is True
    assert _has_active_deed("陈渡识破送面人的假口音，逼住他当场对质") is True

    # 2026-12-20 实测补词：阶段U 样张第10/15/30章（到手/抄下/撕下收进）曾被误报，
    # 词表补齐「获益/取得」类动词后不再误报
    assert _has_active_deed("周为民拍出十块调班费，三轮车钥匙到手；趁夜把门牌重新描一遍") is True
    assert _has_active_deed("周为民趁空档把门牌底子对完，当场抄下两个对齐的名字") is True
    assert _has_active_deed("周为民当场把漏名那一页撕下来收进兜里") is True
    # 仍然不能把纯被夺句放进来
    assert _has_active_deed("周为民被米雪娥当骗子撵下楼，门牌底子被收走") is False


# ---------------------------------------------------------------- 3) 三条 P2 机检

def test_u3_passive_payoff_chapter_and_passive_ch1_flagged():
    from server.services.book_consistency import check_chapter1_design

    vol = _volume("陈渡被隔门支使跑腿，押金条被抽走，少了三分钟",
                  ch2_event="陈渡识破对方口音，拿回押金条。")
    card = _card_md("陈渡被门里的人支使去送面，押金条被抽走。")
    issues = check_chapter1_design(volume_md=vol, chapter_card_md=card,
                                   chapter1_cast=["陈渡"])
    codes = [i["code"] for i in issues]
    assert "payoff_no_protagonist_gain" in codes, issues
    assert "chapter1_no_active_deed" in codes, issues
    assert "chapter1_cast_too_few" in codes, issues
    for i in issues:
        assert i["level"] == "P2", i
    gain = next(i for i in issues if i["code"] == "payoff_no_protagonist_gain")
    assert gain["detail"]["chapters"] == [1]


def test_u3_payoff_chapter_in_middle_passive_flagged():
    from server.services.book_consistency import check_chapter1_design

    vol = _volume("陈渡试出对方口音，当场拿到押金条。",
                  ch2_event="陈渡被房东堵在楼道，工钱被扣光。",
                  ch1_node="主线/01")
    vol = vol.replace("| 2 | 陈渡被房东堵在楼道，工钱被扣光。 | 支线/01 |",
                      "| 2 | 陈渡被房东堵在楼道，工钱被扣光。 | 主线/02（大兑现） |")
    issues = check_chapter1_design(volume_md=vol)
    codes = [i["code"] for i in issues]
    assert codes == ["payoff_no_protagonist_gain"], issues
    assert issues[0]["detail"]["chapters"] == [2]


def test_u3_positive_design_no_issue_and_cast_md_text():
    from server.services.book_consistency import check_chapter1_design

    vol = _volume("陈渡试出送面人的口音破绽，当场拿回押金条。",
                  ch2_event="陈渡反问一句，套出对方来路。")
    card = _card_md("陈渡试出送面人的口音破绽，当场拿回押金条。")
    assert check_chapter1_design(volume_md=vol, chapter_card_md=card,
                                 chapter1_cast=["陈渡", "老周"]) == []
    # 出场表 md 文本也认
    cast_md = "| 角色 | 等级 | 作用 |\n|---|---|---|\n| 陈渡 | A | POV |\n| 老周 | B | 递线索 |\n"
    assert check_chapter1_design(volume_md=vol, chapter_card_md=card,
                                 chapter1_cast=cast_md) == []
    # 没给 cast 时不误报「同行角色不足」
    assert check_chapter1_design(volume_md=vol, chapter_card_md=card) == []

    # 卷纲行主动、章纲卡第 1 条被动 → 只要有一处写出做成就不报（或关系）
    card_passive = _card_md("陈渡被隔门支使去送面。")
    assert check_chapter1_design(volume_md=vol, chapter_card_md=card_passive,
                                 chapter1_cast=["陈渡", "老周"]) == []


def test_u3_r_like_unnamed_labels_not_counted_as_named_cast():
    """阶段R 式出场表：陈渡 + 「302顾客」+「四层门前的人」→ 角色表内具名只有 1 人，必须报。"""
    from server.services.book_consistency import check_chapter1_design

    vol = _volume("陈渡试出对方口音，当场拿回押金条。", ch2_event="陈渡反问一句，套出对方来路。")
    card = _card_md("陈渡试出对方口音，当场拿回押金条。")
    r_like = ["陈渡", "302顾客", "四层门前的人"]
    known = ["陈渡", "何九", "苏晚", "柳七娘", "钱万金", "赵德胜", "许小满"]
    # 不给角色表：按字面 3 个名字，不报（旧口径）
    assert check_chapter1_design(volume_md=vol, chapter_card_md=card, chapter1_cast=r_like) == []
    # 给角色表：只数角色表内人名 → 1 个 → 报 P2
    issues = check_chapter1_design(volume_md=vol, chapter_card_md=card,
                                   chapter1_cast=r_like, known_names=known)
    codes = [i["code"] for i in issues]
    assert codes == ["chapter1_cast_too_few"], issues
    assert issues[0]["detail"]["names"] == ["陈渡"]
    assert issues[0]["detail"]["filtered_by_known_names"] is True
    # 阶段U 样张的三人都在角色表内 → 不报
    u_cast = ["周为民", "米雪娥", "陈小满"]
    u_known = ["周为民", "陈小满", "陆承印", "赵长根", "周小莲", "米雪娥", "刘小琴"]
    assert check_chapter1_design(volume_md=vol, chapter_card_md=card,
                                 chapter1_cast=u_cast, known_names=u_known) == []


def test_u3_validate_book_consistency_includes_chapter1_design_p2():
    from server.services.book_consistency import validate_book_consistency

    core = {
        "protagonist": {"name": "陈渡"},
        "characters": [{"name": "陈渡"}, {"name": "老周"}, {"name": "许编"}],
    }
    vol = _volume("陈渡被隔门支使跑腿，押金条被抽走，少了三分钟。",
                  ch2_event="陈渡识破对方口音，拿回押金条。")
    report = validate_book_consistency(
        core=core, arc_md="", outline_md="", volume_md=vol, chapter_count=2,
        chapter_card_md=_card_md("陈渡被门里的人支使去送面。"),
        chapter1_cast=["陈渡"], check_arc=False,
    )
    assert report["ok"] is True, "三条都是 P2，不阻断"
    codes = {i["code"] for i in report["p2"]}
    assert {"payoff_no_protagonist_gain", "chapter1_no_active_deed",
            "chapter1_cast_too_few"} <= codes, report["p2"]
    assert report["stats"]["chapter1_design"] == [
        "payoff_no_protagonist_gain", "chapter1_no_active_deed", "chapter1_cast_too_few",
    ]

    good = validate_book_consistency(
        core=core, arc_md="", outline_md="",
        volume_md=_volume("陈渡试出送面人口音，当场拿回押金条。"),
        chapter_count=2,
        chapter_card_md=_card_md("陈渡试出送面人口音，当场拿回押金条。"),
        chapter1_cast=["陈渡", "老周"], check_arc=False,
    )
    assert good["p2"] == [] and good["stats"]["chapter1_design"] == []