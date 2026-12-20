# -*- coding: utf-8 -*-
"""阶段AH · 对白供给根因修复：拆场回合数下限（max_turns 每场 clamp ≥4 + 全章 ≥24 补回合 + P2 告警）。

全离线（fake chat_fn），不调真模型。
"""
from __future__ import annotations

import json
from pathlib import Path


def _chars():
    return {
        "甲": {
            "id": "甲", "role": "主角", "description": "甲是主角。",
            "voice": "句长中位4–9字；口头禅「甲的口气」；禁「您」。",
            "syntax_ban": "禁止连续三句陈述。",
            "want_deep": "甲想查清旧账。", "believes_wrong": "甲信错了人。",
            "weakness_bait": "甲的软肋。", "tension": "甲的张力。",
        },
        "乙": {
            "id": "乙", "role": "对手", "description": "乙是对手。",
            "voice": "句长中位10–16字；口头禅「乙的口气」；禁「依我看」。",
            "syntax_ban": "禁止一次说超过四句。",
            "want_deep": "乙想捂住旧账。", "believes_wrong": "乙信错了事。",
            "weakness_bait": "乙的软肋。", "tension": "乙的张力。",
        },
    }


def _ctx():
    return {"parts": [
        {"label": "章纲卡（写手指令）", "text": "# 卡\n本场写甲乙对账。"},
        {"label": "出场人物声纹", "text": "甲：短句；乙：长句。"},
        {"label": "文风指纹", "text": "市井白描。"},
        {"label": "风格范式与正面样本", "text": "短段，动作带戏。"},
        {"label": "口径表（硬约束）", "text": "不许出现系统、面板。"},
    ]}


def _scene(idx: int, present: list[str], max_turns=6, **extra):
    return {
        "id": f"s{idx}", "title": f"第{idx}场", "location": "值房", "time": "辰时",
        "present": present, "goal": f"第{idx}场目标", "conflict": "挡路",
        "turn": "转折", "result": "落点", "max_turns": max_turns,
        "props": [], "must_hit": [], "must_not_say": [], "private_notes": {},
        **extra,
    }


def _plan(scenes):
    return {"pov": "甲", "scenes": scenes}


def _turns(plan):
    return [s["max_turns"] for s in plan["scenes"]]


def _kinds(plan):
    return [w["kind"] for w in plan.get("plan_warnings") or []]


# ---------------------------------------------------------------- 每场 clamp

def test_turns_2_clamped_to_4_with_p2_warning():
    """max_turns=2（多人场）→ clamp 到 4，plan_warnings 记 P2「拆场·回合过少」（列场次与原值）。"""
    from server.services import scene_sim_service as S

    raw = _plan([
        _scene(1, ["甲", "乙"], 6), _scene(2, ["甲", "乙"], 2),
        _scene(3, ["甲", "乙"], 6), _scene(4, ["甲", "乙"], 5),
        _scene(5, ["甲", "乙"], 5),
    ])
    plan = S._normalize_plan(raw, _chars(), 1)
    assert _turns(plan) == [6, 4, 6, 5, 5]
    assert sum(_turns(plan)) == 26  # 已 ≥24，不触发全章补回合
    warns = plan["plan_warnings"]
    assert len(warns) == 1
    w = warns[0]
    assert w["level"] == "P2" and w["kind"] == "拆场·回合过少" and w["type"] == "scene_floor"
    assert w["scene"] == 2 and w["original"] == 2 and w["clamped"] == 4
    assert "第2场" in w["detail"] and "原值 2" in w["detail"] and "夹紧到 4" in w["detail"]
    assert S.PLAN_TURNS_WARN_KIND == "拆场·回合过少" and S.SCENE_TURNS_MIN == 4


def test_turns_6_and_8_unchanged_no_warning():
    """=6 / =8 合法回合不误伤：不改值、不告警（全章 ≥24 时）。"""
    from server.services import scene_sim_service as S

    raw = _plan([
        _scene(1, ["甲", "乙"], 6), _scene(2, ["甲", "乙"], 8), _scene(3, ["甲", "乙"], 6),
        _scene(4, ["甲", "乙"], 4),
    ])
    plan = S._normalize_plan(raw, _chars(), 1)
    assert _turns(plan) == [6, 8, 6, 4]
    assert sum(_turns(plan)) == 24
    assert plan["plan_warnings"] == []


def test_turns_above_8_still_capped():
    """上限 8 不变：>8 仍夹到 8；不产生「回合过少」告警。"""
    from server.services import scene_sim_service as S

    raw = _plan([
        _scene(1, ["甲", "乙"], 12), _scene(2, ["甲", "乙"], 6), _scene(3, ["甲", "乙"], 6),
        _scene(4, ["甲", "乙"], 6),
    ])
    plan = S._normalize_plan(raw, _chars(), 1)
    assert _turns(plan)[0] == 8
    assert sum(_turns(plan)) == 26
    assert plan["plan_warnings"] == []


def test_normal_plan_untouched_and_no_warnings():
    """正常 plan（每场 4–8、全章 ≥24）原样不动、plan_warnings 为空。"""
    from server.services import scene_sim_service as S

    raw = _plan([
        _scene(1, ["甲", "乙"], 6), _scene(2, ["甲"], 4),
        _scene(3, ["甲", "乙"], 8), _scene(4, ["甲", "乙"], 6),
    ])
    plan = S._normalize_plan(raw, _chars(), 1)
    assert _turns(plan) == [6, 4, 8, 6]
    assert sum(_turns(plan)) == 24
    assert plan["plan_warnings"] == []


def test_zero_or_missing_turns_fallback_to_4():
    """max_turns=0 / 缺失 / 非数字 → 兜底 4（全章其余场景已 ≥24 时不触发补回合）。"""
    from server.services import scene_sim_service as S

    raw = _plan([
        _scene(1, ["甲", "乙"], 8), _scene(2, ["甲", "乙"], 8), _scene(3, ["甲", "乙"], 8),
        _scene(4, ["甲", "乙"], 8),
        {"id": "s5", "present": ["甲", "乙"], "goal": "缺字段", "max_turns": 0},
        {"id": "s6", "present": ["甲", "乙"], "goal": "缺字段2"},
    ])
    plan = S._normalize_plan(raw, _chars(), 1)
    assert _turns(plan) == [8, 8, 8, 8, 4, 4]
    # 0/缺失不是「写小了」而是缺省兜底：不记 scene_floor 告警；合计 40 ≥24 也无 chapter_floor
    assert plan["plan_warnings"] == []


# ---------------------------------------------------------------- 单人场不再封顶 2

def test_aa_shape_plan_solo_scenes_clamped_and_chapter_topped_up():
    """AA 同构 plan（6/2/2/2/2，后 4 场单人）→ 6/4/4/4/4=22 → 全章补 2 给多人场 → 8/4/4/4/4=24。"""
    from server.services import scene_sim_service as S

    raw = _plan([
        _scene(1, ["甲", "乙"], 6),
        _scene(2, ["甲"], 2),
        _scene(3, ["甲"], 2),
        _scene(4, ["甲"], 2),
        _scene(5, ["甲"], 2),
    ])
    plan = S._normalize_plan(raw, _chars(), 1)
    # 旧规则单人场被 min(·,2) 封顶；阶段AH 起单人场同样下限 4
    assert _turns(plan) == [8, 4, 4, 4, 4]
    assert sum(_turns(plan)) == 24
    warns = plan["plan_warnings"]
    floors = [w for w in warns if w["kind"] == "拆场·回合过少" and w["type"] == "scene_floor"]
    assert [(w["scene"], w["original"], w["clamped"]) for w in floors] == [
        (2, 2, 4), (3, 2, 4), (4, 2, 4), (5, 2, 4),
    ]
    chaps = [w for w in warns if w["kind"] == "拆场·回合过少" and w["type"] == "chapter_floor"]
    assert len(chaps) == 1
    c = chaps[0]
    assert c["level"] == "P2" and c["total_before"] == 22 and c["total_after"] == 24
    assert c["changes"] == [{"scene": 1, "original": 6, "clamped": 8}]
    assert "第1场 6→8" in c["detail"] and "原值 6" in c["detail"] and "22" in c["detail"]


def test_chapter_floor_tops_up_round_robin_to_24():
    """全章 4 场 ×4 =16 <24 → 确定性补 8 回合：多人场优先、回合少优先、靠前优先，补到 6/6/6/6。"""
    from server.services import scene_sim_service as S

    raw = _plan([_scene(i, ["甲", "乙"], 4) for i in (1, 2, 3, 4)])
    plan = S._normalize_plan(raw, _chars(), 1)
    assert _turns(plan) == [6, 6, 6, 6]
    assert sum(_turns(plan)) == 24
    warns = plan["plan_warnings"]
    assert len(warns) == 1 and warns[0]["type"] == "chapter_floor"
    assert warns[0]["total_before"] == 16 and warns[0]["total_after"] == 24
    assert all(w["kind"] == "拆场·回合过少" and w["level"] == "P2" for w in warns)


def test_chapter_topup_never_exceeds_cap_8():
    """2 场 ×8（已到上限）合计 16 <24：不越上限 8，补不动就停（不报错）。"""
    from server.services import scene_sim_service as S

    plan = S._normalize_plan(_plan([_scene(1, ["甲", "乙"], 8), _scene(2, ["甲"], 8)]), _chars(), 1)
    assert _turns(plan) == [8, 8]
    assert plan["plan_warnings"] == []  # 没有可补的场次 → 不产生假告警


def test_normalize_is_idempotent_and_keeps_warnings():
    """二次归一化（run_scene_sim L1382）不重复夹紧、不丢 plan_warnings、不重复追加。"""
    from server.services import scene_sim_service as S

    raw = _plan([_scene(1, ["甲", "乙"], 6)] + [_scene(i, ["甲"], 2) for i in (2, 3, 4, 5)])
    once = S._normalize_plan(raw, _chars(), 1)
    twice = S._normalize_plan(json.loads(json.dumps(once, ensure_ascii=False)), _chars(), 1)
    assert _turns(twice) == _turns(once) == [8, 4, 4, 4, 4]
    assert twice["plan_warnings"] == once["plan_warnings"]
    assert len(twice["plan_warnings"]) == 5
    assert sum(s["max_turns"] for s in twice["scenes"]) == 24


# ---------------------------------------------------------------- 接线：run_scene_sim 落盘 + 回传

def test_run_scene_sim_uses_clamped_turns_and_exposes_plan_warnings(tmp_path: Path):
    """run_scene_sim：拆场回合按新下限跑满（24 回合）、plan.json 落盘 plan_warnings、sim_meta 回传。"""
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False), encoding="utf-8",
    )
    raw = _plan([_scene(1, ["甲", "乙"], 6)] + [_scene(i, ["甲"], 2) for i in (2, 3, 4, 5)])
    prompts: list[str] = []

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt or "叙述规划" in prompt:
            return {"ok": True, "text": "甲把账册推过去。", "model": "fake"}
        prompts.append(prompt)
        return {"ok": True, "text": json.dumps({
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "", "emotion": "平",
            "advances_goal": True, "secret_leak": False,
            "pass": False, "scene_done": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=raw, chat_fn=fake_chat, save=True)
    assert r["ok"] is True
    # 回合数：8+4+4+4+4 = 24，跑满（fake 没给 scene_done）
    assert r["scene_sim"]["turn_count"] == 24
    assert [len(sc["events"]) for sc in r["scenes"]] == [8, 4, 4, 4, 4]
    # plan.json 落盘（文件即真源）
    pdoc = json.loads((root / "drafts" / "scene_第01章_plan.json").read_text(encoding="utf-8"))
    assert [s["max_turns"] for s in pdoc["scenes"]] == [8, 4, 4, 4, 4]
    kinds = [(w["kind"], w["type"]) for w in pdoc["plan_warnings"]]
    assert kinds.count(("拆场·回合过少", "scene_floor")) == 4
    assert kinds.count(("拆场·回合过少", "chapter_floor")) == 1
    # sim_meta 回传同一条审计
    assert r["scene_sim"]["plan_warnings"] == pdoc["plan_warnings"]
    # 角色回合 prompt 收到的是夹紧后的上限（第 x / 4、x / 8 回合）
    assert any(" / 8 回合" in p for p in prompts)
    assert any(" / 4 回合" in p for p in prompts)
    assert not any(" / 2 回合" in p for p in prompts)


# ---------------------------------------------------------------- prompt v7

def test_scene_plan_prompt_v7_has_turns_floor_and_examples():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    p = get_prompt("scene_plan")
    assert p.version == "7"
    for token in ("至少 4 回合", "全章合计 ≥24 回合", "单人场也不许低于 4 回合",
                  "不要让一场只有 1–2 回合就结束", "反例", "正例", "6/6/6/6"):
        assert token in p.body, token
    # 旧口径「每场 max_turns 5–8」已撤（否则模型仍可能以为 2 回合也可）
    assert "每场 `max_turns` 5–8" not in p.body