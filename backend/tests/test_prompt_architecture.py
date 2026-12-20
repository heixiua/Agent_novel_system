"""阶段I：架构对齐——拆 prompt 字数帽子（卷纲/总纲/角色/故事线）。

锁定：
1) 四个 prompt 已注册/升版本/结构标记齐全（卷纲 8 段、总纲放宽+终局储备、角色 7 人完整 6 字段、故事线 ≤16+两字段）
2) 卷纲独立 prompt 分 6 次调用（骨架①②③ + ④⑤⑥⑦⑧ 各一次），合并后八段齐全且 ≥3000 汉字
3) 故事线新生成路径强制「起因」「预计兑现」两字段，主线上限 16
4) 书级材料新六块格式允许不带卷纲（卷纲由独立节点生成）

注意：模块级不 import lib.* / server.*，只在测试函数内 import。
"""
from __future__ import annotations

import json


def test_prompt_registry_versions_and_structures():
    from server.prompting.registry import get_prompt

    vo = get_prompt("book_volume_outline")
    assert int(vo.version) >= 1
    for marker in (
        "## 〇、卷契约与对标回看",
        "## 一、卷级核心问题（八项）",
        "## 二、卷内章位表（逐章一行）",
        "## 三、阶段设计（四阶段）",
        "## 四、卷纲→章纲接口（四块×九项）",
        "## 五、群像背景声音",
        "## 六、本卷严禁提前释放的底牌",
        "## 七、写手硬口径",
    ):
        assert marker in vo.body, f"book_volume_outline 缺结构标记：{marker}"
    assert "6,000–12,000" in vo.body and "逐章一行" in vo.body
    assert "9 项" in vo.body

    world = get_prompt("book_world")
    assert int(world.version) >= 6
    assert "500–700" not in world.body, "旧卷纲 500–700 字帽子必须拆掉"
    assert "3000–5000" in world.body
    assert "卷契约" in world.body and "三关键转折" in world.body and "终局储备" in world.body
    assert "## 八、终局储备" in world.body
    assert "本 prompt 不写卷纲" in world.body
    assert "<<<卷纲>>>" not in world.body

    cast = get_prompt("book_cast")
    assert int(cast.version) >= 5
    assert "固定 7 个" in cast.body and "800–1,500" in cast.body
    for marker in ("表面追求", "深层渴望", "弱点", "相信却错了的", "说话方式与禁区", "第一卷弧线"):
        assert marker in cast.body, f"book_cast 缺字段要求：{marker}"
    for key in ("surface_want", "deep_desire", "weakness", "believes_wrong", "voice", "first_volume_arc"):
        assert key in cast.body
    assert "总输出 ≤2400" not in cast.body

    story = get_prompt("book_storyline")
    assert int(story.version) >= 2
    assert "主线节点总数 ≤ 16" in story.body
    assert "≤ 8" not in story.body
    assert "origin" in story.body and "expected_payoff" in story.body
    assert "起因" in story.body and "预计兑现（章+大小）" in story.body


def _volume_part_text(part: str) -> str:
    filler = "官署钱粮账册与工食银数字必须能当场算清。" * 60  # ~1140 汉字
    if part == "skeleton":
        rows = "\n".join(
            f"| {i} | 第{i}章必须完成一件具体事，涉及三斗米与二百一十文。 | 主线/{((i - 1) % 16) + 1:02d}（预告） |"
            for i in range(1, 41)
        )
        return (
            "# 第 1 卷卷纲\n\n"
            "## 〇、卷契约与对标回看\n卷契约：本卷末主角必须交出一本账。\n" + filler + "\n\n"
            "## 一、卷级核心问题（八项）\n1. 卷表面目标：谁要什么，谁在拦。\n" + filler + "\n\n"
            "## 二、卷内章位表（逐章一行）\n| 章 | 必须完成的事 | 线/节点 |\n|---|---|---|\n"
            + rows + "\n" + filler
        )
    headings = {
        "stage_design": "## 三、阶段设计（四阶段）",
        "interface": "## 四、卷纲→章纲接口（四块×九项）",
        "voices": "## 五、群像背景声音",
        "cards": "## 六、本卷严禁提前释放的底牌",
        "rules": "## 七、写手硬口径",
    }
    return f"{headings[part]}\n\n本段正文。" + filler


def test_volume_outline_stepwise_six_calls_and_merge(monkeypatch):
    from types import SimpleNamespace
    from server.services import book_bootstrap_service as B

    calls: list[str] = []

    def fake_chat(role, messages, **kw):
        prompt = messages[0]["content"]
        import re
        m = re.search(r"当前 part：`([a-z_]+)`", prompt)
        part = m.group(1) if m else ""
        calls.append(part)
        return {"ok": True, "text": _volume_part_text(part), "model": "fake-v4.1-flash"}

    monkeypatch.setattr(B.llm_service, "_chat", fake_chat)
    book = SimpleNamespace(name="测试书", genre="历史", style="冷峻", target_words=100000)
    core = {
        "setting": "古代县城", "protagonist": {"name": "沈砚"},
        "characters": [{"name": "沈砚"}],
        "chapter_seed": {"opening_event": "沈砚被带进公堂"},
    }
    world = {
        "worldview_md": "## 一、力量体系\n抄书吏三等", "canon_md": "| 类别 | 口径 |\n|---|---|\n| 工夫 | 三分 |",
        "outline_md": "## 一、一句话卖点\n账册", "arc_md": "### 弧1：抄供（第1–10章）\n- 弧内节拍：抄供",
    }
    events: list[tuple] = []

    class Hooks:
        def cancelled(self):
            return False

        def progress(self, *a):
            events.append(a)

    info = B._generate_volume_outline(book, core, world, "风格契约", "一句话", "m", Hooks())
    assert calls == ["skeleton", "stage_design", "interface", "voices", "cards", "rules"]
    assert info["chapter_count"] == 40
    assert len(info["parts"]) == 6
    assert info["han"] >= B.VOLUME_OUTLINE_MIN_HAN >= 3000
    for sec in B.VOLUME_OUTLINE_SECTIONS:
        assert sec in info["text"], f"合并后缺段：{sec}"
    assert info["text"].startswith("# 第 1 卷卷纲")
    assert info["text"].count("## 〇、卷契约与对标回看") == 1
    # 骨架输出里必须带逐章一行（40 章）
    assert "| 40 |" in info["text"] and "| 1 |" in info["text"]
    # 进度事件覆盖 6 段
    assert len([e for e in events if "卷纲" in str(e)]) == 6
    assert B._volume_outline_problem(info["text"]) == ""
    assert "缺段" in B._volume_outline_problem("# 第 1 卷卷纲\n只有标题")
    assert "汉字数" in B._volume_outline_problem("\n".join(B.VOLUME_OUTLINE_SECTIONS) + "\n短")


def test_storyline_extended_fields_and_main_cap():
    from server.services.book_bootstrap_content import _check_storyline, _storyline_markdown

    def node(i, line="主线"):
        return {
            "id": f"{line}/{i:02d}", "title": f"节点{i}", "line": line,
            "reader_question": "他能不能过关？", "planned_chapter": i,
            "role": "预告", "pays_off": "",
            "origin": "旧账册从房梁上掉下来，砸在他脚边",
            "expected_payoff": f"第{i + 1}章·小兑现",
            "reader_waiting": "他能不能过关？",
            "choice_and_cost": "他把账册藏进袖里，得罪了上官",
            "before_after": "从旁观者变成被追查的人",
            "scene": "他伸手接住账册，纸页上沾着灰",
            "touches": f"{line},悬疑线" if line != "悬疑线" else "悬疑线,主线",
        }

    blocks = {
        "主线": [node(i) for i in range(1, 17)],
        "关系线A": [node(1, "关系线A")],
        "关系线B": [node(1, "关系线B")],
        "悬疑线": [node(1, "悬疑线")],
    }
    _check_storyline(blocks, require_extended=True)  # 主线 16 个通过

    too_many = dict(blocks)
    too_many["主线"] = [node(i) for i in range(1, 18)]
    try:
        _check_storyline(too_many, require_extended=True)
    except ValueError as e:
        assert "超过上限 16" in str(e)
    else:
        raise AssertionError("主线 17 个必须报错")

    bad_missing = json.loads(json.dumps(blocks, ensure_ascii=False))
    del bad_missing["主线"][0]["origin"]
    try:
        _check_storyline(bad_missing, require_extended=True)
    except ValueError as e:
        assert "origin" in str(e)
    else:
        raise AssertionError("新生成路径缺 origin 必须报错")

    # 实跑发现模型会写 "19章·大兑现"（省略「第」），也必须接受
    no_di = json.loads(json.dumps(blocks, ensure_ascii=False))
    no_di["主线"][0]["expected_payoff"] = "19章·大兑现"
    _check_storyline(no_di, require_extended=True)

    bad_ep = json.loads(json.dumps(blocks, ensure_ascii=False))
    bad_ep["主线"][0]["expected_payoff"] = "第0章·小兑现"
    try:
        _check_storyline(bad_ep, require_extended=True)
    except ValueError as e:
        assert "早于" in str(e)
    else:
        raise AssertionError("预计兑现章号早于 planned_chapter 必须报错")

    md = _storyline_markdown(blocks)
    assert "**起因**" in md and "**预计兑现**" in md


def test_write_storyline_persists_origin_and_expected_payoff(tmp_path):
    from types import SimpleNamespace
    from server.services.book_bootstrap_content import write_storyline

    node = {
        "id": "主线/01", "title": "旧账", "line": "主线", "planned_chapter": 1,
        "role": "预告", "pays_off": "", "origin": "旧账册从房梁掉下来",
        "expected_payoff": "第12章·大兑现", "reader_waiting": "他能不能过关？",
        "choice_and_cost": "他把账册藏进袖里，得罪上官", "before_after": "从旁观到被追",
        "scene": "他伸手接住账册", "touches": "主线,悬疑线",
    }
    book = SimpleNamespace(content_root=str(tmp_path), name="测试书")
    write_storyline(book, {"主线": [node]})
    text = (tmp_path / "canon" / "故事线" / "主线" / "01-旧账.md").read_text(encoding="utf-8")
    assert "origin: 旧账册从房梁掉下来" in text
    assert "expected_payoff: 第12章·大兑现" in text
    assert "## 起因" in text and "## 预计兑现" in text


def test_normalize_world_accepts_six_blocks_without_volume():
    from server.services.book_bootstrap_content import _normalize_world

    filler = "县衙书铺漕帮三方各占一条街，账目必须核对。" * 40
    worldview = "\n".join([
        "## 一、力量体系", filler, "## 二、势力版图", filler, "## 三、地理与交通", filler,
        "## 四、资源与经济", filler, "## 五、规则与代价", filler, "## 六、禁忌与恐惧", filler,
        "## 七、开篇切入点", filler,
    ])
    canon = "| 类别 | 口径 | 说明 |\n|---|---|---|\n" + "| 硬事实 | 三月初三开审，公堂卯时开门 | 违反即前后矛盾，逐章沿用 |\n" * 12
    outline = "\n".join([
        "## 一、一句话卖点", filler, "## 二、核心冲突引擎", filler, "## 三、主角弧", filler,
        "## 四、卷结构", filler, "## 五、语言方案", filler, "## 六、群像落位", filler,
        "## 七、写作硬约束", filler, "## 八、终局储备", filler,
    ])
    arc = "# 第 1 卷卷弧\n\n### 弧1：抄供（第1–10章）\n" + filler + "\n### 弧2：查案（第11–20章）\n" + filler
    text = (
        f"<<<世界观设定>>>\n{worldview}\n<<<口径表>>>\n{canon}\n<<<总纲>>>\n{outline}\n"
        f"<<<卷弧>>>\n{arc}\n<<<END>>>"
    )
    pkg = _normalize_world(text)
    assert pkg["volume_md"] == ""
    assert pkg["outline_md"] and "## 八、终局储备" in pkg["outline_md"]


def test_cast_new_fields_preserved_in_characters_json_and_roles_md():
    from server.services.book_bootstrap_content import _characters_json, _normalize_core, _roles_md

    raw = {
        "title": "测试书", "protagonist": {"name": "甲", "identity": "抄手", "voice": "短句"},
        "characters": [{
            "name": "甲", "alias": "小甲", "role": "主角", "description": "抄书吏，欠三个月房钱",
            "appearance": "袖口洗得发白", "background_story": "父亲留下的旧账还没清",
            "surface_want": "保住差事", "deep_desire": "名字被正经写进册子一次",
            "weakness": "见不得人当众被逼到墙角；对手只要拿他妹妹说事他就答应",
            "believes_wrong": "他相信账算得清就没人能赖",
            "voice": "句长中位4–9字；口头禅「先把数摆平」；禁「我觉得」",
            "voice_samples": ["先把数摆平。", "这账不对。", "你再说一遍？"],
            "syntax_ban": "紧张时不许感叹号连用",
            "first_volume_arc": "从只求保差事到交出账册，失去差事",
            "want_deep": "表面保差事，真正想名字被写进册子一次",
            "weakness_bait": "提他妹妹他就上钩", "tension": "与上官争账，与同伴互疑，与商人讨价",
        }],
        "chapter_seed": {"opening_event": "开场", "chapter_question": "问题", "ending_hook": "钩子"},
    }
    core = _normalize_core(raw)
    data = json.loads(_characters_json(core))
    c = data["characters"][0]
    for key in ("alias", "appearance", "background_story", "surface_want", "deep_desire",
                "weakness", "first_volume_arc", "voice_samples"):
        assert c.get(key), f"角色卡新字段未落盘：{key}"
    md = _roles_md(core)
    for marker in ("外貌：", "背景：", "表面追求：", "深层渴望：", "弱点：", "第一卷弧线：", "口气样本："):
        assert marker in md