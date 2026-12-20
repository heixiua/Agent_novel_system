"""阶段AE 单测：节点级重试（run_node_with_retry）+ 5 类定点纠偏 + node_runs 重试审计。

全部离线：不调真实 WorkBuddy / 模型，gen 都用 fake 函数或 fake chat。
模块级不 import lib.* / server.*，只在函数内 import（AGENTS.md 测试规矩）。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

BAD_JSON_CORE = "书名是《三斗恤粮》，主角叫周砚，故事讲的是……（不是 JSON）"


def _core_ok():
    return {
        "title": "三斗恤粮",
        "logline": "小吏周砚被逼到绝境，靠一本旧账翻身。",
        "themes": ["公道", "活命"],
        "setting": "青阳县仓城，灾年。",
        "protagonist": {"name": "周砚", "identity": "仓吏", "want": "查清旧账", "flaw": "怕事", "voice": "短句"},
    }


def test_run_node_with_retry_only_retries_target_with_correction():
    """core 第一次 JSON 不合法 → 只重调本节点一次，correction 带前 200 字+字段清单。"""
    from server.services.book_bootstrap_service import _core_correction
    from server.services.node_runner import run_node_with_retry

    calls: list[tuple[int, str]] = []
    seen_correction: list[str] = []
    retries: list[dict] = []

    def gen(attempt, correction):
        calls.append((attempt, correction))
        if attempt == 1:
            return BAD_JSON_CORE
        seen_correction.append(correction)
        return json.dumps(_core_ok(), ensure_ascii=False)

    def validate(raw):
        from server.services import llm_service
        obj = llm_service.parse_json_loose(raw)
        if not isinstance(obj, dict):
            raise ValueError("核心卡不是 JSON 对象")
        return obj

    out, attempts = run_node_with_retry(
        "core", gen, validate,
        max_retries=2,
        correction_fn=lambda e, raw, a: _core_correction(e, raw or ""),
        on_retry=retries.append,
    )
    assert out["title"] == "三斗恤粮"
    assert attempts == 2
    assert [c[0] for c in calls] == [1, 2], "只重跑 core 节点，第一次失败一次重试"
    assert calls[0][1] == "", "首次无 correction"
    corr = seen_correction[0]
    assert "上次输出前 200 字：" in corr
    assert "必须输出合法 JSON" in corr
    assert "title" in corr and "logline" in corr and "themes" in corr
    assert len(retries) == 1
    assert retries[0]["node"] == "core" and retries[0]["attempt"] == 1
    assert "不是 JSON" in retries[0]["error"]


def test_run_node_with_retry_exhausts_and_raises():
    """重试用尽才抛原异常；尝试次数 = 1+max_retries，每次失败都记 on_retry。"""
    from server.services.node_runner import run_node_with_retry

    calls: list[int] = []
    retries: list[dict] = []

    def gen(attempt, correction):
        calls.append(attempt)
        return "还是坏的"

    def validate(raw):
        raise ValueError("字段不全")

    try:
        run_node_with_retry("world", gen, validate, max_retries=2, on_retry=retries.append)
    except ValueError as e:
        assert "字段不全" in str(e)
    else:
        raise AssertionError("耗尽重试必须 raise")
    assert calls == [1, 2, 3]
    assert [r["attempt"] for r in retries] == [1, 2, 3]


def test_run_node_with_retry_cancel_stops_immediately():
    """取消命中立即抛，不再重试。"""
    from server.services.node_runner import run_node_with_retry

    calls: list[int] = []

    def gen(attempt, correction):
        calls.append(attempt)
        return "x"

    try:
        run_node_with_retry("world", gen, lambda raw: (_ for _ in ()).throw(ValueError("坏")),
                            max_retries=2, cancel_check=lambda: True)
    except RuntimeError as e:
        assert "取消" in str(e)
    else:
        raise AssertionError("取消必须抛 RuntimeError")
    assert calls == []


def test_cast_correction_lists_fields():
    """角色卡 JSON 不合法纠偏：前 200 字 + 必须合法 JSON + characters/chapter_seed 字段。"""
    from server.services.book_bootstrap_service import _cast_correction

    raw = "{'characters': [不是合法 JSON"
    corr = _cast_correction(ValueError("角色卡不是合法 JSON"), raw)
    assert "上次输出前 200 字：" in corr
    assert "必须输出合法 JSON" in corr
    assert "characters" in corr and "chapter_seed" in corr
    # characters 缺失分支（非 JSON 错）：不误报成 JSON 不合法
    corr2 = _cast_correction(ValueError("角色卡缺少 characters（必须是非空数组）"), raw)
    assert "characters 必须是固定 7 个角色的非空数组" in corr2
    assert "chapter_seed" in corr2


def test_name_typo_correction_lists_roster_and_fix():
    """卷纲骨架人名错字：列角色表人名 + 你写的 X 不在其中 + 改成逐字一致的最近名。"""
    from server.services.book_bootstrap_service import _name_typo_correction

    core = {
        "protagonist": {"name": "陈九斤"},
        "characters": [{"name": n} for n in ("陈九斤", "钱有进", "老黄", "阿珍", "肥仔", "罗坚", "马钩子")],
    }
    issues = [{
        "code": "name_typo", "severity": "P2",
        "message": "人名疑似错字：章钩子 → 马钩子",
        "detail": {"found": "章钩子", "expected": "马钩子"},
    }]
    corr = _name_typo_correction(issues, core)
    assert "角色表人名：" in corr
    for n in ("陈九斤", "钱有进", "老黄", "阿珍", "肥仔", "罗坚", "马钩子"):
        assert n in corr
    assert "你写的「章钩子」不在其中" in corr
    assert "改成逐字一致的最近名「马钩子」" in corr


def test_world_missing_arc_correction_has_sample():
    """世界观缺 arc_md：列缺失字段名/块名 + 卷弧格式示例 + 上次输出前 200 字。"""
    from server.services.book_bootstrap_service import _world_correction

    corr = _world_correction(ValueError("模型输出缺字段：arc_md"), "<<<世界观设定>>>\n某城……")
    assert "模型输出缺字段：arc_md" in corr
    assert "<<<卷弧>>>" in corr
    assert "卷弧格式示例" in corr
    assert "### 弧1：" in corr and "### 弧2：" in corr
    assert "上次输出前 200 字：<<<世界观设定>>>" in corr


def test_voice_turn_correction_and_generate_turn_retry():
    """声纹串味（用了别人口头禅）：只重跑该回合 + 定点 correction + retry_log 记一条。"""
    from server.services import scene_sim_service as S

    chars = {
        "陈九斤": {
            "id": "陈九斤", "role": "主角", "description": "账房先生。",
            "voice": "句长中位4–9字；口头禅「按价算」；禁「您」。",
            "syntax_ban": "禁止连续三句陈述。", "want_deep": "把账算清",
            "believes_wrong": "忍一忍就过去了", "weakness_bait": "旧账",
            "tension": "算账与保命",
        },
        "陆小满": {
            "id": "陆小满", "role": "帮手", "description": "伙计。",
            "voice": "句长中位4–9字；口头禅「老板」；禁「依我看」。",
            "syntax_ban": "禁止一次说超过四句。", "want_deep": "多拿工钱",
            "believes_wrong": "跟着九斤有肉吃", "weakness_bait": "工钱",
            "tension": "算计",
        },
    }
    scene = {
        "present": ["陈九斤", "陆小满"], "goal": "对账", "conflict": "对账",
        "props": [], "must_hit": [], "must_not_say": [],
        "private_notes": {}, "max_turns": 5,
    }
    state = S.SceneState(scene, chars, "陈九斤")
    replies = [
        json.dumps({"action": "敲算盘", "line": "老板，这笔账不对。", "target": "陆小满",
                    "intent": "试探", "subtext": "", "emotion": "平",
                    "advances_goal": True, "secret_leak": False}, ensure_ascii=False),
        json.dumps({"action": "合上账", "line": "按价算。", "target": "",
                    "intent": "收住", "subtext": "", "emotion": "平",
                    "advances_goal": True, "secret_leak": False}, ensure_ascii=False),
    ]
    prompts: list[str] = []

    def fake_chat(role, messages, **kw):
        prompts.append(messages[-1]["content"])
        return {"ok": True, "text": replies.pop(0), "model": "fake"}

    retry_log: list[dict] = []
    turn = S.generate_turn(state, "陈九斤", 3, chat_fn=fake_chat, retry_log=retry_log)
    assert turn["line"] == "按价算。"
    assert len(prompts) == 2, "第一次声纹不合格，只重跑本回合一次"
    assert "上一次输出被退回的原因" in prompts[1]
    assert "陈九斤 的口头禅是「按价算」，你写了「老板」（属于陆小满的口头禅「老板」）" in prompts[1]
    assert len(retry_log) == 1
    rec = retry_log[0]
    assert rec["node"] == "draft" and rec["attempt"] == 1
    assert rec["stage"].startswith("turn:陈九斤#3")
    assert "口头禅是「按价算」" in rec["correction"]


def test_build_scene_plan_retries_unknown_present_with_fix():
    """拆场在场人越界（郑丰收不在角色表）：只重跑拆场一步，correction 列角色表+present+你写的 Z。"""
    from server.services import scene_sim_service as S

    chars = {
        "陈四海": {"id": "陈四海", "role": "主角", "description": "主角。", "voice": "口头禅「一是一」。"},
        "陈九斤": {"id": "陈九斤", "role": "配角", "description": "配角。", "voice": "口头禅「按价算」。"},
    }
    bad_plan = {
        "pov": "陈四海",
        "scenes": [{
            "id": "s1", "title": "分家", "location": "堂屋", "time": "辰时",
            "present": ["陈四海", "郑丰收"], "goal": "谈分家", "max_turns": 4,
        }],
    }
    good_plan = {
        "pov": "陈四海",
        "scenes": [{
            "id": "s1", "title": "分家", "location": "堂屋", "time": "辰时",
            "present": ["陈四海", "陈九斤"], "goal": "谈分家", "max_turns": 4,
        }],
    }
    replies = [json.dumps(bad_plan, ensure_ascii=False), json.dumps(good_plan, ensure_ascii=False)]
    prompts: list[str] = []

    def fake_chat(role, messages, **kw):
        prompts.append(messages[-1]["content"])
        return {"ok": True, "text": replies.pop(0), "model": "fake"}

    retry_log: list[dict] = []
    plan = S.build_scene_plan(
        {"parts": [{"label": "章纲卡（写手指令）", "text": "# 卡\n堂屋分家。"}]},
        1, chars, chat_fn=fake_chat, retry_log=retry_log,
    )
    assert plan["pov"] == "陈四海"
    assert plan["scenes"][0]["present"] == ["陈四海", "陈九斤"]
    assert len(prompts) == 2, "拆场只重跑一次"
    assert "第 1 场在场人物不在角色表" in prompts[1]
    assert "角色表只有这些名字：陈四海、陈九斤" in prompts[1]
    assert "['陈四海', '郑丰收']" in prompts[1]
    assert "你写的 郑丰收 不在角色表" in prompts[1]
    assert len(retry_log) == 1
    assert retry_log[0]["node"] == "draft" and retry_log[0]["stage"] == "scene_plan"
    assert retry_log[0]["attempt"] == 1


def test_suspense_foreshadow_card_corrections_key_content():
    """悬念/伏笔/章纲卡 三类 correction 各自带硬要求。"""
    from server.services.book_bootstrap_service import (
        _card_correction, _foreshadow_correction, _suspense_correction,
    )

    c1 = _suspense_correction(ValueError("缺块"), "前文")
    assert "<<<信息表>>>" in c1 and "7 列" in c1 and "上次输出前 200 字：前文" in c1
    c2 = _foreshadow_correction(ValueError("use 不足"), "前文")
    assert "use 至少 2 处" in c2 and "reader_feel" in c2 and "discipline" in c2
    c3 = _card_correction(ValueError("章纲卡没有返回合法 JSON"), "not json")
    assert "上次输出前 200 字：not json" in c3
    assert "chapter_title" in c3 and "chapter_card_md" in c3 and "chapter_cast" in c3
    c4 = _card_correction(ValueError("章纲卡缺节：本章必发生的 3 件事"), "{}")
    assert "本章必发生的 3 件事" in c4 and "章末钩子" in c4


def test_note_retry_truncates_and_keeps_fields():
    """NodeRunner.note_retry：截断 error 500 / correction 1000，保留 node/stage/attempt。"""
    from server.services.node_runner import NodeRunner

    runner = NodeRunner(
        book_id="b1", hooks=SimpleNamespace(task_id="t1"), qc_model="m",
        chat=lambda *a, **k: {"ok": True, "text": "{}"}, get_prompt=lambda pid: None,
    )
    runner.note_retry({"node": "world", "stage": "volume_outline.skeleton", "attempt": 2,
                       "error": "错" * 800, "correction": "正" * 1500})
    assert len(runner.retry_log) == 1
    rec = runner.retry_log[0]
    assert rec["node"] == "world" and rec["stage"] == "volume_outline.skeleton"
    assert rec["attempt"] == 2
    assert len(rec["error"]) == 500 and len(rec["correction"]) == 1000


def test_persist_node_retries_writes_audit_rows():
    """persist_node_retries：写 node_runs 行（node:retry / reason=node_retry / attempt / error 带 stage）。"""
    async def _run():
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from lib.db import Base
        from lib import models  # noqa: F401
        from lib.models import NodeRun, Task
        from server.services import node_runner as nr

        eng = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(eng, expire_on_commit=False)
        async with factory() as s:
            s.add(Task(id="task-ae", kind="book_bootstrap", book_id="b1", payload="{}"))
            await s.commit()
            rows = await nr.persist_node_retries(s, "task-ae", [
                {"node": "world", "stage": "volume_outline.skeleton", "attempt": 2,
                 "error": "骨架一致性机检不通过", "correction": "角色表人名：…"},
                {"node": "draft", "stage": "turn:陈九斤#7", "attempt": 1,
                 "error": "用了陆小满的口头禅「老板」", "correction": "陈九斤 的口头禅是「按价算」"},
            ], book_id="b1")
            await s.commit()
            all_rows = (await s.execute(select(NodeRun).where(NodeRun.task_id == "task-ae"))).scalars().all()
            out = [(r.node_id, r.kind, r.agent, r.status, r.reason, r.attempt, r.error, r.summary) for r in all_rows]
        await eng.dispose()
        return rows, out

    rows, out = asyncio.run(_run())
    assert len(rows) == 2
    assert len(out) == 2
    w, d = out
    assert w[0] == "world:retry" and w[3] == "skipped" and w[4] == "node_retry" and w[5] == 2
    assert w[6] == "[volume_outline.skeleton] 骨架一致性机检不通过"
    assert w[7] == "角色表人名：…"
    assert w[1] == "agent"  # 取模板 spec 的 kind
    assert d[0] == "draft:retry" and d[5] == 1 and "[turn:陈九斤#7]" in d[6]


def test_world_arc_heading_check_and_correction():
    """真跑新增失败类 arc_missing：弧标题不合 `### 弧N：弧名（第X–Y章）` 前置到 world 节点校验并给格式示例。"""
    from server.services.book_bootstrap_service import _check_world_arc_heads, _world_correction

    # 坏范式：漏章界 / 用「第一弧」
    for bad in (
        "### 弧1：分家的代价\n- 弧内节拍：…",
        "## 第一弧：分家的代价（第1–14章）",
        "### 弧1：分家的代价（第1章）",
    ):
        try:
            _check_world_arc_heads(bad)
        except ValueError as e:
            assert "未识别到卷弧弧界" in str(e)
        else:
            raise AssertionError(f"应判不合法：{bad!r}")
    # 好范式（同 book_consistency 口径）：至少一条合法弧界
    _check_world_arc_heads("### 弧1：分家的代价（第1–14章）\n### 弧2：还债（第15–28章）")
    _check_world_arc_heads("### 弧 2: 还债 (第15-28章)")

    corr = _world_correction(ValueError("未识别到卷弧弧界（要求 `### 弧N：弧名（第X–Y章）`）"),
                             "<<<卷弧>>>\n### 弧1：分家\n")
    assert "### 弧N：弧名（第X–Y章）" in corr
    assert "卷弧格式示例" in corr and "### 弧1：弧名（第1–14章）" in corr
    assert "上次输出前 200 字：" in corr


def test_node_retry_limit_single_source():
    """重试上限单一来源：settings.bootstrap_node_retries 默认 2，node_retry_limit 同步跟。"""
    from lib.config import settings
    from server.services.node_runner import node_retry_limit

    assert settings.bootstrap_node_retries == 2
    assert node_retry_limit() == 2