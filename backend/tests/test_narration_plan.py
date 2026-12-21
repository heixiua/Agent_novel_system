"""阶段12 非对白架构化测试：叙述规划 prompt / 落盘 / 机检地板 / composer 注入。"""
from __future__ import annotations

import json
from pathlib import Path


def _chars():
    return {
        "甲": {
            "id": "甲", "role": "主角",
            "description": "甲是主角。",
            "voice": "句长中位4–9字；口头禅「甲的口气」；禁「您」。",
            "syntax_ban": "禁止连续三句陈述。",
            "want_deep": "甲想查清旧账。",
            "believes_wrong": "甲信错了人。",
            "weakness_bait": "甲的软肋。",
            "tension": "甲的张力。",
        },
        "乙": {
            "id": "乙", "role": "对手",
            "description": "乙是对手。",
            "voice": "句长中位10–16字；口头禅「乙的口气」；禁「依我看」。",
            "syntax_ban": "禁止一次说超过四句。",
            "want_deep": "乙想捂住旧账。",
            "believes_wrong": "乙信错了事。",
            "weakness_bait": "乙的软肋。",
            "tension": "乙的张力。",
        },
    }


def _ctx():
    return {"parts": [
        {"label": "章纲卡（写手指令）", "text": "# 卡\n本场写甲乙对账。"},
        {"label": "出场人物声纹", "text": "甲：短句；乙：长句。"},
        {"label": "文风指纹", "text": "市井白描。"},
        {"label": "风格范式与正面样本", "text": "短段，观察→推理→代价。"},
        {"label": "口径表（硬约束）", "text": "不许出现系统和面板。"},
        {"label": "时间线", "text": "景和十五年八月十六。"},
    ]}


def _scene():
    return {
        "id": "s1", "title": "对账", "location": "户房值房", "time": "辰时",
        "present": ["甲", "乙"], "goal": "甲逼乙认账",
        "conflict": "乙不认", "turn": "甲把账册推过去", "result": "乙松口",
        "props": ["账册"], "must_hit": ["推账册"], "max_turns": 2,
        "private_notes": {"甲": "甲知道纸上有字"},
        "must_not_say": ["朱字是谁写的"],
    }


def _book(root: Path) -> None:
    (root / "canon").mkdir(parents=True, exist_ok=True)
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": list(_chars().values())}, ensure_ascii=False),
        encoding="utf-8",
    )


def _beats_json() -> str:
    return json.dumps([
        {"type": "observation", "text": "账册纸边发毛，第九页翘着。", "anchors": ["账册", "第九页"]},
        {"type": "reasoning", "text": "他先当是前头人翻错了页；再一想，昨夜锁是他自己上的，锁没动。", "flip": True},
        {"type": "cost", "text": "有人在他之后翻过，这事得先瞒住，房钱条子还押着。", "cost_to": "自保"},
        {"type": "transition", "text": "半晌，帘子一动。"},
    ], ensure_ascii=False)


def test_scene_narration_prompt_renders_and_parses():
    from server.prompting.registry import get_prompt, reload_prompts
    from server.services import scene_sim_service as S

    reload_prompts()
    asset = get_prompt("scene_narration")
    assert asset.version == "4"
    assert asset.role == "writer"
    assert set(asset.vars) == {
        "scene", "events", "chapter_card", "pov", "memory", "style_paradigm", "must_not_say",
    }
    body = asset.body
    assert "每场 beats 合计 ≤5 条" in body
    for token in ("observation ≤2", "reasoning ≤2", "cost ≤1", "transition ≤1", "voice 0–2", "idle 0–1"):
        assert token in body, token
    assert "全章地板（不是每场配额）" in body
    assert "`flip ≥1`、`cost ≥1`、`voice ≥2`、`idle ≥2`" in body
    assert "voice 不再硬性每场 1 条" in body
    assert "毒舌" in body and "自嘲" in body and "油滑" in body
    assert "允许带语气和画面的具体主观判断" in body
    assert "先筛选这场最重要的 3–5 个叙述点" in body
    assert "相邻的观察合并成一条" in body
    assert "一场最多 1 个代价段" in body
    assert "动作打断念头" in body and "旁人一句话让他改判" in body
    assert "一个细节对不上" in body and "身体先反应脑子后反应" in body
    assert "全章至少 3 种不同写法轮换" in body
    assert "「再一想」≤2 次" in body and "「他先」≤3 次" in body
    composer_asset = get_prompt("scene_composer")
    assert composer_asset.version == "16"
    assert "beats 是素材清单，不是逐字稿" in composer_asset.body
    assert "95 条 beats 落成正文应是 20–30 段" not in composer_asset.body
    assert "2200–2800 汉字是硬上限" not in composer_asset.body
    assert "`[voice]` 必须落进正文" in composer_asset.body
    assert "活气量化" not in composer_asset.body
    assert "交付硬线（只保留这 4 条" in composer_asset.body
    rendered = asset.render(
        scene=S._scene_block(_scene()),
        events=S._narration_events_block([
            {"actor": "甲", "action": "推账册", "line": "这笔不对。", "target": "乙"},
        ]),
        chapter_card="# 卡",
        pov="甲",
        memory="甲记得旧账在乙手里",
        style_paradigm="短段",
        must_not_say="朱字是谁写的",
    )
    assert "叙述规划器" in rendered
    assert "{{" not in rendered
    assert "甲记得旧账在乙手里" in rendered

    seen: list[str] = []

    def fake_chat(role, messages, **kw):
        seen.append(messages[-1]["content"])
        return {"ok": True, "text": _beats_json(), "model": "fake"}

    beats = S._plan_narration(
        _scene(),
        [{"actor": "甲", "action": "推账册", "line": "这笔不对。", "target": "乙"}],
        _ctx(), pov="甲", memory_text="甲记得旧账在乙手里",
        must_not_say=["朱字是谁写的"], chat_fn=fake_chat,
    )
    assert seen and "叙述规划器" in seen[0]
    assert [b["type"] for b in beats] == ["observation", "reasoning", "cost", "transition"]
    assert beats[1]["flip"] is True
    assert beats[2]["cost_to"] == "自保"
    assert beats[0]["anchors"] == ["账册", "第九页"]


def test_plan_narration_persists_and_degrades_on_bad_json(tmp_path: Path):
    from server.services import scene_sim_service as S

    root = tmp_path / "book"
    _book(root)
    plan = {
        "pov": "甲",
        "scenes": [_scene()],
        "public_facts": ["欠三斗"],
        "must_not_say": ["朱字是谁写的"],
    }

    def fake_chat(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述规划器" in prompt:
            return {"ok": True, "text": _beats_json(), "model": "fake"}
        if "叙述者 / 合成器" in prompt:
            return {"ok": True, "text": "甲把账册推过去。\n\n乙看了一眼。", "model": "fake"}
        return {"ok": True, "text": json.dumps({
            "action": "点头", "line": "嗯。", "target": "",
            "intent": "先稳住", "subtext": "不认", "emotion": "防备",
            "advances_goal": True, "secret_leak": False,
        }, ensure_ascii=False), "model": "fake"}

    r = S.run_scene_sim(_ctx(), root, 1, plan=plan, chat_fn=fake_chat, save=True)
    assert r["ok"] is True, r.get("error")
    npath = root / "drafts" / "scene_第01章_narration.json"
    assert npath.is_file()
    doc = json.loads(npath.read_text(encoding="utf-8"))
    assert doc["chapter"] == 1
    assert doc["pov"] == "甲"
    assert doc["plan_path"] == "drafts/scene_第01章_plan.json"
    assert doc["events_path"] == "drafts/scene_第01章_events.json"
    assert doc["scene_count"] == 1
    assert doc["beat_count"] == 4
    assert isinstance(doc["warnings"], list) and doc["warnings"] == []
    assert doc["created_at"]
    assert doc["scenes"][0]["scene_index"] == 1
    assert doc["scenes"][0]["title"] == "对账"
    assert len(doc["scenes"][0]["beats"]) == 4
    assert all("type" in b and "text" in b for b in doc["scenes"][0]["beats"])

    # 解析失败：降级空 beats + warning，不阻断
    warns: list[str] = []

    def bad_chat(role, messages, **kw):
        return {"ok": True, "text": "这不是 JSON，模型跑偏了。", "model": "fake"}

    beats = S._plan_narration(
        _scene(), [], _ctx(), pov="甲", chat_fn=bad_chat,
        warnings=warns, scene_index=2,
    )
    assert beats == []
    assert warns and "降级空 beats" in warns[0]

    def bad_chat_run(role, messages, **kw):
        prompt = messages[-1]["content"]
        if "叙述规划器" in prompt:
            return {"ok": True, "text": "not json", "model": "fake"}
        if "叙述者 / 合成器" in prompt:
            return {"ok": True, "text": "甲把账册推过去。", "model": "fake"}
        return fake_chat(role, messages, **kw)

    r2 = S.run_scene_sim(_ctx(), root, 2, plan=plan, chat_fn=bad_chat_run, save=False)
    assert r2["ok"] is True, r2.get("error")
    assert not (root / "drafts" / "scene_第02章_narration.json").exists()


def test_run_narration_floor_pass_fail_and_summary_sync():
    from server.services import gate_service as G

    ok_doc = {"chapter": 1, "scenes": [{"scene_index": 1, "title": "对账", "beats": [
        {"type": "reasoning", "text": f"先安慰{i}，再一想推翻。", "flip": True} for i in range(4)
    ] + [
        {"type": "cost", "text": f"代价{i}。", "cost_to": "自保"} for i in range(4)
    ] + [
        {"type": "voice", "text": f"活气{i}，这账比他的脸还干净。", "voice_kind": "attitude"} for i in range(3)
    ] + [
        {"type": "idle", "text": f"窗外有人咳了一声{i}。"} for i in range(2)
    ]}]}
    nf_ok = G.run_narration_floor(ok_doc)
    assert nf_ok["ok"] is True and nf_ok["status"] == "checked"
    assert nf_ok["flip_count"] == 4 and nf_ok["cost_count"] == 4
    assert nf_ok["voice_count"] == 3 and nf_ok["idle_count"] == 2
    assert nf_ok["p2"] == 0 and nf_ok["result"] == []

    bad_doc = {"chapter": 1, "scenes": [{"scene_index": 1, "beats": [
        {"type": "reasoning", "text": "只有一层安慰。", "flip": False},
        {"type": "cost", "text": "代价。"},
    ]}]}
    nf_bad = G.run_narration_floor(bad_doc)
    assert nf_bad["ok"] is True and nf_bad["p2"] == 3
    assert nf_bad["flip_count"] == 0 and nf_bad["cost_count"] == 1
    assert nf_bad["voice_count"] == 0 and nf_bad["idle_count"] == 0
    assert all(i["level"] == "P2" for i in nf_bad["result"])
    assert any("活气槽" in i["kind"] for i in nf_bad["result"])
    assert any("闲笔(idle)" in i["kind"] for i in nf_bad["result"])

    gates = {
        "summary": {"p1": 0, "p2": 1},
        "level_summary": {"p1": 0, "p2": 1},
        "results": {},
    }
    G.apply_narration_floor(gates, bad_doc)
    assert gates["results"]["narration_floor"]["p2"] == 3
    assert gates["summary"]["p2"] == 4
    assert gates["level_summary"]["p2"] == 4
    assert G.count_gate_levels(gates) == (0, 4)


def test_run_all_wires_narration_floor_and_unavailable(tmp_path: Path):
    from server.services import gate_service as G

    bd = tmp_path / "书"
    (bd / "canon").mkdir(parents=True)
    (bd / "chapters").mkdir()
    (bd / "canon" / "characters.json").write_text(json.dumps({
        "characters": [
            {"id": "甲", "name": "甲", "voice": "短句。口头禅“依据何在？”。"},
            {"id": "乙", "name": "乙", "voice": "粗哑。口头禅“老子不信”。"},
        ]
    }, ensure_ascii=False), encoding="utf-8")
    text = "甲把账册推过去。\n\n“嗯。”乙说。\n\n“查。”甲说。\n"

    r0 = G.run_all(text, "", bd, "书", baseline="", chapter=1)
    nf0 = r0["results"]["narration_floor"]
    assert nf0["ok"] is True and nf0["status"] == "unavailable"
    assert nf0["note"] and nf0["p2"] == 0
    assert r0["checks"]["narration_floor"] == "unavailable"

    (bd / "drafts").mkdir()
    (bd / "drafts" / "scene_第01章_narration.json").write_text(json.dumps({
        "chapter": 1, "scenes": [{"scene_index": 1, "beats": [
            {"type": "cost", "text": "代价。", "cost_to": "自保"},
        ]}],
    }, ensure_ascii=False), encoding="utf-8")

    r1 = G.run_all(text, "", bd, "书", baseline="", chapter=1)
    nf1 = r1["results"]["narration_floor"]
    assert nf1["ok"] is True and nf1["status"] == "checked"
    assert nf1["p2"] == 3
    assert r1["checks"]["narration_floor"] == "ok"
    assert r1["level_summary"]["p2"] == r0["level_summary"]["p2"] + 3
    assert any(i["from"] == "narration_floor" for i in G.collect_issues(r1))


def test_narration_repetition_gate_and_summary_sync(tmp_path: Path):
    from server.services import gate_service as G

    bad_text = "他先当是翻错页，再一想不对。\n\n再一想，锁没动。再一想，纸边发毛。再一想，有鬼。再一想，不对劲。\n\n"
    rep = G.run_narration_repetition(bad_text)
    assert rep["ok"] is True and rep["status"] == "checked"
    assert rep["counts"]["再一想"] == 5 and rep["counts"]["他先"] == 1
    assert rep["p2"] == 1
    assert rep["result"][0]["level"] == "P2"
    assert "推理翻层句式复读，需多样化" in rep["result"][0]["kind"]

    # 阈值内不报
    ok_rep = G.run_narration_repetition("再一想一。再一想二。他先一。他先二。他先三。")
    assert ok_rep["p2"] == 0 and ok_rep["result"] == []

    # 「他先」超 3 次也报
    rep2 = G.run_narration_repetition("他先一。他先二。他先三。他先四。")
    assert rep2["p2"] == 1 and rep2["counts"]["他先"] == 4

    # 已构建 gates 追加时同步 summary / level_summary
    gates = {"summary": {"p1": 0, "p2": 1}, "level_summary": {"p1": 0, "p2": 1}, "results": {}}
    G.apply_narration_repetition(gates, bad_text)
    assert gates["results"]["narration_repetition"]["p2"] == 1
    assert gates["summary"]["p2"] == 2
    assert gates["level_summary"]["p2"] == 2
    assert G.count_gate_levels(gates) == (0, 2)

    # 接入 run_all：results / collect_issues / level_summary 同口径
    bd = tmp_path / "书"
    (bd / "canon").mkdir(parents=True)
    (bd / "chapters").mkdir()
    (bd / "canon" / "characters.json").write_text(json.dumps({
        "characters": [
            {"id": "甲", "name": "甲", "voice": "短句。口头禅“依据何在？”。"},
            {"id": "乙", "name": "乙", "voice": "粗哑。口头禅“老子不信”。"},
        ]
    }, ensure_ascii=False), encoding="utf-8")
    clean_text = "甲把账册推过去。\n\n“嗯。”乙说。\n"
    r0 = G.run_all(clean_text, "", bd, "书", baseline="", chapter=1)
    assert r0["results"]["narration_repetition"]["p2"] == 0
    assert r0["checks"]["narration_repetition"] == "ok"
    r1 = G.run_all(clean_text + bad_text, "", bd, "书", baseline="", chapter=1)
    assert r1["results"]["narration_repetition"]["p2"] == 1
    assert any(i["from"] == "narration_repetition" for i in G.collect_issues(r1))
    p2_from_issues = sum(1 for i in G.collect_issues(r1) if i["level"] == "P2")
    assert r1["level_summary"]["p2"] == p2_from_issues


def test_composer_prompt_injects_narration_beats():
    from server.services import scene_sim_service as S

    state = S.SceneState(scene=_scene(), characters=_chars(), pov="甲")
    captured: list[str] = []

    def fake_chat(role, messages, **kw):
        captured.append(messages[-1]["content"])
        return {"ok": True, "text": "甲把账册推过去。", "model": "fake"}

    narration = [{
        "scene_index": 1, "title": "对账", "beats": [
            {"type": "observation", "text": "账册纸边发毛。"},
            {"type": "reasoning", "text": "先当是翻错页；再一想锁没动。", "flip": True},
            {"type": "cost", "text": "这事得先瞒住。", "cost_to": "自保"},
        ],
    }]
    r = S.compose_chapter(
        {"pov": "甲", "scenes": [_scene()], "must_not_say": [], "public_facts": []},
        [state], _ctx(), 1, chat_fn=fake_chat, narration=narration,
    )
    assert r["ok"] is True
    prompt = captured[0]
    assert "非对白骨架" in prompt
    assert "【场景1｜对账】" in prompt
    assert "[reasoning] 先当是翻错页；再一想锁没动。（flip=true" in prompt
    assert "[cost] 这事得先瞒住。（cost_to=自保）" in prompt
    assert "对白以 events 为骨架，非对白以 narration beats 为骨架" in prompt
    assert "beats 是素材清单，不是逐字稿" in prompt
    assert "95 条 beats 落成正文应是 20–30 段" not in prompt
    assert "2200–2800 汉字是硬上限" not in prompt
    assert "2200–2800 个汉字" in prompt  # 阶段Q 只保留交付硬线 4 条
    assert "{{narration_beats}}" not in prompt