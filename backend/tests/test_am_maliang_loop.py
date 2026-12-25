# -*- coding: utf-8 -*-
"""阶段AM · 复现参考实现完整内核单测（外化章纲 → 依据章纲成稿 → 会话级定向自审返工）。

覆盖：
- 三份 prompt v1（role=writer）：chapter_beats_out / chapter_from_beats / chapter_targeted_review
  约束① 5 拍每拍三样 + 字数预算 600/600/500/700/500 + 总约 2200 字；
  约束② beats 原文进 user 消息；约束③ 4 类硬伤清单 + 引原句 + 禁泛泛润色 + 输出整章（非 patch）
- generate_with_maliang_loop：严格 1 次章纲 + 1 次成稿 + rounds 次返工；
  每轮 messages 角色链、assistant 为上一轮真实输出（echo + sha256）；不写盘；
  rounds 可配；返工失败保留上一稿 partial_error；temperature_note 写明未改 温/effort
- structure_mode am 并列 + 路由显式 400 拒绝（不静默回落 full）；默认 full/minimal 零改动
全离线（fake chat），不调真模型。
"""
from __future__ import annotations

import hashlib
import pytest

BEATS = (
    "拍1（约600字）\n"
    "1. 事与物理状态：建康县衙正堂，化雪天，砖面沁水；沈砚跪在第三块砖上，双手空着。\n"
    "2. 主角这一拍的算盘：想掩住膝盖发抖；怕先被问罪；咽回“有人送旧谱来”的话；算鞭杖一百的后果。\n"
    "3. 规则/伏笔露出到哪一层：只露顾翊翻不到、徐昭有一行死法，不点名规则。\n"
    "4. 关键台词：“小人描过。”\n"
    "拍2（约600字）……拍3（约500字）……拍4（约700字）……拍5（约500字）……"
)
DRAFT = "沈砚跪在建康县衙正堂的冷砖上，膝头早已不是他的了。初稿正文到此。"
REVIEW1_RAW = "【自审清单】\n1. 物理与时间线：原句「砖面沁水」→ 无\n2. 主角动机：原句「想掩住膝盖发抖」→ 无\n3. 规则/数字/名词：无\n4. 对白模板腔：无\n【正文】\n返工稿一：沈砚跪在冷砖上，把手缩进袖里。"
REVIEW2_RAW = "【自审清单】\n1. 物理与时间线：无\n2. 主角动机：原句「手缩进袖里」→ 改清楚\n3. 规则/数字/名词：无\n4. 对白模板腔：无\n【正文】\n返工稿二：沈砚跪在冷砖上，听见堂上念“市籍诈冒”。"


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def test_three_am_prompts_registered_with_hard_constraints():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    beats = get_prompt("chapter_beats_out")
    fromb = get_prompt("chapter_from_beats")
    review = get_prompt("chapter_targeted_review")
    for p in (beats, fromb, review):
        assert p.version == "2" and p.role == "writer"

    # 约束①：外化 5 拍，每拍强制三样 + 字数预算 + 总约 2200 字
    bt = beats.body
    for kw in ("输出格式：5 拍", "事与物理状态", "关键道具在谁手里", "主角这一拍的算盘",
               "怎么掂量", "规则/伏笔露出到哪一层", "拍1 约 600 字", "拍2 约 600 字",
               "拍3 约 500 字", "拍4 约 700 字", "拍5 约 500 字", "总篇幅约 2200 字",
               "只写章纲，不要写本章正文"):
        assert kw in bt, f"beats prompt 缺少: {kw}"
    assert "{{topic}}" in bt and "{{core}}" in bt and "{{tone}}" in bt

    # 约束②：章纲原文作为 user 消息的一部分喂回（prompt 里有 {{beats}}）
    ft = fromb.body
    assert "{{beats}}" in ft and "自己写的 5 拍章纲" in ft
    assert "只输出本章正文" in ft

    # 约束③：4 类硬伤清单逐条、引原句、禁泛泛润色、输出整章非 patch
    rt = review.body
    for kw in ("禁止泛泛润色", "物理与时间线", "主角动机", "规则/数字/名词", "对白模板腔",
               "引用你自己正文里的原句", "必须输出整章正文，不是逐句 patch",
               "不许只给修改片段", "【自审清单】", "【正文】"):
        assert kw in rt, f"review prompt 缺少: {kw}"
    assert "{{review_round}}" in rt and "{{total_rounds}}" in rt


def test_prepare_loop_inputs_validation_and_tone_first_line():
    from server.services.am_service import prepare_loop_inputs

    inp = prepare_loop_inputs(
        topic="建康县衙·市籍诈冒", core="梗概", tone="冷、实、带一点自嘲的盘算\n第二行",
        title="", chapter=1, target_words=3000,
    )
    assert inp["title"] == "建康县衙·市籍诈冒"
    assert inp["tone"] == "冷、实、带一点自嘲的盘算"
    assert inp["chapter"] == "1" and inp["target_words"] == "3000"
    with pytest.raises(ValueError):
        prepare_loop_inputs(topic=" ", core="梗概")
    with pytest.raises(ValueError):
        prepare_loop_inputs(topic="题目", core=" ")


def test_loop_chain_echo_sha_and_return_shape():
    from server.services.am_service import TEMPERATURE_NOTE, generate_with_maliang_loop

    sent: list[list[dict[str, str]]] = []
    replies = [
        {"ok": True, "text": BEATS, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
        {"ok": True, "text": DRAFT, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
        {"ok": True, "text": REVIEW1_RAW, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
        {"ok": True, "text": REVIEW2_RAW, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
    ]

    def fake_chat(role, messages, **kw):
        assert role == "writer"
        assert kw.get("model") == "deepseek-v4.1-flash"
        assert kw.get("max_tokens") == 8000
        sent.append([dict(m) for m in messages])
        return replies[len(sent) - 1]

    r = generate_with_maliang_loop(
        "建康县衙·市籍诈冒·抄手沈砚·脑子里的生死簿",
        core="太清元年冬，建康县衙审市籍诈冒……",
        tone="冷、实、带一点自嘲的盘算（抄手算笔墨钱）",
        rounds=2, model="deepseek-v4.1-flash", title="南城旧案", chapter=1, target_words=3000,
        chat_fn=fake_chat,
    )
    assert r["ok"] is True and r["error"] == "" and r["partial_error"] == ""
    assert r["calls_count"] == 4 and len(sent) == 4
    assert r["rounds"] == 2 and r["review_rounds"] == 2
    assert r["beats"] == BEATS and r["beats_meta"]["sha256"] == _sha(BEATS)
    assert r["final_text"] == "返工稿二：沈砚跪在冷砖上，听见堂上念“市籍诈冒”。"
    assert r["final_sha256"] == _sha(r["final_text"])
    assert r["written_to_disk"] is False
    assert r["echo_all_ok"] is True
    assert r["temperature_note"] == TEMPERATURE_NOTE
    assert "WorkBuddy 通道不传 temperature/effort" in r["temperature_note"]
    assert "未改" in r["temperature_note"] and "deepseek-v4.1-flash" in r["temperature_note"]
    assert r["model"] == "deepseek-v4.1-flash" and r["tier"] == "workbuddy"

    # 第 1 轮：单条 user 外化 5 拍章纲
    m1 = sent[0]
    assert [m["role"] for m in m1] == ["user"]
    assert "外化的 5 拍章纲" in m1[0]["content"] and "建康县衙" in m1[0]["content"]
    # 第 2 轮：user 初写指令 → assistant 必须是第1轮真实章纲 → user 依据章纲写正文（含章纲原文）
    m2 = sent[1]
    assert [m["role"] for m in m2] == ["user", "assistant", "user"]
    assert m2[1]["content"] == BEATS
    assert "自己写的 5 拍章纲" in m2[2]["content"] and BEATS in m2[2]["content"]
    assert "只输出本章正文" in m2[2]["content"]
    # 第 3 轮：assistant 必须是第 2 轮真实正文初稿；user 是 4 类定向检查清单
    m3 = sent[2]
    assert [m["role"] for m in m3] == ["user", "assistant", "user", "assistant", "user"]
    assert m3[3]["content"] == DRAFT
    assert "禁止泛泛润色" in m3[4]["content"] and "必须输出整章正文" in m3[4]["content"]
    assert "第 1 轮返工" in m3[4]["content"] and "共 2 轮" in m3[4]["content"]
    # 第 4 轮：assistant 是第 3 轮真实输出（含【自审清单】的原文），不是伪造或仅正文
    m4 = sent[3]
    assert [m["role"] for m in m4] == ["user", "assistant", "user", "assistant", "user", "assistant", "user"]
    assert m4[5]["content"] == REVIEW1_RAW
    assert "第 2 轮返工" in m4[6]["content"]

    # calls echo + sha256 证据
    c = r["calls"]
    assert c[0]["assistant_echo_equals_prev"] is None and c[0]["stage"] == "beats_out"
    assert c[1]["assistant_echo_equals_prev"] is True and c[1]["assistant_sha256"] == _sha(BEATS)
    assert c[2]["assistant_echo_equals_prev"] is True and c[2]["assistant_sha256"] == _sha(DRAFT)
    assert c[3]["assistant_echo_equals_prev"] is True and c[3]["assistant_sha256"] == _sha(REVIEW1_RAW)
    assert [x["stage"] for x in c] == ["beats_out", "draft_from_beats", "targeted_review", "targeted_review"]
    assert [x["messages_roles"] for x in c] == [
        ["user"],
        ["user", "assistant", "user"],
        ["user", "assistant", "user", "assistant", "user"],
        ["user", "assistant", "user", "assistant", "user", "assistant", "user"],
    ]
    assert c[1]["output_sha256"] == _sha(DRAFT) and c[2]["raw_sha256"] == _sha(REVIEW1_RAW)
    assert len(r["drafts"]) == 3
    assert [d["stage"] for d in r["drafts"]] == ["draft_from_beats", "targeted_review", "targeted_review"]
    assert r["drafts"][0]["text"] == DRAFT
    assert r["drafts"][1]["text"] == "返工稿一：沈砚跪在冷砖上，把手缩进袖里。"
    assert "物理与时间线：原句" in r["drafts"][1]["notes"]


def test_loop_rounds_one_and_review_failure_keeps_previous():
    from server.services.am_service import generate_with_maliang_loop

    calls = {"n": 0}

    def fake_ok(role, messages, **kw):
        calls["n"] += 1
        return [
            {"ok": True, "text": BEATS, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"},
            {"ok": True, "text": DRAFT, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"},
            {"ok": True, "text": REVIEW1_RAW, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"},
        ][calls["n"] - 1]

    r1 = generate_with_maliang_loop("题目", core="梗概", tone="冷", rounds=1, model="deepseek-v4.1-flash",
                                    chat_fn=fake_ok)
    assert r1["ok"] is True and r1["calls_count"] == 3 and r1["review_rounds"] == 1
    assert r1["final_text"] == "返工稿一：沈砚跪在冷砖上，把手缩进袖里。"

    # 返工轮失败：保留上一稿（ok=True + partial_error），calls 记录失败轮
    calls["n"] = 0

    def fake_fail_review(role, messages, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"ok": True, "text": BEATS, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"}
        if calls["n"] == 2:
            return {"ok": True, "text": DRAFT, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"}
        return {"ok": False, "error": "上游限流"}

    r2 = generate_with_maliang_loop("题目", core="梗概", tone="冷", rounds=2, model="deepseek-v4.1-flash",
                                    chat_fn=fake_fail_review)
    assert r2["ok"] is True and r2["final_text"] == DRAFT
    assert "第 1 轮定向自审失败" in r2["partial_error"] and "保留上一稿" in r2["partial_error"]
    assert r2["calls_count"] == 3 and r2["calls"][-1]["ok"] is False
    assert r2["review_rounds"] == 0

    # 外化章纲失败：硬失败，calls=1，不产生正文
    def fail_beats(role, messages, **kw):
        return {"ok": False, "error": "boom"}

    r3 = generate_with_maliang_loop("题目", core="梗概", tone="冷", rounds=2, model="deepseek-v4.1-flash",
                                    chat_fn=fail_beats)
    assert r3["ok"] is False and r3["calls_count"] == 1 and r3["final_text"] == "" and "boom" in r3["error"]


def test_structure_mode_am_parallel_and_routes_reject():
    from fastapi import HTTPException

    from server.routers.books import OneClickIn
    from server.routers.production import GenerateIn, _structure_for_payload
    from server.services.structure_mode import (
        STRUCTURE_AM, STRUCTURE_AN, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_MODES, STRUCTURE_ONEBRAIN,
        STRUCTURE_PRODUCTION, allowed_structure, is_am, is_minimal, is_onebrain, normalize_structure,
    )

    assert STRUCTURE_MODES == (
        STRUCTURE_ONEBRAIN, STRUCTURE_PRODUCTION, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_AM, STRUCTURE_AN,
    )
    assert normalize_structure("am") == "am" and normalize_structure(" AM ") == "am"
    assert normalize_structure("bogus") == "onebrain" and normalize_structure(None) == "onebrain"
    assert is_am("am") and not is_am("onebrain") and not is_am("minimal") and not is_am("full")
    assert is_minimal("minimal") and not is_minimal("am")
    assert is_onebrain("onebrain") and is_onebrain(None) and not is_onebrain("am")
    assert allowed_structure("am") and allowed_structure("") and not allowed_structure("a-m")

    assert OneClickIn(name="书").structure == "onebrain"
    assert GenerateIn().structure == "onebrain"
    assert _structure_for_payload("full") == {"structure": "full"} and _structure_for_payload("") == {"structure": "onebrain"}
    assert _structure_for_payload("onebrain") == {"structure": "onebrain"}
    assert _structure_for_payload("production") == {"structure": "production"}
    assert _structure_for_payload("minimal") == {"structure": "minimal"}
    for raw in ("am", " AM "):
        with pytest.raises(HTTPException) as ei:
            _structure_for_payload(raw)
        assert ei.value.status_code == 400 and "am" in str(ei.value.detail)
    with pytest.raises(HTTPException) as ei2:
        _structure_for_payload("a-m")
    assert ei2.value.status_code == 400

    # 服务源码不写盘、不调 temperature/effort
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "server" / "services" / "am_service.py"
    st = src.read_text(encoding="utf-8")
    assert "write_text" not in st and "write_bytes" not in st and "open(" not in st
    assert "temperature=" not in st and "effort=" not in st