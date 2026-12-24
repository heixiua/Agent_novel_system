# -*- coding: utf-8 -*-
"""阶段BC 单测：硬事实卡补 deal/event 口径 + 章纲卡 P2 金额基数/场景重复出入提示。

模块级不 import server.*，只在函数/fixture 内 import（沿用 tests 约定）。
"""
from __future__ import annotations

import json
from pathlib import Path


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def _write_json(p: Path, data: dict) -> None:
    _write(p, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _role_cards(root: Path) -> None:
    _write(
        root / "canon" / "角色.md",
        "# 角色\n\n## 周德海\n\n- 别名：海老板\n- 巷口洗衣店老板，欠贺九万三万八。\n\n"
        "## 麻六\n\n- 别名：麻六\n- 巷口闲汉，替人传话。\n",
    )


def test_bc_parse_amount_and_extract_deal_event(tmp_path: Path):
    from server.services.confirmed_facts_service import (
        build_proposal, parse_amount_token,
    )

    assert parse_amount_token("四十五") == 45.0
    assert parse_amount_token("十五") == 15.0
    assert parse_amount_token("三万八") == 38000.0
    assert parse_amount_token("一百五") == 150.0
    assert parse_amount_token("45块") == 45.0
    assert parse_amount_token("瞎写") is None

    root = tmp_path
    _role_cards(root)
    text = (
        "片区办公室的灯亮着。周德海把烟按灭在桌沿上：“四十五块，成交。”\n\n"
        "麻六搓了搓手，笑着把十五块的消息费接过去：“行，四十五块就四十五，这条消息费我认。”\n\n"
        "周德海把单子折好揣进兜里，转身往外走。\n"
    )
    _write(root / "chapters" / "第04章.md", text)
    prop = build_proposal(root, 4)
    assert prop["ok"] and prop["available"]
    assert "truncated_count" in prop
    keys = [it["key"] for it in prop["items"]]
    assert "deal" in keys
    deal_texts = [it["text"] for it in prop["items"] if it["key"] == "deal"]
    assert any("四十五" in t and "成交" in t for t in deal_texts), deal_texts
    assert any(it["source"].endswith("#deal@成交") for it in prop["items"] if it["key"] == "deal")
    ev_texts = [it["text"] for it in prop["items"] if it["key"] == "event"]
    assert any("已发生场景事件" in t and "周德海" in t and "已离开" in t for t in ev_texts), ev_texts
    assert any(it["source"].endswith("#scene_event") for it in prop["items"] if it["key"] == "event")


def test_bc_chapter1_empty_safe_and_no_baseline(tmp_path: Path):
    from server.services.chapter_card_c3_check import check_card_landing
    from server.services.confirmed_facts_service import build_proposal

    root = tmp_path
    _role_cards(root)
    prop = build_proposal(root, 1)
    # 第1章无正文：不报错、available False（沿用既有空安全）
    assert prop["ok"] and prop["items"] == []

    text = "周德海从片区办公室出来，站在巷口算账：“四十九抽三成，那得十六块八。”"
    issues = check_card_landing(text, {}, None, book_root=root)
    bc = [i for i in issues if i.get("code") in ("deal_base_unregistered", "scene_reentry_ended")]
    assert bc == []
    assert all(i.get("level") == "P2" for i in issues)


def test_bc_deal_base_unregistered_vs_registered(tmp_path: Path):
    from server.services.chapter_card_c3_check import _check_deal_base, _check_scene_reentry

    root = tmp_path
    prev = ["金额交易：四十五元成交（原文「四十五」）；对象：周德海、麻六；事由：消息费"]
    text = "周德海把烟夹在指缝里：“四十九一条，你抽三成。”"
    issues = _check_deal_base(text, prev, {"new_facts": []}, None, root)
    assert len(issues) == 1
    assert issues[0]["code"] == "deal_base_unregistered"
    assert issues[0]["kind"] == "金额基数未登记"
    assert issues[0]["level"] == "P2" and issues[0]["source"] == "chapter_card_c3"
    assert "四十九" in issues[0]["detail"]

    # 登记过（prev_facts 含 45）→ 不再报
    ok_text = "周德海把烟夹在指缝里：“四十五一条，你抽三成。”"
    assert _check_deal_base(ok_text, prev, {"new_facts": []}, None, root) == []

    # 章纲卡显式「新增：…」放行
    assert _check_deal_base(
        text, prev, {"new_facts": ["四十九块一条（来源：卷纲）"]}, None, root,
    ) == []

    # canon/numbers.json 只有裸价目、没有 deal 语境 → 仍报；numbers.json 带成交语境 → 放行
    _write_json(root / "canon" / "numbers.json", {
        "facts": [{"key": "四十九块", "value": "四十九块", "aliases": ["四十九块"]}],
    })
    bare = _check_deal_base(text, prev, {"new_facts": []}, None, root)
    assert len(bare) == 1 and "裸价目" in bare[0]["detail"]
    _write_json(root / "canon" / "numbers.json", {
        "facts": [{"key": "四十九块", "value": "四十九块成交价（消息费）", "aliases": ["四十九块"]}],
    })
    assert _check_deal_base(text, prev, {"new_facts": []}, None, root) == []

    # 场景检查：无 event 基线 → 不报
    assert _check_scene_reentry("周德海从片区办公室出来。", None, root) == []


def test_bc_scene_reentry_vs_new_entry(tmp_path: Path):
    from server.services.chapter_card_c3_check import _check_scene_reentry

    prev = [
        "已发生场景事件：周德海在片区办公室办完并离开（已离开片区办公室；原文：周德海把单子折好揣进兜里，转身往外走）"
    ]
    text = "周德海从片区办公室出来，没回店里，直接抄近道堵在了巷口。"
    issues = _check_scene_reentry(text, prev, tmp_path)
    assert len(issues) == 1
    assert issues[0]["code"] == "scene_reentry_ended"
    assert issues[0]["kind"] == "已结束场景重复出入"
    assert issues[0]["level"] == "P2" and issues[0]["source"] == "chapter_card_c3"

    # 本章有新的进入动作交代 → 不报
    entered = "周德海走进片区办公室，把单子拍在桌上。谈完，周德海从片区办公室出来。"
    assert _check_scene_reentry(entered, prev, tmp_path) == []

    # 回到已结束地点、没有新进入动作 → 报
    back = "天擦黑，周德海回到片区办公室。"
    hit = _check_scene_reentry(back, prev, tmp_path)
    assert len(hit) == 1 and hit[0]["code"] == "scene_reentry_ended"

    # 无关地点 → 不报
    assert _check_scene_reentry("周德海从麻将馆出来。", prev, tmp_path) == []


def test_bc_check_card_landing_end_to_end_and_skip_switch(tmp_path: Path):
    from server.services.chapter_card_c3_check import check_card_landing

    root = tmp_path
    prev = [
        "金额交易：四十五元成交（原文「四十五」）；对象：周德海、麻六；事由：消息费",
        "已发生场景事件：周德海在片区办公室办完并离开（已离开片区办公室；原文：转身往外走）",
    ]
    card_c3 = {
        "beats": [],
        "hook": "",
        "resistance": "",
        "new_facts": [],
    }
    text = (
        "周德海从片区办公室出来，把烟夹在指缝里：“四十九一条，你抽三成。”"
    )
    issues = check_card_landing(text, card_c3, prev, book_root=root)
    codes = [i["code"] for i in issues]
    assert "deal_base_unregistered" in codes
    assert "scene_reentry_ended" in codes
    assert all(i["level"] == "P2" and i["source"] == "chapter_card_c3" for i in issues)

    # skip_new_facts=True 时两类新检查一并跳过
    skipped = check_card_landing(text, card_c3, prev, book_root=root, skip_new_facts=True)
    assert not [i for i in skipped if i.get("code") in ("deal_base_unregistered", "scene_reentry_ended")]