# -*- coding: utf-8 -*-
"""阶段AI · 极简结构测底实验（structure=minimal 可切换模式）单测。

覆盖：
- 默认 full 链路零改动（prompt 选择 / 校验 / 归一化输出 / payload 不带 minimal）
- 章纲卡 minimal：「1 件事」标题 + 第 5 节逐字规则前置句（缺 → 报错 / correction）
- 拆场 minimal：固定 1 场、在场 ≤2 人（违反 → SceneSimError + 节点重试 correction）、
  max_turns 6–8 不触发全章 24 回合补回合
- run_scene_sim / build_scene_plan / ensure_chapter_card 接线

全离线（fake chat），不调真模型。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace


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
        "丙": {
            "id": "丙", "role": "配角", "description": "丙是配角。",
            "voice": "句长中位6–12字；口头禅「丙的口气」；禁「说实话」。",
            "syntax_ban": "禁止连说三句。",
            "want_deep": "丙想站队。", "believes_wrong": "丙信了谣言。",
            "weakness_bait": "丙的软肋。", "tension": "丙的张力。",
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


def _card_minimal(anchor: bool = True, first_heading: str = "## 一、本章必发生的 1 件事"):
    head5 = ("本章要在前 500 字内正面撞出一条规则。甲说话短，手上快，先拍单子再报价。"
             if anchor else "甲说话短，手上快，先拍单子再报价。")
    return (
        "# 章纲卡 · 第01章《试》\n\n"
        f"{first_heading}\n"
        "1. 甲把催缴单拍在桌上，当场试出「三遍」规则，逼乙认下欠条。（来源：第1卷章位表）\n\n"
        "## 二、必须扣留（信息边界）\n"
        "- 甲还不知道幕后是谁。\n\n"
        "## 三、章末钩子\n"
        "他听见下一遍报出来的名字，是自己的。\n\n"
        "## 四、视角与 POV 不知道什么\n"
        "- POV：甲\n- POV 本章不知道：1. 幕后是谁。\n\n"
        "## 五、给写手的口气与拍感\n"
        f"{head5}\n"
    )


def _card_full():
    return _card_minimal(first_heading="## 一、本章必发生的 3 件事")


# ---------------------------------------------------------------- 默认 full 零改动

def test_default_structure_is_full_and_zero_change():
    """阶段AQ 后默认 production；显式 full 仍与 AH 逐字一致（full 保留为可选实验）。"""
    from server.prompting.registry import get_prompt, reload_prompts
    from server.services import scene_sim_service as S
    from server.services.book_bootstrap_content import _CARD_REQUIRED, _normalize_card, card_required
    from server.services.structure_mode import allowed_structure, is_minimal, normalize_structure

    reload_prompts()
    # 阶段AS：缺失/空/未知一律回落默认 onebrain（单脑直出）；显式 full/minimal/production 保留
    assert normalize_structure(None) == "onebrain"
    assert normalize_structure("") == "onebrain"
    assert normalize_structure("bogus") == "onebrain"
    assert normalize_structure("full") == "full"
    assert normalize_structure("onebrain") == "onebrain"
    assert normalize_structure("production") == "production"
    assert is_minimal("minimal") and not is_minimal("full") and not is_minimal(None)
    assert allowed_structure("") and allowed_structure("full") and allowed_structure("minimal") and allowed_structure("production")
    assert not allowed_structure("minmal")
    # full 仍用原 _CARD_REQUIRED（3 件事）；默认 prompt 版本不动
    assert card_required("full") == _CARD_REQUIRED and card_required(None) == _CARD_REQUIRED
    assert get_prompt("scene_plan").version == "7"
    assert get_prompt("chapter_bootstrap").version == "8"
    assert get_prompt("chapter_card_next").version == "12"
    # full 卡片校验：3 件事标题通过，且不要求「前 500 字」锚句
    pkg = _normalize_card({"chapter_card_md": _card_minimal(anchor=False, first_heading="## 一、本章必发生的 3 件事")},
                          {"protagonist": {"name": "甲"}})
    assert "## 一、本章必发生的 3 件事" in pkg["chapter_card_md"]
    # full 归一化输出键与 AH 一致：不含 structure 键；单场 6 回合仍会被全章补回合到 8
    plan = S._normalize_plan(_plan([_scene(1, ["甲", "乙"], 6)]), _chars(), 1)
    assert "structure" not in plan
    assert plan["scenes"][0]["max_turns"] == 8
    assert [w["type"] for w in plan["plan_warnings"]] == ["chapter_floor"]

    # 路由 payload 默认不带 minimal
    from server.routers.production import GenerateIn, _structure_for_payload
    from server.routers.books import OneClickIn
    from fastapi import HTTPException

    assert OneClickIn(name="书").structure == "onebrain"
    assert GenerateIn().structure == "onebrain"
    assert _structure_for_payload("full") == {"structure": "full"} and _structure_for_payload("") == {"structure": "onebrain"}
    assert _structure_for_payload("onebrain") == {"structure": "onebrain"}
    assert _structure_for_payload("production") == {"structure": "production"}
    assert _structure_for_payload("minimal") == {"structure": "minimal"}
    try:
        _structure_for_payload("minmal")
        assert False, "拼写错误应 400"
    except HTTPException as e:
        assert e.status_code == 400


# ---------------------------------------------------------------- 章纲卡 minimal

def test_minimal_card_requires_one_event_heading_and_rule_anchor():
    """minimal 卡片：必须是「1 件事」标题 + 第 5 节逐字含规则前置句；缺一不可。"""
    from server.services.book_bootstrap_content import _normalize_card

    core = {"protagonist": {"name": "甲"}}
    pkg = _normalize_card({"chapter_card_md": _card_minimal(), "chapter_title": "第1章 试"},
                          core, structure="minimal")
    assert "## 一、本章必发生的 1 件事" in pkg["chapter_card_md"]
    assert "本章要在前 500 字内正面撞出一条规则" in pkg["chapter_card_md"]

    # 写回 3 件事标题 → minimal 拒绝（缺「1 件事」）
    try:
        _normalize_card({"chapter_card_md": _card_full()}, core, structure="minimal")
        assert False, "minimal 不接受 3 件事标题"
    except ValueError as e:
        assert "本章必发生的 1 件事" in str(e)

    # 缺规则前置句 → minimal 拒绝并指明句子
    try:
        _normalize_card({"chapter_card_md": _card_minimal(anchor=False)}, core, structure="minimal")
        assert False, "minimal 必须含规则前置句"
    except ValueError as e:
        assert "前 500 字内正面撞出一条规则" in str(e)


def test_minimal_card_correction_and_consistency_extract():
    """card correction 按 minimal 口径给出 1 件事 + 锚句；一致性抽取能读 1 件事卡的第 1 条。"""
    from server.services.book_bootstrap_service import _card_correction
    from server.services.book_consistency import _chapter1_card_first_item
    from server.services.structure_mode import MINIMAL_RULE_ANCHOR

    corr_min = _card_correction(ValueError("章纲卡缺结构：## 一、本章必发生的 1 件事"), "{}", structure="minimal")
    assert "本章必发生的 1 件事" in corr_min and MINIMAL_RULE_ANCHOR in corr_min
    corr_full = _card_correction(ValueError("章纲卡缺结构：## 一、本章必发生的 3 件事"), "{}")
    assert "本章必发生的 3 件事" in corr_full and MINIMAL_RULE_ANCHOR not in corr_full
    first = _chapter1_card_first_item(_card_minimal())
    assert "催缴单" in first and "三遍" in first


# ---------------------------------------------------------------- 拆场 minimal 确定性约束

def test_minimal_plan_enforces_single_scene_and_two_present():
    """minimal：2 场 → SceneSimError（极简只许 1 场）；3 人 → SceneSimError（最多 2 人）；1 场 2 人通过。"""
    from server.services import scene_sim_service as S

    try:
        S._normalize_plan(_plan([_scene(1, ["甲", "乙"]), _scene(2, ["甲", "乙"])]), _chars(), 1, structure="minimal")
        assert False, "minimal 只许 1 场"
    except S.SceneSimError as e:
        assert "极简模式" in str(e) and "只许 1 场" in str(e)

    try:
        S._normalize_plan(_plan([_scene(1, ["甲", "乙", "丙"])]), _chars(), 1, structure="minimal")
        assert False, "minimal 在场最多 2 人"
    except S.SceneSimError as e:
        assert "极简模式" in str(e) and "最多 2 人" in str(e)

    plan = S._normalize_plan(_plan([_scene(1, ["甲", "乙"], 6)]), _chars(), 1, structure="minimal")
    assert plan["structure"] == "minimal"
    assert len(plan["scenes"]) == 1 and len(plan["scenes"][0]["present"]) == 2
    # 单场 6 回合：不触发全章 ≥24 补回合（AH 的 chapter_floor 对单场不适用），也不报假告警
    assert plan["scenes"][0]["max_turns"] == 6
    assert plan["plan_warnings"] == []
    # AH 每场下限 4 仍生效：minimal 写 2 → clamp 4 + P2
    p2 = S._normalize_plan(_plan([_scene(1, ["甲", "乙"], 2)]), _chars(), 1, structure="minimal")
    assert p2["scenes"][0]["max_turns"] == 4
    assert [w["type"] for w in p2["plan_warnings"]] == ["scene_floor"]
    # full 同输入（2 场）不受影响
    full = S._normalize_plan(_plan([_scene(1, ["甲", "乙"], 6), _scene(2, ["甲", "乙"], 6)]), _chars(), 1)
    assert len(full["scenes"]) == 2 and "structure" not in full


def test_minimal_prompts_contract():
    """三份 minimal prompt 已注册（v1），写清 1 件事/1 场/≤2 人/前 500 字撞规则/债务仅独白或催缴单。"""
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    b = get_prompt("chapter_bootstrap_minimal")
    n = get_prompt("chapter_card_next_minimal")
    s = get_prompt("scene_plan_minimal")
    assert b.version == n.version == s.version == "1"
    for p in (b, n):
        assert "## 一、本章必发生的 1 件事" in p.body
        assert "## 一、本章必发生的 3 件事" not in p.body
        assert "本章要在前 500 字内正面撞出一条规则" in p.body
        assert "只允许一句内心独白或一张催缴单" in p.body
        assert "不允许演一场讨债戏" in p.body
        assert "最多 2 个在场人物" in p.body
        assert "3–6 场" not in p.body and "3–6 个" not in p.body
    assert "只拆 1 场" in s.body and "最多 2 人" in s.body and "6–8 回合" in s.body
    assert "前 500 字内正面撞出" in s.body
    assert "不允许演一场讨债戏" in s.body and "3–6 场" not in s.body


def test_plan_prompt_selects_minimal_only_when_requested():
    """_plan_prompt：默认 scene_plan（3–6 场口径），minimal 走 scene_plan_minimal（1 场口径）。"""
    from server.services import scene_sim_service as S

    full = S._plan_prompt(_ctx(), 1, _chars(), "")
    mini = S._plan_prompt(_ctx(), 1, _chars(), "", structure="minimal")
    assert "极简结构" not in full
    assert "极简结构" in mini and "极简结构硬约束" in mini and "只拆 1 场" in mini
    assert "本场写甲乙对账" in mini


def test_build_scene_plan_minimal_retries_on_two_scenes_then_passes():
    """拆场节点重试：minimal 下第 1 次回 2 场 → 校验拦截 → correction 带极简口径 → 第 2 次 1 场通过。"""
    from server.services import scene_sim_service as S

    prompts: list[str] = []
    plan_mini = _plan([_scene(1, ["甲", "乙"], 7, title="单场对质", goal="逼乙认账")])
    plan_two = _plan([_scene(1, ["甲", "乙"], 6), _scene(2, ["甲", "乙"], 6)])

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        prompts.append(prompt)
        body = plan_two if len(prompts) == 1 else plan_mini
        return {"ok": True, "text": json.dumps(body, ensure_ascii=False), "model": "fake"}

    retry_log: list[dict] = []
    plan = S.build_scene_plan(_ctx(), 1, _chars(), chat_fn=fake_chat, retry_log=retry_log,
                              structure="minimal")
    assert len(prompts) == 2
    assert "极简结构" in prompts[0] and "只拆 1 场" in prompts[0]
    assert "极简模式" in prompts[1] and "structure=minimal：scenes 数组只能有 1 场" in prompts[1]
    assert len(plan["scenes"]) == 1 and plan["structure"] == "minimal"
    assert plan["scenes"][0]["max_turns"] == 7
    assert retry_log and retry_log[0]["stage"] == "scene_plan"


def test_build_scene_plan_minimal_three_present_correction():
    """present=3 → 节点重试 correction 指明「最多 2 人」；第 2 次 2 人通过。"""
    from server.services import scene_sim_service as S

    prompts: list[str] = []
    bad = _plan([_scene(1, ["甲", "乙", "丙"], 6)])
    good = _plan([_scene(1, ["甲", "乙"], 6)])

    def fake_chat(role, messages, **kw):
        prompts.append(messages[-1]["content"])
        body = bad if len(prompts) == 1 else good
        return {"ok": True, "text": json.dumps(body, ensure_ascii=False), "model": "fake"}

    plan = S.build_scene_plan(_ctx(), 1, _chars(), chat_fn=fake_chat, structure="minimal")
    assert len(prompts) == 2
    assert "structure=minimal：每场 present 最多 2 人" in prompts[1]
    assert plan["scenes"][0]["present"] == ["甲", "乙"]


# ---------------------------------------------------------------- 接线：run_scene_sim / ensure_chapter_card

def test_run_scene_sim_minimal_writes_structure_and_six_turns(tmp_path: Path):
    """run_scene_sim(minimal)：单场 6 回合跑满、plan.json 带 structure=minimal、sim_meta 回传。"""
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False), encoding="utf-8",
    )
    raw = _plan([_scene(1, ["甲", "乙"], 6, title="单场对质")])

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt or "叙述规划" in prompt:
            return {"ok": True, "text": "甲把账册推过去。", "model": "fake"}
        return {"ok": True, "text": json.dumps({
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "", "emotion": "平",
            "advances_goal": True, "secret_leak": False,
            "pass": False, "scene_done": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=raw, chat_fn=fake_chat, save=True, structure="minimal")
    assert r["ok"] is True
    assert r["scene_sim"]["turn_count"] == 6
    assert r["scene_sim"]["structure"] == "minimal"
    assert [len(sc["events"]) for sc in r["scenes"]] == [6]
    pdoc = json.loads((root / "drafts" / "scene_第01章_plan.json").read_text(encoding="utf-8"))
    assert pdoc["structure"] == "minimal"
    assert len(pdoc["scenes"]) == 1 and [s["max_turns"] for s in pdoc["scenes"]] == [6]
    assert pdoc["plan_warnings"] == []


def test_ensure_chapter_card_minimal_uses_minimal_prompt_and_card(tmp_path: Path, monkeypatch):
    """card:next(minimal)：用 chapter_card_next_minimal prompt，落盘卡是「1 件事」+ 锚句。"""
    from server.services import chapter_card_service as C
    from server.services import llm_service

    root = tmp_path
    (root / "canon").mkdir()
    (root / "canon" / "口径表.md").write_text("硬规则：不得出现现代物品。", encoding="utf-8")
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": [{"id": "甲", "tier": "A", "role": "主角"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "01_大纲与规划" / "总纲_第1卷.md").write_text("卷纲：甲查旧账。", encoding="utf-8")
    (root / "chapters").mkdir()
    (root / "chapters" / "第01章.md").write_text("甲走进值房。", encoding="utf-8")

    prompts: list[str] = []
    raw = {
        "chapter_title": "第2章 单场对质",
        "chapter_card_md": _card_minimal().replace("第01章", "第02章").replace("第 1 卷卷纲章位表", "第2章位"),
        "chapter_cast": [{"name": "甲", "level": "A", "purpose": "主角"}],
        "foreshadows": [{"content": "催缴单", "type": "through_object", "planted_chapter": 2,
                         "planned_recover_chapter": 5}],
    }

    def fake_chat(role, messages, **kw):
        prompts.append(messages[-1]["content"])
        return {"ok": True, "text": json.dumps(raw, ensure_ascii=False), "model": "fake"}

    async def _value(v):
        return v

    monkeypatch.setattr(llm_service, "_chat", fake_chat)
    monkeypatch.setattr(llm_service, "resolve_model_for_role", lambda *a, **k: _value("fake"))
    monkeypatch.setattr(llm_service, "resolve_temperature_for_role", lambda *a, **k: _value(0.4))

    class Hooks:
        def cancelled(self):
            return False

        def progress(self, *a, **k):
            return None

        def checkpoint(self, *a, **k):
            return None

    book = SimpleNamespace(content_root=str(root), owner_id="u1", name="测试书", genre="都市异能", style="冷硬")
    out = asyncio.run(C.ensure_chapter_card(book, 2, "单场对质", Hooks(), structure="minimal"))
    assert out["ok"], out.get("error")
    assert out["generated"] is True
    assert len(prompts) == 1
    assert "极简结构" in prompts[0] and "## 一、本章必发生的 1 件事" in prompts[0]
    assert "## 一、本章必发生的 3 件事" not in prompts[0]
    saved = (root / "outlines" / "02_章纲卡" / "第02章.md").read_text(encoding="utf-8")
    assert "## 一、本章必发生的 1 件事" in saved
    assert "本章要在前 500 字内正面撞出一条规则" in saved