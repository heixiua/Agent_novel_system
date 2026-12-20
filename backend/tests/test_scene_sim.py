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
    state = S.SceneState(
        scene=scene, characters=chars, pov="甲",
        memories={"甲": {"chapters": [{"chapter": 1, "knows": ["甲记得的旧事"]}]}},
    )
    obs = state.observe("甲")
    text = json.dumps(obs, ensure_ascii=False)
    assert "甲的秘密" in text
    assert "甲记得的旧事" in text
    assert "乙的秘密" not in text
    assert "乙信错的事" not in text
    # 公开事实是给读者/Composer 的，不能进角色切片
    assert "欠三斗" not in text


def test_private_event_is_not_visible_to_other_character():
    from server.services import scene_sim_service as S

    scene = {
        "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
        "present": ["甲", "乙"], "goal": "甲藏纸", "max_turns": 2,
    }
    state = S.SceneState(scene=scene, characters=_chars(), pov="甲")
    state.apply({
        "actor": "甲", "action": "把纸塞进袖口", "line": "", "target": "",
        "visibility": "private", "perceived_by": ["甲"],
    })
    assert "把纸塞进袖口" in json.dumps(state.observe("甲"), ensure_ascii=False)
    assert "把纸塞进袖口" not in json.dumps(state.observe("乙"), ensure_ascii=False)


def test_write_character_memory_from_events(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    events = {
        "pov": "甲",
        "chapter": 2,
        "scenes": [{
            "title": "茶摊", "present": ["甲", "乙"], "result": "甲拿到旧账",
            "private_notes": {"甲": "旧账在甲手里"},
            "events": [
                {"actor": "乙", "action": "把旧账推过来", "line": "你拿去看。", "target": "甲"},
                {"actor": "甲", "action": "收进袖子", "line": "我记下了。", "target": "乙"},
            ],
        }],
    }
    out = S.write_character_memory_from_events(root, 2, events)
    assert out["ok"] is True
    a = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    assert a["chapters"][0]["chapter"] == 2
    assert any("乙" in x and "旧账" in x for x in a["chapters"][0]["saw"])
    assert any("你拿去看" in x for x in a["chapters"][0]["heard"])
    assert any("对我说" in x for x in a["chapters"][0]["told_by"])
    assert a["chapters"][0]["secret"] == ["旧账在甲手里"]
    b = json.loads((root / "memory" / "乙.json").read_text(encoding="utf-8"))
    assert "甲的秘密" not in json.dumps(b, ensure_ascii=False)
    # 作者级 result 只给 POV；乙不能整句拿到“甲拿到旧账”
    assert not any("本场落点" in x for x in b["chapters"][0]["knows"])


def test_private_event_not_written_to_unperceived_character(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    events = {
        "pov": "甲",
        "chapter": 3,
        "scenes": [{
            "title": "值房", "present": ["甲", "乙"], "result": "甲藏纸",
            "events": [
                {"actor": "甲", "action": "把纸塞进袖口", "line": "", "target": "",
                 "visibility": "private", "perceived_by": ["甲"]},
            ],
        }],
    }
    S.write_character_memory_from_events(root, 3, events)
    a = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    b = json.loads((root / "memory" / "乙.json").read_text(encoding="utf-8"))
    assert any("塞进袖口" in x for x in a["chapters"][0]["knows"])
    assert not any("塞进袖口" in x for x in b["chapters"][0]["saw"])


def test_memory_keeps_chapters_sorted_and_replaces_same_number(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    for ch in (1, 2, 3, 4, 5, 6):
        S.write_character_memory_from_events(root, ch, {
            "pov": "甲", "chapter": ch,
            "scenes": [{"title": f"场{ch}", "present": ["甲"], "result": f"结果{ch}", "events": []}],
        })
    # 重新采纳第 1 章：不能把第 2 章挤掉、把旧第 1 章当成“最近”
    S.write_character_memory_from_events(root, 1, {
        "pov": "甲", "chapter": 1,
        "scenes": [{"title": "重写场1", "present": ["甲"], "result": "重写结果1", "events": []}],
    })
    a = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    assert [c["chapter"] for c in a["chapters"]] == [2, 3, 4, 5, 6]


def test_bootstrap_character_memory_from_canonical_chapter(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "chapters").mkdir()
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    chars = _chars()
    chars["甲"]["want_deep"] = "只有我知道账是假的"
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(chars.values())}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "chapters" / "第01章.md").write_text(
        "甲把账册推给乙。乙说：“你拿着。”甲收进袖子。", encoding="utf-8",
    )
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 第1章\n甲拿到账。", encoding="utf-8",
    )

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        assert "角色记忆整理员" in prompt
        assert "只有我知道账是假的" not in prompt
        return {"ok": True, "text": json.dumps({"characters": {
            "甲": {"knows": ["我知道账在手里"], "saw": ["我看见乙推账"],
                    "heard": ["乙说：你拿着"], "told_by": ["乙对我说：你拿着"],
                    "secret": ["只有我知道账在袖子里"], "unresolved": ["我还没弄清账是谁的"]},
            "乙": {"knows": ["我知道账给了甲"], "saw": [], "heard": [],
                    "told_by": [], "secret": [], "unresolved": []},
        }}, ensure_ascii=False), "model": "fake"}

    out = S.bootstrap_character_memory(root, 1, chat_fn=fake_chat)
    assert out["ok"] is True
    a = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    assert a["source"] == "chapters/第01章.md"
    # bootstrap 不许把作者档案里的秘密写成角色 secret；secret 只从私密事件写回。
    assert a["chapters"][0]["secret"] == []
    assert a["chapters"][0]["knows"] == ["我知道账在手里"]


def test_memory_text_empty_is_explicit():
    from server.services import scene_sim_service as S

    assert "没有跨章记忆" in S._memory_text({})
    txt = S._memory_text({"chapters": [{
        "chapter": 3, "title": "值房", "knows": ["旧账在甲手里"],
        "saw": ["乙推门进来"], "heard": ["丙说三日"],
    }]})
    assert "第3章｜值房" in txt
    assert "旧账在甲手里" in txt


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
        "甲", "这一句话故意写得非常非常长真的就已经远远超过单句上限了还继续往下说个不停而且没完没了。", chars, ["甲", "乙"],
    )
    # 27 字的整句在 4-9 声纹卡上可能是自然口语；只拦 3 倍上限以上的失控句。
    assert not S.validate_turn_voice(
        "甲", "王氏那三斗，她男人死在河工上——抚恤谁经的手，你提一句。", chars, ["甲", "乙"],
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


def test_run_scene_sim_injects_only_own_memory(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "memory").mkdir(parents=True)
    (root / "memory" / "甲.json").write_text(json.dumps({
        "character": "甲",
        "chapters": [{"chapter": 1, "title": "旧事", "knows": ["甲记得旧账在乙手里"]}],
    }, ensure_ascii=False), encoding="utf-8")
    plan = {
        "pov": "甲",
        "scenes": [{
            "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
            "present": ["甲", "乙"], "goal": "甲逼乙认账", "max_turns": 1,
            "public_facts": ["欠三斗"], "must_not_say": ["朱字是谁写的"],
        }],
    }
    prompts: list[str] = []

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt:
            return {"ok": True, "text": "甲把账册推过去。", "model": "fake"}
        prompts.append(prompt)
        return {"ok": True, "text": json.dumps({
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "不认", "emotion": "防备",
            "advances_goal": True, "secret_leak": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=plan, chat_fn=fake_chat, save=False)
    assert r["ok"] is True
    assert prompts, "至少应有一次角色回合 prompt"
    a_prompts = [p for p in prompts if "你是**甲**" in p]
    b_prompts = [p for p in prompts if "你是**乙**" in p]
    assert a_prompts, "甲应有一个角色回合 prompt"
    assert all("第1章｜旧事" in p for p in a_prompts), a_prompts[0][:200]
    assert all("甲记得旧账在乙手里" in p for p in a_prompts)
    assert all("第1章｜旧事" not in p for p in b_prompts), "乙不能看到甲的记忆"
    assert all("甲记得旧账在乙手里" not in p for p in b_prompts), "乙不能看到甲的记忆"
    assert all("欠三斗" not in p for p in prompts), "public_facts 不能下发给角色"
    assert all("乙的秘密" not in p for p in prompts)


def test_adopt_writes_character_memory(client, auth, book):
    """采纳 scene_sim 草稿时才写角色记忆；未采纳草稿不能污染下一章。"""
    bid = book["id"]
    root = Path(client.get(f"/api/books/{bid}", headers=auth).json()["book"]["content_root"])
    (root / "drafts").mkdir(parents=True, exist_ok=True)
    events = {
        "chapter": 1,
        "scenes": [{
            "title": "值房", "present": ["甲", "乙"], "result": "甲拿到账",
            "events": [
                {"actor": "乙", "action": "把账推过去", "line": "你拿着。", "target": "甲"},
                {"actor": "甲", "action": "收进袖子", "line": "我记下。", "target": "乙"},
            ],
        }],
    }
    (root / "drafts" / "scene_第01章_events.json").write_text(
        json.dumps(events, ensure_ascii=False), encoding="utf-8", newline="\n",
    )
    draft = {
        "chapter": 1, "text": "甲把账收进袖子。", "model": "test",
        # 2026-12-19 A1 人审闸口：本用例测角色记忆，草稿按已过审构造
        "check": {"pass": True, "p1_count": 0, "p2_count": 0},
        "scene_sim": {"events_path": "drafts/scene_第01章_events.json"},
    }
    (root / "drafts" / "ch01_memory.json").write_text(
        json.dumps(draft, ensure_ascii=False), encoding="utf-8", newline="\n",
    )
    r = client.post(f"/api/books/{bid}/drafts/ch01_memory.json/adopt", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["character_memory"]["ok"] is True
    assert (root / "memory" / "甲.json").is_file()
    a = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    assert any("乙" in x and "账" in x for x in a["chapters"][0]["saw"])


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


def test_must_not_say_hits_exact_phrase_and_quoted_term():
    from server.services.scene_sim_service import must_not_say_hits

    items = ["朱字差评的来处与书写机制", "“赵包头的分账”不许提"]
    assert must_not_say_hits("朱字差评的来处与书写机制", items)
    assert must_not_say_hits("他提了一句赵包头的分账", items)
    assert must_not_say_hits("朱字只有你能看见，旁人看是空白", items) == []


def test_secret_list_shortens_long_must_not_say_items():
    """扣留说明压成可原文命中短词：先查通用关键词表，无命中则正则取最长片段。
    输入必须是中性的，不绑定任何一本书的专名（旧用例曾用'朱字/周砚'，已随旧设定清理）。"""
    from server.services.scene_sim_service import _secret_list

    # 前六条命中通用关键词表；后两条走正则兜底（取 4–12 字最长片段）。
    assert _secret_list([
        "那批旧账的来处与书写机制",
        "掌柜和账房的具体分账方式",
        "经由谁认经手人的规则",
        "寡妇抚恤被人吞差价",
        "亡夫名字被划到病故栏",
        "有人要把历年死账全记下",
        "这笔抚恤究竟落在谁手里没人说得清",
        "账页夹层里那张凭证的去向",
    ]) == [
        "书写机制", "分账细节", "认经手人", "吞抚恤差价", "病故栏", "历年死账",
        "这笔抚恤究竟落在谁手里没人说得清", "账页夹层里那张凭证",
    ]


def test_generate_turn_rewrites_on_must_not_say_hit():
    from server.services import scene_sim_service as S

    chars = _chars()
    scene = {
        "present": ["甲"], "goal": "试扫描", "conflict": "试扫描",
        "props": [], "must_hit": [], "must_not_say": ["吞抚恤差价"],
        "private_notes": {}, "max_turns": 5,
    }
    state = S.SceneState(scene, chars, "甲")
    replies = [
        json.dumps({"action": "翻账", "line": "我吞抚恤差价。", "target": "",
                    "intent": "试探", "subtext": "", "emotion": "平",
                    "advances_goal": True, "secret_leak": False}, ensure_ascii=False),
        json.dumps({"action": "合上账", "line": "嗯。", "target": "",
                    "intent": "收住", "subtext": "", "emotion": "平",
                    "advances_goal": True, "secret_leak": False}, ensure_ascii=False),
    ]

    def fake_chat(role, messages, **kw):
        return {"ok": True, "text": replies.pop(0), "model": "fake"}

    turn = S.generate_turn(state, "甲", 1, chat_fn=fake_chat)
    assert turn["line"] == "嗯。"
    assert state.must_not_say_checked == 2
    assert state.must_not_say_hits == 1
    assert state.must_not_say_rewrites == 1


def test_scene_plan_is_invalidated_when_card_changes(tmp_path: Path):
    from server.services import scene_sim_service as S

    card = tmp_path / "outlines" / "02_章纲卡" / "第02章.md"
    side = tmp_path / "outlines" / "02_章纲卡" / "第02章.beats.json"
    card.parent.mkdir(parents=True)
    card.write_text("# 卡 A\n\n## 三、场景拍\n\n值房验纸。", encoding="utf-8")
    side.write_text(json.dumps({"beat_ids": ["B2-1"]}), encoding="utf-8")
    plan = {"card_sig": S._card_signature(tmp_path, 2), "scenes": []}
    assert S._plan_matches_card(plan, tmp_path, 2) is True

    card.write_text("# 卡 B\n\n## 三、场景拍\n\n茶摊核租。", encoding="utf-8")
    assert S._plan_matches_card(plan, tmp_path, 2) is False


def test_chapter_run_memory_carries_previous_scene_to_next_prompt(tmp_path: Path):
    """第 2 场必须看到第 1 场发生过的事，不能每场重新失忆。"""
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False),
        encoding="utf-8",
    )
    plan = {
        "pov": "甲",
        "scenes": [
            {"id": "s1", "title": "第一场", "location": "值房", "time": "辰时",
             "present": ["甲", "乙"], "goal": "甲拿到旧账", "result": "甲把旧账收进袖子",
             "max_turns": 2},
            {"id": "s2", "title": "第二场", "location": "茶摊", "time": "午后",
             "present": ["甲", "乙"], "goal": "乙认账", "result": "乙认账",
             "max_turns": 2},
        ],
    }
    prompts: list[str] = []

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt:
            return {"ok": True, "text": "甲把旧账收进袖子。", "model": "fake"}
        prompts.append(prompt)
        return {"ok": True, "text": json.dumps({
            "action": "把旧账推过去", "line": "旧账在乙手里。", "target": "乙",
            "intent": "试他", "subtext": "", "emotion": "稳",
            "advances_goal": True, "secret_leak": False,
            "pass": False, "scene_done": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=plan, chat_fn=fake_chat, save=False)
    assert r["ok"] is True
    # 第 2 场至少有一个角色 prompt 带第 1 场摘要和原台词。
    second_scene_prompts = [p for p in prompts if "第二场" in p or "第2场" in p]
    assert second_scene_prompts, prompts[:1]
    assert any("第1场｜第一场" in p for p in second_scene_prompts)
    assert any("旧账在乙手里" in p for p in second_scene_prompts)
    assert r["scenes"][1]["events"], "第二场仍应正常跑"


def test_scene_relations_are_injected_from_world_graph(tmp_path: Path):
    """关系图谱存在时必须按本场取局部关系，不能整张图不读。"""
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "canon" / "世界观图谱.json").write_text(json.dumps({
        "relations": [
            {"source": "值房", "target": "甲", "relation": "敌对",
             "tension": "甲怕乙拿账压他"},
            {"source": "茶摊", "target": "丙", "relation": "依附",
             "tension": "丙靠茶摊吃饭"},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    plan = {
        "pov": "甲",
        "scenes": [{
            "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
            "present": ["甲", "乙"], "goal": "甲逼乙认账", "max_turns": 2,
        }],
    }
    prompts: list[str] = []

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述者 / 合成器" in prompt:
            return {"ok": True, "text": "甲把账推过去。", "model": "fake"}
        prompts.append(prompt)
        return {"ok": True, "text": json.dumps({
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "不认", "emotion": "防备",
            "advances_goal": True, "secret_leak": False,
            "pass": False, "scene_done": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=plan, chat_fn=fake_chat, save=False)
    assert r["ok"] is True
    assert any("值房 —敌对→ 甲" in p for p in prompts), "本场关系应进角色 prompt"
    assert all("茶摊 —依附→ 丙" not in p for p in prompts), "别场关系不应整张图倒进来"


def test_round_engine_allows_pass_and_early_stop():
    """v0：允许沉默回合，并允许角色按 scene_done 提前收场。"""
    from server.services import scene_sim_service as S

    scene = {
        "id": "s1", "title": "对账", "location": "值房", "time": "辰时",
        "present": ["甲", "乙"], "goal": "甲逼乙认账", "max_turns": 4,
        "must_not_say": [], "private_notes": {},
    }
    replies = [
        json.dumps({"action": "", "line": "", "target": "", "intent": "先不接",
                    "subtext": "", "emotion": "沉", "advances_goal": False,
                    "secret_leak": False, "pass": True, "scene_done": False},
                   ensure_ascii=False),
        json.dumps({"action": "把账推过去", "line": "", "target": "甲",
                    "intent": "收场", "subtext": "", "emotion": "松",
                    "advances_goal": True, "secret_leak": False,
                    "pass": False, "scene_done": True}, ensure_ascii=False),
    ]

    def fake_chat(role, messages, **kw):
        return {"ok": True, "text": replies.pop(0), "model": "fake"}

    state = S.simulate_scene(scene, _chars(), "甲", chat_fn=fake_chat)
    assert len(state.events) == 2
    assert state.events[0]["kind"] == "silence"
    assert state.events[1]["scene_done"] is True
    assert state.turn_count() == 2, "scene_done 后不应继续跑满 max_turns"


def test_plan_text_carries_card_turn_and_result():
    """composer 必须看到本场转折/结果，不能只看到 must_hit；否则“对不上”会被抹平。"""
    from server.services import scene_sim_service as S

    plan = {
        "pov": "甲",
        "scenes": [{
            "title": "豆腐摊", "location": "摊前", "time": "申时",
            "present": ["甲", "乙"], "goal": "收账",
            "conflict": "乙不认账", "turn": "甲拿工票一算，三斗和抚恤银对不上",
            "result": "甲收了账但没还工票",
        }],
    }
    text = S._plan_text(plan)
    assert "本场转折" in text and "对不上" in text
    assert "本场结果" in text and "没还工票" in text


def test_memory_text_includes_promised_line(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    events = {
        "pov": "甲", "chapter": 1,
        "scenes": [{
            "title": "对账", "present": ["甲", "乙"], "result": "甲拿到账",
            "events": [{"actor": "甲", "action": "收账", "line": "三日内我把账送来。", "target": "乙"}],
        }],
    }
    S.write_character_memory_from_events(root, 1, events)
    mem = json.loads((root / "memory" / "甲.json").read_text(encoding="utf-8"))
    assert any("三日内" in x for x in mem["chapters"][0]["promised"])
    assert "你答应过" in S._memory_text(mem)


