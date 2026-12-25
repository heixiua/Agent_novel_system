# -*- coding: utf-8 -*-
"""阶段BE 单测：deal 动词扩展 + confirmed_facts 累积继承 + 手机不误报 + 第1章空安全/不阻断。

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
        "# 角色\n\n## 周德海\n\n- 别名：海老板\n- 巷口洗衣店老板。\n\n"
        "## 麻六\n\n- 别名：六哥\n- 巷口麻将馆老板。\n\n"
        "## 贺九万\n\n- 别名：贺老板\n- 片区加盟商。\n",
    )


def test_be_extract_deal_action_verbs(tmp_path: Path):
    from server.services.confirmed_facts_service import build_proposal

    root = tmp_path
    _role_cards(root)
    text = (
        "周德海把烟按在桌沿上：“四十九抽三成，那是十四块七。你吐一半抽成出来，七块三毛五。”\n\n"
        "麻六把一张五块推过去：“抹六块，算你一百五。两箱货的账，一百五十六块，我给你抹个零头，算你一百五。”\n\n"
        "旁边有人嘀咕：“两分钟的路，你抽三成？”\n"
    )
    _write(root / "chapters" / "第05章.md", text)
    prop = build_proposal(root, 5)
    assert prop["ok"] and prop["available"]
    deals = [it for it in prop["items"] if it["key"] == "deal"]
    assert len(deals) >= 1
    joined = "\n".join(it["text"] for it in deals)
    assert "七块三毛五" in joined or "十四块七" in joined
    assert "三成" in joined
    assert all(it["source"].startswith("chapters/第05章.md#deal@") for it in deals)
    # 「两分钟的路，你抽三成？」不是带金额的交易，不能抽成「两分」
    assert not any("两分钟" in it["text"] or "两分" in it["text"] for it in deals), deals


def test_be_load_cumulative_facts_inherit_dedupe_and_truncate(tmp_path: Path):
    from server.services.confirmed_facts_service import (
        load_cumulative_facts, load_cumulative_facts_meta, save_confirmed_facts,
    )

    root = tmp_path
    save_confirmed_facts(root, 2, [
        {"key": "cast", "text": "周德海：旧简介", "source": "canon/角色.md#周德海"},
        {"key": "prop", "text": "手机在周德海围裙兜里", "source": "chapters/第02章.md#prop"},
        {"key": "hook", "text": "章末停点：旧停点", "source": "chapters/第02章.md#ending"},
    ])
    save_confirmed_facts(root, 3, [
        {"key": "cast", "text": "周德海：新简介（别称：海老板）", "source": "canon/角色.md#周德海"},
        {"key": "hook", "text": "章末停点：新停点", "source": "chapters/第03章.md#ending"},
        {"key": "deal", "text": "金额交易：四十五元成交（原文「四十五」）；对象：周德海、麻六", "source": "chapters/第03章.md#deal@成交"},
    ])
    save_confirmed_facts(root, 4, [
        {"key": "event", "text": "已发生场景事件：周德海在片区办公室办完并离开（已离开片区办公室）", "source": "chapters/第04章.md#scene_event"},
    ])
    # 第1章空安全；只给到第2章时只含第2章
    assert load_cumulative_facts(root, 1) == []
    only2 = load_cumulative_facts(root, 2)
    assert {it["confirmed_chapter"] for it in only2} == {2}
    assert "手机在周德海围裙兜里" in [it["text"] for it in only2]

    cum = load_cumulative_facts(root, 4)
    assert all("confirmed_chapter" in it and it["source"] for it in cum)
    assert [it["confirmed_chapter"] for it in cum] == sorted(it["confirmed_chapter"] for it in cum)
    texts = [it["text"] for it in cum]
    assert "手机在周德海围裙兜里" in texts
    assert "金额交易：四十五元成交（原文「四十五」）；对象：周德海、麻六" in texts
    assert "已发生场景事件：周德海在片区办公室办完并离开（已离开片区办公室）" in texts
    # 总量未超上限时只做 key+text 去重，保留原始条目；cast 折叠发生在超限截断分支（见下方 many）
    cast_texts = [it["text"] for it in cum if it["key"] == "cast"]
    assert "周德海：新简介（别称：海老板）" in cast_texts
    assert "章末停点：新停点" in texts

    # 超过 10 条：截断到 10 并记录 truncated_count；旧结构仅 chapters 键兼容
    many = {
        "chapters": {
            "2": {"items": [
                {"key": "prop", "text": f"旧道具{i}", "source": f"chapters/第02章.md#p{i}"}
                for i in range(8)
            ]},
            "3": {"items": [
                {"key": "deal", "text": f"金额交易：成交{i}", "source": f"chapters/第03章.md#d{i}"}
                for i in range(8)
            ]},
        }
    }
    root2 = tmp_path / "many"
    _write_json(root2 / "canon" / "confirmed_facts.json", many)
    meta = load_cumulative_facts_meta(root2, 3)
    assert meta["total"] > 10 and meta["count"] == 10 and meta["truncated_count"] == meta["total"] - 10
    assert len(load_cumulative_facts(root2, 3)) == 10
    # 旧结构文件只有 chapters 键也能读，缺章号为 0 或空文件返回空
    assert load_cumulative_facts(root2, 1) == []
    assert load_cumulative_facts(tmp_path / "empty", 3) == []


def test_be_phone_not_false_positive(tmp_path: Path):
    from server.services.chapter_card_c3_check import check_card_landing

    card = {"beats": [], "hook": "", "resistance": "", "new_facts": []}

    # 情况A：前章正文已出现手机（但 confirmed_facts 未登记）→ 传入 chapter 后不再误报；
    # 不传 chapter（无前章正文口径）时仍会报，证明修复来自前章正文基线。
    root = tmp_path / "prior_text"
    _write(root / "chapters" / "第04章.md", "周德海掏出手机看了看时间，又拨通麻六的号码。")
    text = "周德海掏出手机翻到麻六的号码。柜台上还摆着一台打印机。"
    with_ch = check_card_landing(text, card, None, book_root=root, chapter=6)
    new_facts_with = [i for i in with_ch if i.get("code") == "card_new_fact"]
    assert all("新工具「手机」" not in i["detail"] for i in new_facts_with), new_facts_with
    assert any("新工具「打印机」" in i["detail"] for i in new_facts_with), new_facts_with
    without_ch = check_card_landing(text, card, None, book_root=root)
    assert any("新工具「手机」" in i["detail"] for i in without_ch if i.get("code") == "card_new_fact")

    # 情况B：confirmed_facts 累积集里已含手机 → 即使不传 chapter 也不报
    prev = ["手机在周德海围裙兜里"]
    cum_issues = check_card_landing("周德海掏出手机。", card, prev, book_root=root)
    assert not any(i.get("code") == "card_new_fact" for i in cum_issues)


def test_be_chapter1_empty_safe_and_nonblocking(tmp_path: Path):
    from server.services.chapter_card_c3_check import check_card_landing
    from server.services.confirmed_facts_service import build_proposal, load_cumulative_facts

    root = tmp_path
    _role_cards(root)
    prop = build_proposal(root, 1)
    assert prop["ok"] and prop["items"] == []
    assert load_cumulative_facts(root, 1) == []
    card = {"beats": [], "hook": "", "resistance": "", "new_facts": []}
    issues = check_card_landing("周德海掏出手机站在巷口。", card, None, book_root=root, chapter=1)
    assert all(i.get("level") == "P2" for i in issues)
    # 纯提示，skip_new_facts=True 时全部跳过，不做阻断
    assert check_card_landing("周德海掏出手机站在巷口。", card, None, book_root=root, chapter=1, skip_new_facts=True) == []
    assert not any(i.get("blocking") is True or i.get("block") is True for i in issues)


def test_be_onebrain_inputs_use_cumulative_facts(tmp_path: Path):
    from server.services.confirmed_facts_service import save_confirmed_facts
    from server.services.onebrain_service import inputs_from_context

    root = tmp_path
    (root / "chapters").mkdir()
    _write(root / "chapters" / "第02章.md", "第二章正文。")
    _write(root / "chapters" / "第03章.md", "第三章正文。")
    save_confirmed_facts(root, 2, [
        {"key": "prop", "text": "手机在周德海围裙兜里", "source": "chapters/第02章.md#prop"},
    ])
    save_confirmed_facts(root, 3, [
        {"key": "deal", "text": "金额交易：四十五元成交（原文「四十五」）；对象：周德海、麻六", "source": "chapters/第03章.md#deal@成交"},
    ])
    card = (
        "# 章纲卡 · 第04章《试》\n\n"
        "## 一、本章必发生的 3 件事\n1. 周德海守住门牌价。\n\n"
        "## 三、章末钩子\n麻六在门口喊有人出六十。\n"
    )
    ctx = {"parts": [
        {"label": "章纲卡（写手指令）", "text": card},
        {"label": "总纲（书级卖点/冲突引擎/主角弧）", "text": "总纲内容" * 50},
        {"label": "上一章状态（衔接）", "text": "章末：周德海按下了开关。"},
    ]}
    inp = inputs_from_context(book_name="书", chapter=4, ctx=ctx, card_text=card, book_root=root)
    assert "手机在周德海围裙兜里" in inp["prev_facts"]
    assert "金额交易：四十五元成交" in inp["prev_facts"]
    assert inp["prev_facts"].startswith("1. ")

    first = inputs_from_context(book_name="书", chapter=1, ctx=ctx, card_text=card, book_root=root)
    assert first["prev_facts"] == ""