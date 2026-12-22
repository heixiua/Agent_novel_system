# -*- coding: utf-8 -*-
"""阶段AN · AM + AK 捉虫接入定向返工单测（开关形式，不改默认链路）。

覆盖：
- format_debug_feedback：四类 AK issue → 指定标签/原文引句；无命中提示；末尾边界（只改硬伤、不改文风）
- generate_with_maliang_loop(with_debug=True)：每轮返工前对当前草稿跑 run_manuscript_debug，
  issues 追加进返工 user 消息；calls / drafts / debug_rounds 记 debug_issues_count；
  真实整句重复可被检测并注入；echo/sha 不变
- with_debug=False（默认）：行为与 AM 逐字一致，不调捉虫、不追加块
- structure=an 并列 + 路由 400（不静默回落）；默认 full/minimal/onebrain/am 不变
全离线（fake chat），不调真模型。
"""
from __future__ import annotations

import hashlib
import pytest

BEATS = "拍1（约600字）\n1. 事与物理状态：沈砚跪在堂下。\n2. 主角这一拍的算盘：先听着。\n3. 规则/伏笔露出到哪一层：只露现象。"
DRAFT = "沈砚跪在建康县衙正堂的冷砖上，膝头早已不是他的了。初稿正文到此。"
DRAFT_REPEAT = (
    "沈砚跪在建康县衙正堂的冷砖上，膝头早已不是他的了。风从门缝钻进来。"
    "沈砚跪在建康县衙正堂的冷砖上，膝头早已不是他的了。"
)
REVIEW1_RAW = "【自审清单】\n1. 物理与时间线：无\n2. 主角动机：无\n3. 规则/数字/名词：无\n4. 对白模板腔：无\n【正文】\n返工稿一：沈砚跪在冷砖上，把手缩进袖里。"
REVIEW2_RAW = "【自审清单】\n1. 物理与时间线：无\n2. 主角动机：无\n3. 规则/数字/名词：无\n4. 对白模板腔：无\n【正文】\n返工稿二：沈砚跪在冷砖上，听见堂上念“市籍诈冒”。"


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _replies():
    return [
        {"ok": True, "text": BEATS, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
        {"ok": True, "text": DRAFT, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
        {"ok": True, "text": REVIEW1_RAW, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
        {"ok": True, "text": REVIEW2_RAW, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy", "temperature": 0.8},
    ]


def test_format_debug_feedback_labels_empty_and_boundary():
    from server.services.am_service import (
        DEBUG_FEEDBACK_BOUNDARY, DEBUG_FEEDBACK_EMPTY, DEBUG_FEEDBACK_HEADER, format_debug_feedback,
    )

    issues = [
        {"kind": "数字自洽", "detail": "同一笔钱对不上：一处写「四十九块」，另一处写「四十块」", "quotes": ["润笔钱三百文", "账上记着"]},
        {"kind": "钱流/权责对齐", "detail": "这笔钱前后收付方对调", "quotes": ["我退你二十文", "你退我二十文"]},
        {"kind": "专名归属", "detail": "专名「甲字第三帙」同时出现在两件不同东西上", "quotes": ["催缴单上的甲字第三帙", "账本上的甲字第三帙"]},
        {"kind": "整句重复", "detail": "同一句 14 个字原样出现 2 次", "quotes": ["沈砚跪在建康县衙正堂的冷砖上", "沈砚跪在建康县衙正堂的冷砖上"]},
    ]
    block = format_debug_feedback({"issues": issues})
    assert block.startswith(DEBUG_FEEDBACK_HEADER)
    assert DEBUG_FEEDBACK_HEADER == "【代码级捉虫结果——只改这些硬伤，不要改文风/句式/已写好的细节】"
    assert "- 数字自洽：同一笔钱对不上" in block and "（原文：润笔钱三百文 / 账上记着）" in block
    assert "- 钱流权责：这笔钱前后收付方对调" in block and "（原文：我退你二十文 / 你退我二十文）" in block
    assert "- 专名归属：专名「甲字第三帙」" in block
    assert "- 整句重复：同一句 14 个字原样出现 2 次" in block
    assert block.rstrip().endswith(DEBUG_FEEDBACK_BOUNDARY)
    assert "物理位置 / 时间跨度 / 规则边界 / 情绪优先级" in block
    assert "不要改文风/句式/已写好的细节" in block
    assert "文风、句式、节奏及已写好的细节一律不动" in block

    # 支持直接传 issues 列表 或 run_manuscript_debug 的 result 键
    assert format_debug_feedback(issues).count("\n- ") == 4
    assert "- 数字自洽：" in format_debug_feedback({"result": issues[:1]})

    empty = format_debug_feedback([])
    assert DEBUG_FEEDBACK_EMPTY in empty
    assert "本轮捉虫无命中，按 4 类硬伤清单自检即可" in empty
    assert "（原文：" not in empty and "\n- " not in empty
    assert empty.rstrip().endswith(DEBUG_FEEDBACK_BOUNDARY)


def test_loop_with_debug_injects_ak_issues_and_counts(monkeypatch):
    from server.services import am_service
    from server.services.am_service import (
        DEBUG_FEEDBACK_BOUNDARY, DEBUG_FEEDBACK_HEADER, generate_with_maliang_loop,
    )

    seen_inputs: list[str] = []
    debug_calls = {"n": 0}

    def fake_debug(text):
        seen_inputs.append(text)
        debug_calls["n"] += 1
        if debug_calls["n"] == 1:
            return {
                "ok": True, "status": "ok",
                "issues": [
                    {"level": "P2", "kind": "数字自洽", "detail": "同一笔钱对不上", "quotes": ["三百文", "三十文"], "hint": "统一"},
                    {"level": "P2", "kind": "钱流/权责对齐", "detail": "收付方对调", "quotes": ["我退你", "你退我"], "hint": "统一"},
                ],
                "counts": {"number_self_consistency": 1, "transaction_roles": 1,
                           "proper_noun_ownership": 0, "duplicate_sentences": 0},
                "checks": {"number_self_consistency": "ok", "transaction_roles": "ok",
                           "proper_noun_ownership": "ok", "duplicate_sentences": "ok"},
            }
        return {
            "ok": True, "status": "ok", "issues": [], "counts": {},
            "checks": {"number_self_consistency": "ok", "transaction_roles": "ok",
                       "proper_noun_ownership": "ok", "duplicate_sentences": "ok"},
        }

    monkeypatch.setattr(am_service, "run_manuscript_debug", fake_debug)

    sent: list[list[dict[str, str]]] = []
    replies = _replies()

    def fake_chat(role, messages, **kw):
        assert role == "writer"
        assert kw.get("model") == "deepseek-v4.1-flash" and kw.get("max_tokens") == 8000
        assert "temperature" not in kw and "effort" not in kw
        sent.append([dict(m) for m in messages])
        return replies[len(sent) - 1]

    r = generate_with_maliang_loop(
        "建康县衙·市籍诈冒·抄手沈砚·脑子里的生死簿",
        core="太清元年冬，建康县衙审市籍诈冒……",
        tone="冷、实、带一点自嘲的盘算（抄手算笔墨钱）",
        rounds=2, model="deepseek-v4.1-flash", title="建康生死簿", chapter=1, target_words=3000,
        chat_fn=fake_chat, with_debug=True, trace_messages=True,
    )
    assert r["ok"] is True and r["calls_count"] == 4 and r["review_rounds"] == 2
    assert r["echo_all_ok"] is True and r["written_to_disk"] is False
    assert r["with_debug"] is True
    assert seen_inputs == [DRAFT, "返工稿一：沈砚跪在冷砖上，把手缩进袖里。"]
    assert [x["issues_count"] for x in r["debug_rounds"]] == [2, 0]
    assert r["debug_rounds"][0]["counts"]["number_self_consistency"] == 1
    assert r["debug_rounds"][0]["counts"]["transaction_roles"] == 1
    assert r["debug_rounds"][0]["kinds"] == ["数字自洽", "钱流/权责对齐"]
    assert r["debug_rounds"][0]["input_sha256"] == _sha(DRAFT)
    assert r["debug_rounds"][1]["issues_count"] == 0
    assert r["debug_total_issues"] == 2
    assert r["debug_boundary"] == DEBUG_FEEDBACK_BOUNDARY

    # 返工第 1 轮 user 消息：原 4 类清单 + 追加 AK 捉虫块
    m3 = sent[2]
    assert [m["role"] for m in m3] == ["user", "assistant", "user", "assistant", "user"]
    assert m3[3]["content"] == DRAFT
    u3 = m3[4]["content"]
    assert "禁止泛泛润色" in u3 and "必须输出整章正文" in u3
    assert DEBUG_FEEDBACK_HEADER in u3
    assert "- 数字自洽：同一笔钱对不上（原文：三百文 / 三十文）" in u3
    assert "- 钱流权责：收付方对调（原文：我退你 / 你退我）" in u3
    assert DEBUG_FEEDBACK_BOUNDARY in u3
    assert r["debug_rounds"][0]["block_sha256"] == _sha(u3[u3.index(DEBUG_FEEDBACK_HEADER):])
    # 返工第 2 轮：无命中提示仍追加，且不伪造 issues
    m4 = sent[3]
    assert m4[5]["content"] == REVIEW1_RAW
    u4 = m4[6]["content"]
    assert "第 2 轮返工" in u4
    assert "本轮捉虫无命中，按 4 类硬伤清单自检即可" in u4
    assert "\n- 数字自洽：" not in u4

    # 审计字段：calls / drafts / debug_rounds / 实际发送的 prompts
    c = r["calls"]
    assert [x["debug_issues_count"] for x in c] == [None, None, 2, 0]
    assert [x["debug_block_injected"] for x in c] == [False, False, True, True]
    assert c[2]["debug_block_sha256"] == r["debug_rounds"][0]["block_sha256"]
    assert c[3]["debug_block_sha256"] == r["debug_rounds"][1]["block_sha256"]
    assert [d.get("debug_issues_count") for d in r["drafts"]] == [None, 2, 0]
    assert r["prompts"]["targeted_review"][0] == u3
    assert r["prompts"]["targeted_review"][1] == u4
    assert r["messages_trace"][2]["messages"][4]["content"] == u3
    assert c[2]["assistant_echo_equals_prev"] is True and c[3]["assistant_echo_equals_prev"] is True


def test_loop_default_without_debug_keeps_am_behavior(monkeypatch):
    from server.services import am_service
    from server.services.am_service import generate_with_maliang_loop

    def must_not_call_debug(text):
        raise AssertionError("with_debug=False 不应调用捉虫")

    monkeypatch.setattr(am_service, "run_manuscript_debug", must_not_call_debug)

    sent: list[list[dict[str, str]]] = []
    replies = _replies()

    def fake_chat(role, messages, **kw):
        sent.append([dict(m) for m in messages])
        return replies[len(sent) - 1]

    r = generate_with_maliang_loop(
        "题目", core="梗概", tone="冷", rounds=2, model="deepseek-v4.1-flash", chat_fn=fake_chat,
    )
    assert r["ok"] is True and r["calls_count"] == 4 and r["echo_all_ok"] is True
    assert r["with_debug"] is False
    assert r["debug_rounds"] == [] and r["debug_total_issues"] == 0
    assert [c["debug_issues_count"] for c in r["calls"]] == [None, None, None, None]
    assert [c["debug_block_injected"] for c in r["calls"]] == [False, False, False, False]
    assert all(d.get("debug_issues_count") is None for d in r["drafts"])
    for m in (sent[2], sent[3]):
        user_msg = m[-1]["content"]
        assert "【代码级捉虫结果" not in user_msg
        assert "本轮捉虫无命中" not in user_msg
        assert "物理位置 / 时间跨度 / 规则边界 / 情绪优先级" not in user_msg


def test_loop_with_debug_real_duplicate_detection_injects_issue():
    from server.services.am_service import generate_with_maliang_loop

    sent: list[list[dict[str, str]]] = []
    replies = [
        {"ok": True, "text": BEATS, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"},
        {"ok": True, "text": DRAFT_REPEAT, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"},
        {"ok": True, "text": REVIEW1_RAW, "model": "deepseek-v4.1-flash", "tier_used": "workbuddy"},
    ]

    def fake_chat(role, messages, **kw):
        sent.append([dict(m) for m in messages])
        return replies[len(sent) - 1]

    r = generate_with_maliang_loop(
        "题目", core="梗概", tone="冷", rounds=1, model="deepseek-v4.1-flash",
        chat_fn=fake_chat, with_debug=True,
    )
    assert r["ok"] is True and r["calls_count"] == 3
    assert r["debug_rounds"][0]["issues_count"] >= 1
    assert "整句重复" in r["debug_rounds"][0]["kinds"]
    assert r["debug_rounds"][0]["counts"]["duplicate_sentences"] >= 1
    assert r["calls"][2]["debug_issues_count"] == r["debug_rounds"][0]["issues_count"]
    u = sent[2][-1]["content"]
    assert "【代码级捉虫结果" in u and "- 整句重复：" in u
    assert "同一句" in u and "原样出现" in u
    assert "不要改文风/句式/已写好的细节" in u
    assert "（原文：沈砚跪在建康县衙正堂的冷砖上 / 沈砚跪在建康县衙正堂的冷砖上）" in u


def test_structure_mode_an_parallel_and_routes_reject():
    from pathlib import Path

    from fastapi import HTTPException

    from server.routers.books import OneClickIn
    from server.routers.production import GenerateIn, _structure_for_payload
    from server.services.structure_mode import (
        STRUCTURE_AM, STRUCTURE_AN, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_MODES, STRUCTURE_ONEBRAIN,
        STRUCTURE_PRODUCTION, allowed_structure, is_am, is_an, is_minimal, is_onebrain, normalize_structure,
    )

    assert STRUCTURE_MODES == (
        STRUCTURE_ONEBRAIN, STRUCTURE_PRODUCTION, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_AM, STRUCTURE_AN,
    )
    assert normalize_structure("an") == "an" and normalize_structure(" AN ") == "an"
    assert normalize_structure("bogus") == "onebrain" and normalize_structure(None) == "onebrain"
    assert is_an("an") and not is_an("am") and not is_an("onebrain") and not is_an("minimal") and not is_an("full")
    assert is_am("am") and not is_am("an")
    assert is_onebrain("onebrain") and is_onebrain(None) and not is_onebrain("an")
    assert is_minimal("minimal") and not is_minimal("an")
    assert allowed_structure("an") and allowed_structure("") and not allowed_structure("a-n")

    assert OneClickIn(name="书").structure == "onebrain"
    assert GenerateIn().structure == "onebrain"
    assert _structure_for_payload("full") == {"structure": "full"} and _structure_for_payload("") == {"structure": "onebrain"}
    assert _structure_for_payload("onebrain") == {"structure": "onebrain"}
    assert _structure_for_payload("production") == {"structure": "production"}
    assert _structure_for_payload("minimal") == {"structure": "minimal"}
    for raw in ("am", "an", " AN "):
        with pytest.raises(HTTPException) as ei:
            _structure_for_payload(raw)
        assert ei.value.status_code == 400
        assert any(tok in str(ei.value.detail) for tok in ("am", "an"))
    with pytest.raises(HTTPException) as ei2:
        _structure_for_payload("a-n")
    assert ei2.value.status_code == 400

    server = Path(__file__).resolve().parents[1] / "server"
    bk = (server / "routers" / "books.py").read_text(encoding="utf-8")
    pr = (server / "routers" / "production.py").read_text(encoding="utf-8")
    src = (server / "services" / "am_service.py").read_text(encoding="utf-8")
    assert "STRUCTURE_AN" in bk and "structure=an 是 AM+AK 捉虫实验模式" in bk
    assert "STRUCTURE_AN" in pr and "structure=an 是 AM+AK 捉虫实验模式" in pr
    assert "write_text" not in src and "write_bytes" not in src and "open(" not in src
    assert "temperature=" not in src and "effort=" not in src
    assert "format_debug_feedback" in src and "run_manuscript_debug" in src and "with_debug" in src