# -*- coding: utf-8 -*-
"""阶段AB 单测：纪年锚抽取 `_extract_anchor_eras` 改「整词黑名单」后不再误杀 2 字虚构年号。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_ab_extract_anchor_eras_keeps_two_char_fictional_eras():
    from server.services.semantic_consistency import _extract_anchor_eras

    # 阶段AA 实测书原句：旧版因 东/升 在单字停用表里被整词否掉
    assert _extract_anchor_eras(
        "| 时间锚 | 书内纪年是东升九年，三月十一日，夜十一点 | 全书起点；此后每章按绝对日期推进，不另起纪年 |"
    ) == {"东升"}
    assert _extract_anchor_eras("| 时间锚 | 书内纪年是宁和十一年九月初九，不写现代纪年 |") == {"宁和"}
    # 常见字组成的虚构年号不再被单字表误杀
    for tok in ("永安", "长乐", "永昌", "大明", "天和", "东升"):
        assert _extract_anchor_eras(f"时间锚：书内纪年{tok}三年") == {tok}
    # 前置虚词/介词粘在年号前：只取紧邻年号的 2 字，不把「在/于」算进来
    assert _extract_anchor_eras("时间锚：在宁和九年三月") == {"宁和"}
    assert _extract_anchor_eras("时间锚：于东升九年三月") == {"东升"}
    assert _extract_anchor_eras("时间锚：书内纪年为永昌十二年") == {"永昌"}


def test_ab_extract_anchor_eras_rejects_common_words_and_real_eras():
    from server.services.semantic_consistency import _extract_anchor_eras

    # 普通时间/年龄/数量词 → 不入锚（整词黑名单）
    common = (
        "书内纪年：今年、明年、去年、当年、次年、成年、少年、中年、老年、童年、幼年、万年、千年、"
        "百年、多年、每年、常年、数年、下年、上年、头年、末年、初年"
    )
    assert _extract_anchor_eras(common) == set()
    # 「N年」前贴着数量/序数/动词短语 → 不入锚
    assert _extract_anchor_eras(
        "背景：第一年 这三年 近十年 数十年 上千年 过了三年 已有五年 大约二十年 上世纪九十年代 好几十年"
    ) == set()
    # 真实年号/公元纪年 → 不入锚（真实历史背景书不猜）
    for line in ("纪年：民国二十三年", "纪年：道光十二年", "时间锚：清宣统三年", "纪年：公元一九九八年", "背景2024年"):
        assert _extract_anchor_eras(line) == set(), line
    # 无线索词的行不抽（原设计保持）
    assert _extract_anchor_eras("宁和十一年九月初九，巳时。") == set()


def test_ab_era_consistency_works_on_dongsheng_book_and_mixed_still_flags(tmp_path):
    from server.services.semantic_consistency import (
        _era_detail, check_era_consistency, era_anchor_eras,
    )

    book = tmp_path / "book_ab"
    canon = book / "canon"
    canon.mkdir(parents=True, exist_ok=True)
    (canon / "口径表.md").write_text(
        "| 类别 | 口径 | 说明 |\n|---|---|---|\n"
        "| 时间锚 | 东升九年，三月十一日，夜十一点 | 全书起点；此后每章按绝对日期推进，不另起纪年 |\n",
        encoding="utf-8",
    )
    assert era_anchor_eras(book) == {"东升"}
    clean = "东升九年三月十一日夜，洗衣店里潮气重。\n\n那口老座钟停在柜台上。"
    d = _era_detail(clean, book)
    assert d["available"] is True and d["anchors"] == ["东升"]
    assert d["fictional_in_text"] == ["东升"] and d["real_in_text"] == []
    assert check_era_consistency(clean, book) == []
    # 正例：同章混入真实纪年词 → 报 1 条 P2
    mixed = "东升九年三月十一日夜。\n\n柜台尽头那口停摆的民国座钟还蒙着薄灰。"
    issues = check_era_consistency(mixed, book)
    assert len(issues) == 1
    assert issues[0]["level"] == "P2" and issues[0]["kind"] == "语义·纪年混用"
    assert "东升" in issues[0]["detail"] and "民国" in issues[0]["detail"]


def test_ab_check_world_era_naming_shares_anchor_and_flags_dongsheng_book():
    from server.services.book_bootstrap_content import check_world_era_naming

    world = {
        "canon_md": "| 时间锚 | 书内纪年是东升九年，三月十一日 | 全书起点 |\n",
        "clock_md": "东升九年，三月十一日，夜十一点。\n",
        "price_md": "# 价目与道具\n| 民国座钟 | 老黄 | 摆钟 | 旧钟一只 |\n",
    }
    issues = check_world_era_naming(world)
    assert len(issues) == 1
    assert issues[0]["level"] == "P2" and issues[0]["kind"] == "语义·设定命名夹带真实纪年"
    assert "东升" in issues[0]["detail"] and "民国" in issues[0]["detail"]
    clean = dict(world)
    clean["price_md"] = clean["price_md"].replace("民国座钟", "旧座钟")
    assert check_world_era_naming(clean) == []