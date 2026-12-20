"""特征测试：记录 scene_sim_service 公开入口的当前行为（拆包前基线）。

只断言当前真实返回结构 / 落盘文件集合 / 调用副作用，不修行为。
若某条断言看起来像历史问题，只标注「疑似历史行为待确认」，不顺手改。
"""
from __future__ import annotations

import json
from pathlib import Path


def _chars():
    return {"characters": [
        {
            "id": "甲", "role": "主角", "description": "主角。",
            "voice": "句长中位4–9字；禁「您」。", "syntax_ban": "",
        },
        {
            "id": "乙", "role": "对手", "description": "对手。",
            "voice": "句长中位10–16字。", "syntax_ban": "",
        },
    ]}


def _make_book(tmp_path: Path) -> Path:
    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps(_chars(), ensure_ascii=False), encoding="utf-8",
    )
    card = root / "outlines" / "02_章纲卡"
    card.mkdir(parents=True)
    (card / "第01章.md").write_text("# 卡\n值房对账。", encoding="utf-8")
    return root


def _plan():
    return {"pov": "甲", "scenes": [{
        "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
        "present": ["甲", "乙"], "goal": "甲逼乙认账", "result": "乙认账", "max_turns": 2,
    }]}


def _ctx():
    return {"parts": [
        {"label": "章纲卡", "text": "值房对账。"},
        {"label": "文风", "text": "白描。"},
    ]}


def _fake_chat(role, messages, **kw):
    p = messages[-1]["content"]
    if "叙述者 / 合成器" in p:
        return {"ok": True, "text": "甲把账推过去。“你认不认？”甲问。", "model": "fake",
                "tier_used": "t1", "prompt_tokens": 10, "completion_tokens": 20}
    return {"ok": True, "text": json.dumps({
        "action": "点头", "line": "我认。", "target": "", "intent": "稳住", "subtext": "",
        "emotion": "平", "advances_goal": True, "secret_leak": False,
        "pass": False, "scene_done": False,
    }, ensure_ascii=False), "model": "fake"}


def test_run_scene_sim_return_contract_and_written_files(tmp_path: Path):
    """run_scene_sim（save=True）返回键、scene_sim 元数据、落盘文件集合与对白保底文本。"""
    from server.services import scene_sim_service as S

    root = _make_book(tmp_path)
    r = S.run_scene_sim(_ctx(), root, 1, plan=_plan(), chat_fn=_fake_chat, save=True)

    assert set(r.keys()) == {
        "ok", "text", "dialogue_shortfall", "dialogue_floor_warning", "model", "tier",
        "prompt_tokens", "completion_tokens", "scene_sim", "plan", "scenes",
    }
    assert r["ok"] is True
    assert r["model"] == "fake" and r["tier"] == "t1"
    assert r["prompt_tokens"] == 10 and r["completion_tokens"] == 20
    # 阶段Q（方案3）：对白不足只报差额告警，不再代码级插句改正文
    assert r["dialogue_shortfall"] == 896
    assert r["dialogue_floor_warning"] and "未自动补句" in r["dialogue_floor_warning"]
    assert r["text"] == "甲把账推过去。“你认不认？”甲问。"
    assert "低声接了一句" not in r["text"]
    # 阶段AH：_plan() 的 max_turns=2 被夹紧到 4，再因单场全章下限补到上限 8 回合；
    # scene_sim 新增 plan_warnings（P2「拆场·回合过少」：scene_floor + chapter_floor 两条审计）。
    assert r["scene_sim"] == {
        "source": "provided",
        "plan_path": "drafts/scene_第01章_plan.json",
        "events_path": "drafts/scene_第01章_events.json",
        "run_memory_path": "drafts/scene_第01章_memory.json",
        "scene_count": 1,
        "turn_count": 8,
        "must_not_say_checked": 8,
        "must_not_say_hits": 0,
        "must_not_say_rewrites": 0,
        "pov": "甲",
        "plan_presence_issues": [],
        "plan_warnings": [
            {"level": "P2", "kind": "拆场·回合过少", "type": "scene_floor", "scene": 1,
             "original": 2, "clamped": 4,
             "detail": "第1场 max_turns=2 过少（< 4），已夹紧到 4（原值 2）"},
            {"level": "P2", "kind": "拆场·回合过少", "type": "chapter_floor",
             "total_before": 4, "total_after": 8,
             "changes": [{"scene": 1, "original": 4, "clamped": 8}],
             "detail": "全章 max_turns 合计 4 < 下限 24，已补到 8：第1场 4→8（原值 4）"},
        ],
        # 阶段X：跨章记忆 / 关系变化回写 / 张力告警（首章无上一章记忆、无关系变化）
        "prev_memory_chapter": 0,
        "relationship_changes": [],
        "tension_warnings": [],
    }
    assert len(r["scenes"]) == 1 and len(r["scenes"][0]["events"]) == 8

    files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    assert {
        "canon/待确认实体.json",
        "canon/数值总账.json",
        "canon/时间线.json",
        "canon/本章档案/第01章.json",
        "drafts/scene_第01章_events.json",
        "drafts/scene_第01章_memory.json",
        "drafts/scene_第01章_plan.json",
    } <= files

    plan_doc = json.loads((root / "drafts" / "scene_第01章_plan.json").read_text(encoding="utf-8"))
    assert plan_doc["source"] == "provided"
    assert plan_doc["card_sig"] and plan_doc["created_at"]
    events_doc = json.loads((root / "drafts" / "scene_第01章_events.json").read_text(encoding="utf-8"))
    assert events_doc["scene_count"] == 1 and events_doc["event_count"] == 8
    assert events_doc["must_not_say_checked"] == 8
    memory_doc = json.loads((root / "drafts" / "scene_第01章_memory.json").read_text(encoding="utf-8"))
    assert memory_doc["chapter"] == 1 and memory_doc["pov"] == "甲"


def test_run_scene_sim_save_false_skips_scene_draft_files(tmp_path: Path):
    """run_scene_sim（save=False）不写 drafts/scene_*；其它副作用照旧。"""
    from server.services import scene_sim_service as S

    root = _make_book(tmp_path)
    r = S.run_scene_sim(_ctx(), root, 1, plan=_plan(), chat_fn=_fake_chat, save=False)
    assert r["ok"] is True
    assert not (root / "drafts").exists()


def test_run_scene_sim_calls_chapter_archive_save(tmp_path: Path, monkeypatch):
    """run_scene_sim 完成时调用 chapter_archive.save_chapter_archive(root, chapter)。"""
    from server.services import chapter_archive
    from server.services import scene_sim_service as S

    root = _make_book(tmp_path)
    calls = []

    def fake_archive(book_root, chapter):
        calls.append((book_root, chapter))
        return {"ok": True, "beats": 1, "characters": 2}

    monkeypatch.setattr(chapter_archive, "save_chapter_archive", fake_archive)
    r = S.run_scene_sim(_ctx(), root, 1, plan=_plan(), chat_fn=_fake_chat, save=False)
    assert r["ok"] is True
    assert calls == [(root, 1)]


def test_build_scene_plan_normalizes_minimal_llm_output():
    """build_scene_plan：最小合法 JSON 经 _normalize_plan 归一化后的字段结构。"""
    from server.services import scene_sim_service as S

    chars = {c["id"]: c for c in _chars()["characters"]}

    def fake_chat(role, messages, **kw):
        return {"ok": True, "text": json.dumps({
            "scenes": [{
                "present": ["甲", "乙"],
                "goal": "甲逼乙认账",
                "private_notes": {"甲": "甲的心事", "外人": "应被剔除"},
                "must_not_say": ["吞抚恤差价"],
            }],
        }, ensure_ascii=False), "model": "fake"}

    plan = S.build_scene_plan(_ctx(), 1, chars, chat_fn=fake_chat,
                              numbers={"facts": [{"key": "欠款", "value": "三斗"}]})
    # 阶段AH：plan 多一个 plan_warnings（P2 审计）；缺失 max_turns 兜底 4，
    # 单场章节再被全章下限 24 补到上限 8（多场章节的兜底 4 见 test_ah_turns_floor.py）。
    assert set(plan.keys()) == {"chapter", "pov", "scenes", "public_facts", "must_not_say", "plan_warnings"}
    assert plan["chapter"] == 1 and plan["pov"] == "甲"
    sc = plan["scenes"][0]
    assert set(sc.keys()) == {
        "id", "title", "location", "time", "present", "goal", "conflict", "turn",
        "result", "max_turns", "props", "must_hit", "must_not_say", "private_notes",
    }
    assert sc["id"] == "s1" and sc["title"] == "第1场"
    assert sc["location"] == "（未写地点）" and sc["time"] == "（未写时间）"
    assert sc["max_turns"] == 8
    assert [w["type"] for w in plan["plan_warnings"]] == ["chapter_floor"]
    assert sc["private_notes"] == {"甲": "甲的心事"}
    assert sc["must_not_say"] == ["吞抚恤差价"]


def test_bootstrap_character_memory_writes_memory_files(tmp_path: Path):
    """bootstrap_character_memory：写 memory/<角色>.json，said/promised/secret 恒为空。"""
    from server.services import scene_sim_service as S

    root = _make_book(tmp_path)
    (root / "chapters").mkdir(parents=True)
    (root / "chapters" / "第01章.md").write_text(
        "甲在值房对账，乙认了欠三斗。", encoding="utf-8",
    )

    def fake_chat(role, messages, **kw):
        return {"ok": True, "text": json.dumps({
            "characters": {
                "甲": {"knows": ["乙欠三斗"], "saw": [" value"], "heard": [], "told_by": [], "unresolved": ["尾款未清"]},
                "乙": {"knows": ["欠三斗"], "saw": [], "heard": [], "told_by": [], "unresolved": []},
            },
        }, ensure_ascii=False), "model": "fake"}

    out = S.bootstrap_character_memory(root, chapter=1, chat_fn=fake_chat)
    assert out["ok"] is True and out["characters"] == 2
    assert set(out["paths"]) == {"memory/甲.json", "memory/乙.json"}
    a = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    row = a["chapters"][0]
    assert row["chapter"] == 1 and row["knows"] == ["乙欠三斗"]
    assert row["unresolved"] == ["尾款未清"]
    assert row["said"] == [] and row["promised"] == [] and row["secret"] == []
    assert a["source"] == "chapters/第01章.md"