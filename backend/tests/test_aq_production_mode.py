# -*- coding: utf-8 -*-
"""阶段AQ 单测：默认轮A固化 + 温度硬校验 + 心理模板限频 + 账目数字组合计频 + 返工注入。"""
from __future__ import annotations

import pytest

BEATS = "第1拍 …\n第2拍 …\n第3拍 …\n第4拍 …\n第5拍 …"
DRAFT = "沈砚把话咽了回去。"
REVIEW = "自审：已改。\n【正文】\n沈砚低头抄完最后一页。"


def _fake_chat_ok(calls):
    seq = [BEATS, DRAFT, REVIEW]

    def fake(role, messages, **kw):
        calls.append({"role": role, "kw": dict(kw), "messages": messages})
        i = min(len(calls) - 1, len(seq) - 1)
        return {
            "ok": True, "text": seq[i], "tier_used": "amd",
            "model": "DeepSeek-V4.1-Flash", "temperature": 0.8,
            "temperature_sent": True, "request_temperature": 0.8,
        }

    return fake


# ---------------------------------------------------------------- 默认 production

def test_default_structure_onebrain_and_production_kept_experimental():
    """阶段AS 起默认 onebrain；production（轮A）保留为显式可选实验；am/an 仍 400。"""
    from fastapi import HTTPException

    from server.routers.books import OneClickIn
    from server.routers.production import GenerateIn, _structure_for_payload
    from server.services.structure_mode import (
        DEFAULT_STRUCTURE, STRUCTURE_MODES, STRUCTURE_PRODUCTION,
        allowed_structure, is_production, normalize_structure,
    )

    assert DEFAULT_STRUCTURE == "onebrain"
    assert STRUCTURE_MODES[0] == "onebrain"
    assert normalize_structure(None) == "onebrain"
    assert normalize_structure("") == "onebrain"
    assert normalize_structure("bogus") == "onebrain"
    assert normalize_structure("production") == "production"
    assert normalize_structure("full") == "full"
    assert is_production("production") and not is_production(None) and not is_production("full")
    assert allowed_structure("") and allowed_structure("production") and allowed_structure("onebrain")

    assert OneClickIn(name="书").structure == "onebrain"
    assert GenerateIn().structure == "onebrain"
    assert _structure_for_payload("") == {"structure": "onebrain"}
    assert _structure_for_payload("onebrain") == {"structure": "onebrain"}
    assert _structure_for_payload("production") == {"structure": "production"}
    assert _structure_for_payload("full") == {"structure": "full"}
    assert _structure_for_payload("minimal") == {"structure": "minimal"}
    for raw in ("am", "an"):
        with pytest.raises(HTTPException) as ei:
            _structure_for_payload(raw)
        assert ei.value.status_code == 400
    with pytest.raises(HTTPException):
        _structure_for_payload("produciton")


# ---------------------------------------------------------------- 温度硬校验

def test_temperature_verification_reads_actual_body_fields():
    from server.services import llm_service as L

    good = {"ok": True, "temperature_sent": True, "request_temperature": 0.8,
            "tier_used": "amd", "model": "DeepSeek-V4.1-Flash"}
    v = L.verify_temperature_result(good, 0.8)
    assert v["verified"] is True and v["request_temperature"] == 0.8

    # WorkBuddy / web_gateway：请求体没有 temperature → 未证实
    bad1 = {"ok": True, "temperature_sent": False, "request_temperature": None, "tier_used": "workbuddy"}
    v1 = L.verify_temperature_result(bad1, 0.8)
    assert v1["verified"] is False and "未发送" in v1["reason"]

    # 静默回落成别的温度 → 未证实
    bad2 = {"ok": True, "temperature_sent": True, "request_temperature": 0.7, "tier_used": "amd"}
    assert L.verify_temperature_result(bad2, 0.8)["verified"] is False

    # 失败调用不算已证实
    assert L.verify_temperature_result({"ok": False}, 0.8)["verified"] is False

    # 暴露最近一次实际请求体温度
    info = L._note_request_temperature(good, role="writer", expected=0.8)
    assert info["verified"] is True
    last = L.get_last_request_temperature()
    assert last["request_temperature"] == 0.8 and last["verified"] is True
    assert last["tier_used"] == "amd"


def test_production_mode_passes_temp_08_and_reports_verified(monkeypatch):
    from server.services import production_mode_service as P

    calls = []
    r = P.run_production_chapter(
        "建康县衙·市籍诈冒", "沈砚被推出来顶罪。", "冷、实", rounds=2,
        model="DeepSeek-V4.1-Flash", base_chat_fn=_fake_chat_ok(calls),
    )
    assert r["ok"] is True, r
    assert r["temperature_verified"] is True
    assert r["temperature_expected"] == 0.8
    assert r["temperature_actual"] == ["0.8"]
    assert r["temperature_warning"] == ""
    assert len(calls) == 4 and all(c["kw"].get("temperature") == 0.8 for c in calls)
    assert all(a["verified"] and a["request_temperature"] == 0.8 for a in r["temperature_audit"])
    assert r["final_text"].startswith("沈砚低头")
    assert r["final_debug"]["counts"].keys() >= {
        "mental_template_repeat", "amount_motif_repeat", "duplicate_sentences",
    }


@pytest.mark.parametrize("bad_resp,reason_tok", [
    ({"ok": True, "temperature_sent": False, "request_temperature": None, "tier_used": "workbuddy"},
     "未发送"),
    ({"ok": True, "temperature_sent": True, "request_temperature": 0.7, "tier_used": "amd"},
     "期望"),
])
def test_production_mode_silent_fallback_blocks_draft(bad_resp, reason_tok):
    from server.services import production_mode_service as P

    def fake(role, messages, **kw):
        return {"text": BEATS, "model": "x", **bad_resp}

    r = P.run_production_chapter(
        "题", "核", "调", rounds=1, model="DeepSeek-V4.1-Flash", base_chat_fn=fake,
    )
    assert r["ok"] is False
    assert r["temperature_verified"] is False
    assert r["final_text"] == ""          # 不允许未证实温度的稿子流出
    assert "温度硬校验失败" in (r["error"] or "") or "温度硬校验失败" in (r["temperature_warning"] or "")
    assert r["temperature_warning"]
    assert any(reason_tok in str(a.get("reason") or "") for a in r["temperature_audit"])


# ---------------------------------------------------------------- 两类复读拦截

def test_mental_template_repeat_limit_two():
    from server.services.manuscript_debug_service import check_mental_template_repeat

    two = "沈砚把话咽回去。\n他又咽回了后半句。\n"
    assert check_mental_template_repeat(two) == []
    three = "沈砚把话咽回去。\n他又咽回了后半句。\n她咽下那口气。\n"
    issues = check_mental_template_repeat(three)
    assert len(issues) == 1
    it = issues[0]
    assert it["level"] == "P2" and it["kind"] == "心理模板复读" and it["source"] == "editor_debug"
    assert "3 次" in it["detail"] and "第1段" in it["detail"] and "第3段" in it["detail"]
    assert it["quotes"] and it["hint"]


def test_amount_motif_repeat_normalizes_cn_and_approximations():
    from server.services.manuscript_debug_service import check_amount_motif_repeat

    # 五十文 + 五十来文 = 同一主题 2 次 → 允许（首次交代+一次回收）
    ok = "他交了五十文。\n后来又说五十来文不够。\n"
    assert check_amount_motif_repeat(ok) == []
    # 再加一次「50文」→ 3 次 → 报账目复读
    bad = "他交了五十文。\n后来又说五十来文不够。\n账上记着50文。\n"
    issues = check_amount_motif_repeat(bad)
    assert len(issues) == 1
    it = issues[0]
    assert it["level"] == "P2" and it["kind"] == "账目复读"
    assert "50文" in it["detail"] and "3 次" in it["detail"]
    assert len(it["quotes"]) == 3
    # 八十文 / 80文 归一为同一主题
    bad2 = "八十文。\n又写80文。\n再提八十文。\n"
    issues2 = check_amount_motif_repeat(bad2)
    assert len(issues2) == 1 and "80文" in issues2[0]["detail"]
    # 不同数字各出现 2 次不误报
    assert check_amount_motif_repeat("八十文。八十文。\n三成。三成。\n") == []


def test_run_manuscript_debug_six_checks_and_am_injection(monkeypatch):
    from server.services import am_service as A
    from server.services import cross_scene_ledger as L
    from server.services.manuscript_debug_service import run_manuscript_debug

    text = (
        "沈砚把话咽了回去。\n"
        "他又咽回了半句。\n"
        "她咽下那口气。\n"
        "他交了五十文。\n"
        "她又提五十来文。\n"
        "账上又记50文。\n"
    )
    dbg = run_manuscript_debug(text)
    assert dbg["ok"] is True
    assert dbg["counts"]["mental_template_repeat"] == 1
    assert dbg["counts"]["amount_motif_repeat"] == 1
    kinds = [i["kind"] for i in dbg["result"]]
    assert "心理模板复读" in kinds and "账目复读" in kinds

    # AO 跨场账本（monkeypatch 返回一条位置瞬移硬伤）
    def fake_ledger(t, **kw):
        return {
            "ok": True, "status": "ok", "counts": {"location_teleport": 1},
            "issues": [{
                "level": "P2", "kind": "角色状态", "code": "location_teleport",
                "detail": "人物位置瞬移：县衙 → 籍库", "quotes": ["在县衙", "在籍库"],
                "hint": "补转场动作", "source": "cross_scene_ledger",
            }],
        }

    monkeypatch.setattr(L, "run_cross_scene_ledger", fake_ledger)

    calls = []
    seq = [BEATS, text, "自审：已改。\n【正文】\n干净收束。"]
    captured_review = []

    def fake_chat(role, messages, **kw):
        calls.append(messages)
        i = min(len(calls) - 1, len(seq) - 1)
        if len(messages) >= 4:
            captured_review.append(messages[-1]["content"])
        return {
            "ok": True, "text": seq[i], "tier_used": "amd",
            "model": "DeepSeek-V4.1-Flash", "temperature": 0.8,
            "temperature_sent": True, "request_temperature": 0.8,
        }

    r = A.generate_with_maliang_loop(
        "题", "核", "调", rounds=1, model="DeepSeek-V4.1-Flash",
        chat_fn=fake_chat, with_debug=True, with_ledger=True,
    )
    assert r["ok"] is True
    prompt = captured_review[0]
    assert "心理模板复读" in prompt and "账目复读" in prompt
    assert A.LEDGER_FEEDBACK_HEADER in prompt and "人物位置瞬移" in prompt and "补转场动作" in prompt
    drows = r["debug_rounds"][0]
    assert drows["counts"]["mental_template_repeat"] >= 1
    assert drows["counts"]["amount_motif_repeat"] >= 1
    assert r["ledger_rounds"][0]["issues_count"] == 1
    assert r["ledger_rounds"][0]["codes"] == ["location_teleport"]
    assert r["ledger_total_issues"] == 1
    # debug_issues_count 合并 AK + AO（AK 至少 2 条 + ledger 1 条）
    assert r["calls"][2]["debug_issues_count"] >= 3
    assert r["calls"][2]["ledger_issues_count"] == 1
    # 新标签在返工提示里可读
    block = A.format_debug_feedback({"issues": dbg["result"]})
    assert "- 心理模板复读：" in block and "- 账目复读：" in block