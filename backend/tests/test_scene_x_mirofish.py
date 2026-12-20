"""阶段X · MiroFish 架构优化：跨章记忆继承 + 关系变化回写 + RoundEngine 张力驱动（纯单测，不调真模型）。"""
from __future__ import annotations

import json
from pathlib import Path


def _chars():
    return {
        "甲": {
            "id": "甲", "role": "主角", "description": "甲是主角。",
            "voice": "句长中位4–9字；口头禅「甲的口头禅」；禁「您」。",
            "syntax_ban": "禁止连续三句陈述。",
            "want_deep": "甲真正想要的东西。", "believes_wrong": "甲信错的事。",
            "weakness_bait": "甲的软肋。", "tension": "甲的张力。",
        },
        "乙": {
            "id": "乙", "role": "对手", "description": "乙是对手。",
            "voice": "句长中位10–16字；口头禅「乙的口头禅」；禁「依我看」。",
            "syntax_ban": "禁止一次说超过四句。",
            "want_deep": "乙真正想要的东西。", "believes_wrong": "乙信错的事。",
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


def _write_chars(root: Path) -> None:
    (root / "canon").mkdir(parents=True, exist_ok=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False),
        encoding="utf-8", newline="\n",
    )


def _plan(present=None, max_turns=1, result="甲乙把账对完"):
    return {
        "pov": "甲",
        "scenes": [{
            "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
            "present": present or ["甲", "乙"], "goal": "甲逼乙认账",
            "conflict": "乙不认", "turn": "甲把账册推过去", "result": result,
            "max_turns": max_turns,
        }],
        "must_not_say": ["那笔抚恤被谁吞了"],
    }


def _fake_chat(prompts: list[str], reply: dict | None = None):
    """记录角色回合 prompt；合成器/叙述规划返回纯文本（让规划降级为空 beats）。"""
    def fake(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt or "叙述规划" in prompt:
            return {"ok": True, "text": "甲把账册推过去。", "model": "fake"}
        prompts.append(prompt)
        return {"ok": True, "text": json.dumps(reply or {
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "不认", "emotion": "防备",
            "advances_goal": True, "secret_leak": False,
        }, ensure_ascii=False), "model": "fake"}
    return fake


# ---------------------------------------------------------------------------
# X1 跨章记忆继承
# ---------------------------------------------------------------------------

def test_prev_memory_first_chapter_and_missing_return_empty(tmp_path: Path):
    from server.services.scene_memory_cross_chapter import load_prev_chapter_memory

    root = tmp_path / "book"
    (root / "drafts").mkdir(parents=True)
    assert load_prev_chapter_memory(root, 1) == {}
    assert load_prev_chapter_memory(root, 2) == {}
    # 坏 JSON 也不能崩
    (root / "drafts" / "scene_第01章_memory.json").write_text("{坏", encoding="utf-8")
    assert load_prev_chapter_memory(root, 2) == {}


def test_prev_memory_loads_previous_chapter_by_character(tmp_path: Path):
    from server.services.scene_memory_cross_chapter import load_prev_chapter_memory

    root = tmp_path / "book"
    (root / "drafts").mkdir(parents=True)
    doc = {
        "chapter": 1, "pov": "甲",
        "scenes": [
            {"index": 1, "characters": {
                "甲": {"knows": ["账册缺了一页"], "said": ["三天为限"], "unresolved": []},
                "乙": {"knows": ["钥匙压在米缸底下"]},
            }},
            {"index": 2, "characters": {
                "甲": {"knows": ["账册缺了一页", "师爷在试探他"]},
            }},
        ],
    }
    (root / "drafts" / "scene_第01章_memory.json").write_text(
        json.dumps(doc, ensure_ascii=False), encoding="utf-8", newline="\n",
    )
    prev = load_prev_chapter_memory(root, 2)
    assert prev["chapter"] == 1
    assert "账册缺了一页" in prev["characters"]["甲"]["knows"]
    assert prev["characters"]["甲"]["knows"].count("账册缺了一页") == 1
    assert "师爷在试探他" in prev["characters"]["甲"]["knows"]
    assert "钥匙压在米缸底下" in prev["characters"]["乙"]["knows"]


def test_merge_only_present_characters_and_truncates(tmp_path: Path):
    from server.services.scene_memory_cross_chapter import merge_into_context

    prev = {
        "chapter": 1,
        "characters": {
            "甲": {"knows": [f"甲知道{i}" for i in range(1, 8)], "said": [f"甲说过{i}" for i in range(1, 4)]},
            "乙": {"knows": ["乙的秘密：钥匙在米缸"], "said": []},
        },
    }
    out = merge_into_context(prev, None, ["甲"], max_items=3)
    assert list(out.keys()) == ["甲"]
    assert "乙" not in out["甲"] and "米缸" not in out["甲"], "不在场/别人的记忆不能进甲"
    body = out["甲"]
    # 每角色最多 N 条（按条目计：knows + said 合计 ≤ 3）
    items = [x for x in body.splitlines() if x.startswith("- ")]
    assert sum(len(line.split("：", 1)[1].split("；")) for line in items) <= 3
    assert "甲知道1" in body
    # 默认 N 取配置（默认 8）
    out_default = merge_into_context(prev, None, ["甲"])
    items2 = [x for x in out_default["甲"].splitlines() if x.startswith("- ")]
    assert sum(len(line.split("：", 1)[1].split("；")) for line in items2) <= 8
    # present 为空 → 空字典
    assert merge_into_context(prev, None, []) == {}


def test_merge_withheld_wins_over_memory():
    from server.services.scene_memory_cross_chapter import merge_into_context

    prev = {
        "chapter": 1,
        "characters": {
            "甲": {"knows": ["账册缺页的来处是师爷动的手", "欠三斗"]},
        },
    }
    out = merge_into_context(prev, None, ["甲"], must_not_say=["账册缺页的来处"])
    assert "账册缺页" not in out["甲"]
    assert "欠三斗" in out["甲"]


def test_merge_includes_chapter_run_memory_for_present_only():
    from server.services.scene_memory_cross_chapter import merge_into_context
    from server.services.scene_sim.memory import ChapterRunMemory

    rm = ChapterRunMemory(chapter=2, pov="甲")
    rm.add_scene({"title": "第一场", "present": ["甲", "乙"]}, [
        {"actor": "乙", "action": "把借条推过来", "line": "三天为限。", "target": "甲", "visibility": "public"},
    ])
    prev = {"chapter": 1, "characters": {"甲": {"knows": ["上一章的旧账"]}}}
    out = merge_into_context(prev, rm, ["甲"])
    assert "上一章的旧账" in out["甲"]
    assert "本章已经发生" in out["甲"]
    assert "三天为限" in out["甲"]
    assert "乙" not in out


def test_run_scene_sim_chapter2_inherits_chapter1_memory(tmp_path: Path):
    """第 2 章的角色 prompt 必须拿到第 1 章自己的 knows；且各拿各的、不串人。"""
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    _write_chars(root)
    (root / "drafts").mkdir(parents=True, exist_ok=True)
    (root / "drafts" / "scene_第01章_memory.json").write_text(json.dumps({
        "chapter": 1, "pov": "甲",
        "scenes": [{"index": 1, "characters": {
            "甲": {"knows": ["甲上一章知道账册缺页"]},
            "乙": {"knows": ["乙上一章藏了钥匙"]},
        }}],
    }, ensure_ascii=False), encoding="utf-8", newline="\n")
    prompts: list[str] = []
    r = S.run_scene_sim(_ctx(), root, 2, plan=_plan(max_turns=2), chat_fn=_fake_chat(prompts), save=False)
    assert r["ok"] is True
    assert r["scene_sim"]["prev_memory_chapter"] == 1
    a_p = [p for p in prompts if "你是**甲**" in p]
    b_p = [p for p in prompts if "你是**乙**" in p]
    assert a_p and b_p
    assert all("甲上一章知道账册缺页" in p for p in a_p)
    assert all("乙上一章藏了钥匙" not in p for p in a_p)
    assert all("乙上一章藏了钥匙" in p for p in b_p)
    assert all("甲上一章知道账册缺页" not in p for p in b_p)


def test_run_scene_sim_chapter1_without_prev_memory_does_not_crash(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    _write_chars(root)
    prompts: list[str] = []
    r = S.run_scene_sim(_ctx(), root, 1, plan=_plan(max_turns=1), chat_fn=_fake_chat(prompts), save=False)
    assert r["ok"] is True
    assert r["scene_sim"]["prev_memory_chapter"] == 0
    assert all("上一章（第" not in p for p in prompts)


# ---------------------------------------------------------------------------
# X2 关系变化回写
# ---------------------------------------------------------------------------

def _rel_scenes():
    return [{
        "index": 1, "present": ["甲", "乙"],
        "must_not_say": ["账册缺页的来处"],
        "events": [
            {"seq": 1, "actor": "甲", "target": "乙", "action": "替乙挡住门口的人", "line": "",
             "intent": "护住乙", "visibility": "public"},
            {"seq": 2, "actor": "乙", "target": "甲", "action": "拿玉牌往桌上一拍，逼甲认账", "line": "",
             "intent": "压住甲", "visibility": "public"},
            {"seq": 3, "actor": "甲", "target": "乙", "action": "点头答应三天内交数", "line": "",
             "intent": "先稳住", "visibility": "public"},
            {"seq": 4, "actor": "乙", "target": "甲", "action": "低声提起账册缺页的来处", "line": "",
             "intent": "试探", "visibility": "public"},
            {"seq": 5, "actor": "甲", "target": "乙", "action": "把纸悄悄塞进袖子", "line": "",
             "intent": "备忘", "visibility": "private", "perceived_by": ["甲"]},
        ],
    }]


def test_relationship_changes_write_and_idempotent(tmp_path: Path):
    from server.services.scene_relationship_state import (
        load_relationship_state, write_relationship_changes,
    )

    root = tmp_path / "book"
    out = write_relationship_changes(root, 2, _rel_scenes(), save=True)
    assert out["ok"] is True
    assert out["total"] == 3, out
    p = root / "canon" / "relationship_state.json"
    assert p.is_file()
    st = load_relationship_state(root)
    assert len(st["relations"]) == 3
    by_seq = {r["seq"]: r for r in st["relations"]}
    assert by_seq[1]["type"] == "信任" and by_seq[1]["delta"] == 1 and by_seq[1]["from"] == "甲"
    assert by_seq[2]["type"] == "畏惧" and by_seq[2]["to"] == "甲"
    assert by_seq[3]["type"] == "承诺" and by_seq[3]["from"] == "甲"
    for r in st["relations"]:
        assert {"from", "to", "type", "delta", "chapter", "note"} <= set(r)
        assert r["chapter"] == 2
    # 扣留项不抽取（seq 4 命中 must_not_say）；private 事件不抽取（seq 5）
    assert 4 not in by_seq and 5 not in by_seq
    # 同章重跑幂等
    write_relationship_changes(root, 2, _rel_scenes(), save=True)
    st2 = load_relationship_state(root)
    assert len(st2["relations"]) == 3
    # 另一章追加，不覆盖旧章
    write_relationship_changes(root, 3, [{**s, "index": 2} for s in _rel_scenes()], save=True)
    st3 = load_relationship_state(root)
    assert len(st3["relations"]) == 6


def test_state_relations_only_injected_for_present_and_withheld(tmp_path: Path):
    from server.services.scene_relationship_state import state_relations_for_scene, state_relations_text

    state = {"relations": [
        {"from": "甲", "to": "乙", "type": "畏惧", "delta": 1, "chapter": 1, "note": "拿账册压人"},
        {"from": "甲", "to": "丙", "type": "信任", "delta": 1, "chapter": 1, "note": "丙替甲挡门"},
        {"from": "乙", "to": "甲", "type": "畏惧", "delta": 1, "chapter": 2, "note": "账册缺页的来处"},
    ]}
    rows = state_relations_for_scene(state, ["甲", "乙"])
    assert len(rows) == 2
    assert all("丙" not in json.dumps(r, ensure_ascii=False) for r in rows)
    txt = state_relations_text(state, ["甲", "乙"])
    assert "近章" not in txt and "甲 —畏惧(+1)→ 乙" in txt
    assert "丙" not in txt
    # must_not_say 优先：note 命中扣留项的动态关系不注入
    txt2 = state_relations_text(state, ["甲", "乙"], must_not_say=["账册缺页的来处"])
    assert "账册缺页的来处" not in txt2
    assert "拿账册压人" in txt2


def test_run_scene_sim_injects_dynamic_relations_and_writes_back(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    _write_chars(root)
    (root / "canon" / "relationship_state.json").write_text(json.dumps({"relations": [
        {"from": "甲", "to": "乙", "type": "畏惧", "delta": 1, "chapter": 1, "note": "上一章拿账册压过乙"},
    ]}, ensure_ascii=False), encoding="utf-8", newline="\n")
    prompts: list[str] = []
    reply = {
        "action": "乙拿玉牌往桌上一拍，逼甲认账", "line": "", "target": "甲",
        "intent": "逼甲认下", "subtext": "", "emotion": "冷", "advances_goal": True, "secret_leak": False,
    }
    r = S.run_scene_sim(_ctx(), root, 2, plan=_plan(max_turns=1), chat_fn=_fake_chat(prompts, reply), save=True)
    assert r["ok"] is True
    char_prompts = [p for p in prompts if "你是**" in p and "叙述者" not in p]
    assert char_prompts
    assert any("上一章拿账册压过乙" in p and "近章关系变化" in p for p in char_prompts), "静态+动态关系都要注入"
    # 写回
    state = json.loads((root / "canon" / "relationship_state.json").read_text(encoding="utf-8"))
    ch2 = [x for x in state["relations"] if x["chapter"] == 2]
    # 阶段AH：单场 plan 的 max_turns=1 被夹紧到 4（全章下限补到 8 回合），
    # 同一句假台词每个回合都触发一次「畏惧」抽取，故按条数 ≥1 且来源一致断言（不再钉死 1 条）。
    assert len(ch2) >= 1 and all(
        x["type"] == "畏惧" and x["from"] == "乙" and x["to"] == "甲" for x in ch2
    ), ch2
    events = json.loads((root / "drafts" / "scene_第02章_events.json").read_text(encoding="utf-8"))
    assert events["relationship_changes"] and events["relationship_changes"][0]["chapter"] == 2


# ---------------------------------------------------------------------------
# X3 RoundEngine 张力驱动
# ---------------------------------------------------------------------------

def test_four_pass_reasons_render_different_text():
    from server.services.scene_sim.tension import silence_text

    texts = {r: silence_text(r) for r in ("fear", "avoid", "contempt", "unknown")}
    assert len(set(texts.values())) == 4
    assert texts["fear"] == "把话咽回去"
    assert texts["avoid"] == "低头拨手里的东西，没应"
    assert texts["contempt"] == "嗤了一声，没接"
    assert texts["unknown"] == "沉默，没接话"
    # 旧事件无 pass_reason → 回退原文
    assert silence_text(None) == "沉默，没接话"
    assert silence_text("") == "沉默，没接话"
    assert silence_text("legacy") == "沉默，没接话"


def test_infer_and_normalize_pass_reason():
    from server.services.scene_sim.tension import infer_pass_reason, normalize_pass_reason

    assert infer_pass_reason("心里发怵", "") == "fear"
    assert infer_pass_reason("", "不敢接这话") == "fear"
    assert infer_pass_reason("绷着", "低头装作没听见") == "avoid"
    assert infer_pass_reason("", "懒得理这种话") == "contempt"
    assert infer_pass_reason("", "不屑") == "contempt"
    assert infer_pass_reason("平", "无") == "unknown"
    # 模型显式给合法值就采信；非法值走推断
    assert normalize_pass_reason("contempt", "怕", "不敢") == "contempt"
    assert normalize_pass_reason("bogus", "怕", "不敢") == "fear"
    assert normalize_pass_reason(None, "", "躲开话头") == "avoid"


def test_events_text_renders_silence_reasons_and_legacy_fallback():
    from server.services import scene_sim_service as S

    chars = _chars()
    scene = {"present": ["甲", "乙"], "title": "对账", "location": "值房", "time": "辰时", "goal": "对账"}
    st = S.SceneState(scene, chars, "甲")
    for reason in ("fear", "avoid", "contempt", "unknown"):
        st.apply({"actor": "甲", "pass": True, "pass_reason": reason})
    # 旧 events 没有 pass_reason 字段
    st.events.append({"seq": len(st.events) + 1, "actor": "乙", "kind": "silence",
                      "line": "", "action": "", "target": "", "visibility": "public", "perceived_by": ["甲", "乙"]})
    txt = S._events_text([st])
    assert "把话咽回去" in txt
    assert "低头拨手里的东西，没应" in txt
    assert "嗤了一声，没接" in txt
    assert "沉默，没接话" in txt
    obs = S._observation_text(st, "甲")
    assert "把话咽回去" in obs and "嗤了一声，没接" in obs
    # 非沉默回合不写 pass_reason
    ev = st.apply({"actor": "甲", "action": "点头", "line": "嗯。", "pass": False})
    assert "pass_reason" not in ev


def test_normalize_turn_sets_pass_reason_only_when_pass():
    from server.services.scene_sim_service import _normalize_turn

    t = _normalize_turn({"pass": True, "emotion": "发怵", "subtext": "不敢说"}, "甲", ["甲", "乙"])
    assert t["pass_reason"] == "fear"
    t2 = _normalize_turn({"pass": False, "action": "点头", "line": "嗯", "emotion": "发怵"}, "甲", ["甲", "乙"])
    assert t2["pass_reason"] == ""


def test_contempt_streak_warns_director_without_changing_plot():
    from server.services import scene_sim_service as S

    scene = {"title": "逼问", "location": "值房", "time": "辰时", "present": ["甲", "乙"],
             "goal": "甲逼乙认账", "result": "乙认账", "max_turns": 3}
    progress_notes: list[str] = []

    def fake_chat(role, messages, **kw):
        return {"ok": True, "text": json.dumps({
            "pass": True, "action": "", "line": "", "target": "",
            "intent": "不理", "subtext": "不屑，懒得跟他废话", "emotion": "不屑",
        }, ensure_ascii=False), "model": "fake"}

    st = S.simulate_scene(scene, _chars(), "甲", chat_fn=fake_chat,
                          progress=lambda i, note: progress_notes.append(note))
    assert st.tension_warnings, "连续 2 次 contempt 沉默应触发张力告警"
    assert "换人逼问" in st.tension_warnings[0]
    assert any("张力告警" in n for n in progress_notes)
    # 不自动改剧情：全部回合照常跑完（max_turns 兜底），没有 scene_done
    assert len(st.events) == 3
    assert all(e.get("kind") == "silence" and e.get("pass_reason") == "contempt" for e in st.events)


def test_no_warning_when_contempt_not_consecutive_or_not_contempt():
    from server.services import scene_sim_service as S

    scene = {"title": "逼问", "location": "值房", "time": "辰时", "present": ["甲", "乙"],
             "goal": "甲逼乙认账", "result": "乙认账", "max_turns": 3}
    seq = iter([
        {"pass": True, "subtext": "不屑", "emotion": "冷"},   # contempt
        {"pass": True, "subtext": "不敢接", "emotion": "发怵"},  # fear → 打断连续
        {"pass": True, "subtext": "不屑", "emotion": "冷"},   # contempt
    ])

    def fake_chat(role, messages, **kw):
        d = next(seq)
        return {"ok": True, "text": json.dumps({**d, "action": "", "line": "", "target": ""},
                                               ensure_ascii=False), "model": "fake"}

    st = S.simulate_scene(scene, _chars(), "甲", chat_fn=fake_chat)
    assert st.tension_warnings == []
    assert [e.get("pass_reason") for e in st.events] == ["contempt", "fear", "contempt"]