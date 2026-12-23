# -*- coding: utf-8 -*-
"""阶段BA：章纲卡 C3 约束（sidecar 抽取 + 正文落地 P2 提示 + 不阻断接线）。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

CARD = """# 章纲卡 · 第4章《欠款可展期》

## 一、本章必发生的 3 件事
1. 周德海当着仇弟把兑店契摊在台面上，一条条问住「欠款可展期」那句，逼仇弟把空白交接单折回去。（来源：桥接拍 B4-2）
2. 仇弟先骑电瓶车堵洗衣店门，递烟后甩出清店通知，念到「三日搬空」，周德海没接那支烟，把通知纸按在台面上问落款和签收。（来源：桥接拍 B4-1）
3. 仇弟回片区办公室被贺九万一句一顿地骂，签的人担责，仇弟当场被压住不许再抖钥匙。（来源：桥接拍 B4-3；新增：空白展期单一张，来源：前文）

## 二、必须扣留（信息边界）
- 贺九万还不知道旧账露过一角。

## 三、章末钩子
贺九万把清店通知翻过来，在背面签了「欠款可展期」四个字，签的是他自己的名。

## 四、视角与 POV 不知道什么
- POV：周德海

## 五、给写手的口气与拍感
仇弟先递烟后递单；周德海问契时一句一顿；贺九万讲规矩极慢。
"""


def test_ba_prompt_v12_has_c3_constraints():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    p = get_prompt("chapter_card_next")
    assert p.version == "12"
    body = p.body
    assert "真实阻力" in body and "判断失灵" in body and "代价兑现" in body
    assert "配角主动让步" in body and "机器/道具凭空解围" in body and "主角一路算赢" in body
    assert "不得凭空新增期限、道具、工具、机构能力或设定" in body
    assert "新增：" in body and "（卷纲/前文/合理推演）" in body
    assert "不得改写成另一件事" in body
    assert "## 三、章末钩子" in body
    assert "卡内 3 件事都必须写成正文会实际演到的拍" in body
    # 原有五节结构未被改动
    for h in (
        "## 一、本章必发生的 3 件事", "## 二、必须扣留（信息边界）",
        "## 三、章末钩子", "## 四、视角与 POV 不知道什么", "## 五、给写手的口气与拍感",
    ):
        assert h in body


def test_ba_extract_card_c3_and_sidecar_roundtrip(tmp_path: Path):
    from server.services.chapter_card_c3_check import (
        card_c3_rel, extract_card_c3, write_card_c3,
    )

    data = extract_card_c3(CARD)
    assert len(data["beats"]) == 3
    assert "周德海当着仇弟" in data["beats"][0]
    assert "欠款可展期" in data["hook"] and "清店通知" in data["hook"]
    assert "骂" in data["resistance"] and "担责" in data["resistance"]
    assert any("空白展期单" in x for x in data["new_facts"])

    out = write_card_c3(tmp_path, 4, CARD)
    rel = card_c3_rel(4)
    assert out["ok"] and out["path"] == rel == "outlines/02_章纲卡/第04章.c3.json"
    p = tmp_path / rel
    assert p.is_file()
    loaded = json.loads(p.read_text(encoding="utf-8"))
    assert loaded["chapter"] == 4 and loaded["version"] == 1
    assert loaded["beats"] == data["beats"] and loaded["hook"] == data["hook"]
    # 读回一致
    assert loaded == out["data"]


def test_ba_existing_card_gets_sidecar_without_overwrite(tmp_path: Path):
    from server.services.chapter_card_service import ensure_chapter_card
    from server.services.chapter_card_c3_check import ensure_card_c3_sidecar

    card_dir = tmp_path / "outlines" / "02_章纲卡"
    card_dir.mkdir(parents=True, exist_ok=True)
    (card_dir / "第04章.md").write_text(CARD, encoding="utf-8")

    booked = SimpleNamespace(content_root=str(tmp_path), owner_id="u1", name="书", genre="", style="")
    out = asyncio.run(ensure_chapter_card(booked, 4))
    assert out["ok"] and out["generated"] is False
    side = card_dir / "第04章.c3.json"
    assert side.is_file()

    # 已有 sidecar 不覆盖
    marker = json.loads(side.read_text(encoding="utf-8"))
    marker["hook"] = "人工改过的 sidecar"
    side.write_text(json.dumps(marker, ensure_ascii=False), encoding="utf-8")
    again = ensure_card_c3_sidecar(tmp_path, 4)
    assert again["created"] is False
    assert json.loads(side.read_text(encoding="utf-8"))["hook"] == "人工改过的 sidecar"
    assert (card_dir / "第04章.md").read_text(encoding="utf-8") == CARD


def test_ba_beat_landing_hit_and_miss():
    from server.services.chapter_card_c3_check import check_card_landing, extract_card_c3

    card = """## 一、本章必发生的 3 件事
1. 周德海把兑店契摊在桌面上，问住「欠款可展期」。
2. 仇弟递出清店通知，念到「三日搬空」。
3. 仇弟回办公室被贺九万一句一顿地骂，签的人担责。

## 三、章末钩子
贺九万在清店通知背面签了「欠款可展期」。
"""
    c3 = extract_card_c3(card)
    hit_text = (
        "周德海把兑店契摊在桌面上，问住欠款可展期那句。仇弟递出清店通知，念到三日搬空。"
        "回到办公室，贺九万没有发火，只让仇弟先回去。\n\n贺九万在清店通知背面签了欠款可展期。"
    )
    issues = check_card_landing(hit_text, c3, [])
    assert any(i["kind"] == "卡内第 3 件事未落地" and "骂" in i["detail"] for i in issues)
    assert not any(i["kind"].startswith("卡内第 1 件事") for i in issues)
    assert not any(i["kind"] == "章末钩子被改写" for i in issues)

    miss_text = "周德海在店里擦桌子，天色渐暗，卷帘门拉下一半。\n\n他关门回家。"
    issues2 = check_card_landing(miss_text, c3, [])
    kinds = [i["kind"] for i in issues2]
    assert "卡内第 1 件事未落地" in kinds and "卡内第 2 件事未落地" in kinds
    assert "卡内第 3 件事未落地" in kinds
    assert "章末钩子被改写" in kinds
    assert all(i["level"] == "P2" and i["source"] == "chapter_card_c3" for i in issues2)


def test_ba_hook_rewrite_detected_and_exact_hook_passes():
    from server.services.chapter_card_c3_check import check_card_landing

    c3 = {
        "beats": [],
        "hook": "贺九万把清店通知翻过来，在背面签了「欠款可展期」四个字。",
        "resistance": "",
        "new_facts": [],
    }
    rewritten = "当天下午，周德海把空白展期单递过去。贺九万在担保人栏签了四个字：欠款可展期。签的是他自己的名。"
    issues = check_card_landing(rewritten, c3, [])
    assert [i["kind"] for i in issues] == ["章末钩子被改写"]
    assert "清店通知" in issues[0]["detail"] and "背面" in issues[0]["detail"]

    exact = "当天下午，周德海把空白展期单递过去。贺九万把清店通知翻过来，在背面签了「欠款可展期」四个字。"
    assert check_card_landing(exact, c3, []) == []


def test_ba_new_facts_registered_and_unregistered():
    from server.services.chapter_card_c3_check import check_card_landing

    c3 = {"beats": [], "hook": "", "resistance": "", "new_facts": []}
    text = (
        "他掏出手机看了一眼，又拿起圆珠笔在纸上打问号。"
        "贺九万说给你三天期限，三天之内把担保人带来。"
        "老滚筒里头掉出一张折成四折的旧纸片。\n\n他收好纸片。"
    )
    issues = check_card_landing(text, c3, [])
    facts = [i for i in issues if i["kind"] == "新硬事实未登记"]
    details = " ".join(i["detail"] for i in facts)
    assert "手机" in details and "圆珠笔" in details and "三天" in details
    assert any("新机器能力" in i["detail"] for i in facts)

    # 已在 known 或卡内显式新增登记的不报
    c3_reg = {
        "beats": ["他掏出手机看了一眼。"],
        "hook": "",
        "resistance": "",
        "new_facts": ["圆珠笔一支（来源：前文）"],
    }
    issues_reg = check_card_landing(
        "他掏出手机看了一眼，又拿起圆珠笔。贺九万给了三天期限。",
        c3_reg, [], extra_known=["三天"],
    )
    assert issues_reg == []
    # 自我更正“三天，不，六天”不算新期限；无期限提示词的普通天数不算
    plain = check_card_landing("三天，不，六天。他算了一天账，还剩六天。", c3, [])
    assert plain == []


def test_ba_chapter_1_skips_new_facts_and_is_empty_safe():
    from server.services.chapter_card_c3_check import check_card_landing

    c3 = {"beats": ["周德海借到手机。"], "hook": "", "resistance": "", "new_facts": []}
    # 第1章无上一章硬事实：跳过新硬事实类，但卡内拍仍可提示
    issues = check_card_landing(
        "周德海借到手机，给麻六打了个电话。", c3, [], skip_new_facts=True,
    )
    assert not any(i["kind"] == "新硬事实未登记" for i in issues)
    assert check_card_landing("", c3, []) == []
    assert check_card_landing("正文", None, []) == []


def _fake_ok(text: str, calls: list[dict]):
    def fake(role, messages, **kw):
        calls.append({"role": role, "messages": messages, "kw": dict(kw)})
        return {
            "ok": True, "text": text, "tier_used": "amd", "model": "DeepSeek-V4.1-Flash",
            "temperature": 0.8, "temperature_sent": True, "request_temperature": 0.8,
        }
    return fake


INPUTS = {
    "title": "书",
    "chapter": "2",
    "outline": "题材：都市；主角：周德海。",
    "chapter_event": "第2章推进",
    "ending_stop": "钩子",
    "tone": "冷",
    "target_words": "3000",
    "prev_state": "上一章末状态",
    "prev_tail": "上一章末尾原文",
    "prev_facts": "1. 时间锚点：第一天。",
}


def test_ba_onebrain_wiring_p2_only_not_blocking():
    from server.services.onebrain_service import run_onebrain_chapter

    card = """## 一、本章必发生的 3 件事
1. 周德海把兑店契摊在桌面上，问住「欠款可展期」。
2. 仇弟递出清店通知。
3. 仇弟回办公室被贺九万一句一顿地骂，签的人担责。

## 三、章末钩子
贺九万把清店通知翻过来签了「欠款可展期」。
"""
    draft = "周德海掏出手机给麻六打电话。\n\n他关门回家。"
    calls: list[dict] = []
    r = run_onebrain_chapter(
        INPUTS, model="DeepSeek-V4.1-Flash", chat_fn=_fake_ok(draft, calls),
        card_text=card, chapter_number=2, prev_text="上一章结尾。",
    )
    assert r["ok"] is True and r["final_text"] == draft
    assert r["card_c3_issues"]
    assert any(h["source"] == "chapter_card_c3" and h["kind"] == "章末钩子被改写"
               for h in r["p2_hints"])
    assert any(h["source"] == "chapter_card_c3" and "手机" in h["detail"]
               for h in r["p2_hints"])
    # 仍是一次调用，无返工/阻断
    assert r["calls_count"] == 1 and len(calls) == 1
    assert not r.get("blocked")

    # 第1章：skip_new_facts（不报新硬事实）
    calls1: list[dict] = []
    r1 = run_onebrain_chapter(
        {**INPUTS, "chapter": "1", "prev_facts": ""}, model="DeepSeek-V4.1-Flash",
        chat_fn=_fake_ok(draft, calls1), card_text=card, chapter_number=1,
    )
    assert r1["ok"] is True
    assert not any(h["kind"] == "新硬事实未登记" for h in r1["p2_hints"])