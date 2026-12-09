"""场景模拟的最小闭环测试：不调真实模型，用 fake chat 验证编排/切片/落盘。"""
from __future__ import annotations

import json
from pathlib import Path


def _chars():
    return {
        "甲": {
            "id": "甲", "role": "主角",
            "description": "甲是主角。",
            "voice": "句长中位4–9字；口头禅「甲的口头禅」；禁「您」。",
            "syntax_ban": "禁止连续三句陈述。",
            "want_deep": "甲真正想要的东西。",
            "believes_wrong": "甲信错的事。",
            "weakness_bait": "甲的软肋。",
            "tension": "甲的张力。",
        },
        "乙": {
            "id": "乙", "role": "对手",
            "description": "乙是对手。",
            "voice": "句长中位10–16字；口头禅「乙的口头禅」；禁「依我看」。",
            "syntax_ban": "禁止一次说超过四句。",
            "want_deep": "乙真正想要的东西。",
            "believes_wrong": "乙信错的事。",
            "weakness_bait": "乙的软肋。",
            "tension": "乙的张力。",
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


def test_observe_does_not_leak_other_private():
    from server.services import scene_sim_service as S

    chars = _chars()
    scene = {
        "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
        "present": ["甲", "乙"], "goal": "甲逼乙认账", "max_turns": 4,
        "private_notes": {"甲": "甲的秘密", "乙": "乙的秘密"},
        "public_facts": ["欠三斗"], "must_not_say": ["暗记满十道"],
    }
    state = S.SceneState(scene=scene, characters=chars, pov="甲")
    obs = state.observe("甲")
    text = json.dumps(obs, ensure_ascii=False)
    assert "甲的秘密" in text
    assert "乙的秘密" not in text
    assert "乙信错的事" not in text


def test_director_prefers_target_reaction():
    from server.services import scene_sim_service as S

    scene = {
        "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
        "present": ["甲", "乙"], "goal": "甲逼乙认账", "max_turns": 4,
    }
    state = S.SceneState(scene=scene, characters=_chars(), pov="甲")
    state.apply({"actor": "甲", "line": "页数错了。", "action": "推账册", "target": "乙"})
    state.turns_by_actor = {"甲": 1, "乙": 1}
    assert S.pick_next_actor(state) == "乙"


def test_voice_check_rejects_other_catchphrase_and_banned():
    from server.services import scene_sim_service as S

    chars = _chars()
    assert S.validate_turn_voice("甲", "乙的口头禅", chars, ["甲", "乙"])
    assert S.validate_turn_voice("甲", "您说呢", chars, ["甲", "乙"])
    assert not S.validate_turn_voice("甲", "甲的口头禅", chars, ["甲", "乙"])


def test_voice_check_allows_multi_sentence_turn_but_rejects_long_sentence():
    from server.services import scene_sim_service as S

    chars = _chars()
    # 一个回合允许多个短句；不能拿整段总长去卡单句。
    assert not S.validate_turn_voice(
        "甲", "页数错了。第九页夹纸。谁塞的？", chars, ["甲", "乙"],
    )
    assert S.validate_turn_voice(
        "甲", "这一句话故意写得非常非常长真的就已经远远超过单句上限了。", chars, ["甲", "乙"],
    )


def test_hanzi_count_only_counts_chinese():
    from server.services import scene_sim_service as S

    assert S._hanzi_count("甲a乙，丙！") == 3
    assert S._dialogue_hanzi("甲说：“乙丙。”丁说：“戊。”") == 3


def test_numbers_text_uses_facts_and_forbidden():
    from server.services import scene_sim_service as S

    txt = S._numbers_text({
        "facts": [{"key": "三斗折银", "value": "二钱一分", "aliases": ["三斗折"]}],
        "forbidden": ["一钱二", "四两七"],
    })
    assert "二钱一分" in txt
    assert "一钱二" in txt


def test_plan_rejects_unknown_cast():
    from server.services import scene_sim_service as S

    bad = {
        "pov": "甲", "scenes": [{
            "id": "s1", "location": "值房", "time": "辰时",
            "present": ["甲", "丙"], "goal": "对账", "max_turns": 4,
        }],
    }
    try:
        S._normalize_plan(bad, _chars(), 1)
    except S.SceneSimError as e:
        assert "丙" in str(e)
    else:
        raise AssertionError("未知角色应被拒绝")


def test_run_scene_sim_persists_and_composes(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False),
        encoding="utf-8",
    )
    plan = {
        "pov": "甲",
        "scenes": [{
            "id": "s1", "title": "对账", "location": "户房值房", "time": "辰时",
            "present": ["甲", "乙"], "goal": "甲逼乙认账",
            "conflict": "乙不认", "turn": "甲把账册推过去", "result": "乙松口",
            "max_turns": 2,
            "private_notes": {"甲": "甲知道纸上有字"},
        }],
        "public_facts": ["欠三斗"],
        "must_not_say": ["朱字是谁写的"],
    }

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt:
            return {"ok": True, "text": "甲把账册推过去。\n\n乙看了一眼。", "model": "fake"}
        return {"ok": True, "text": json.dumps({
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "不认", "emotion": "防备",
            "advances_goal": True, "secret_leak": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=plan, chat_fn=fake_chat, save=True)
    assert r["ok"] is True
    assert r["text"].startswith("甲把账册")
    assert r["scene_sim"]["scene_count"] == 1
    assert r["scene_sim"]["turn_count"] == 2
    assert (root / "drafts" / "scene_第01章_plan.json").is_file()
    assert (root / "drafts" / "scene_第01章_events.json").is_file()
    events = json.loads((root / "drafts" / "scene_第01章_events.json").read_text(encoding="utf-8"))
    assert events["event_count"] == 2
    assert events["scenes"][0]["events"][0]["line"] == "嗯。"
