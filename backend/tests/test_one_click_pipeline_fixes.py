"""一键开书链路的确定性回归：章纲 12 节、角色深度、伏笔不被覆盖、卷纲读取。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest


def _card(chapter: int = 1) -> dict:
    sections = [
        "## 一、章节作用\n\n立起主角与差评处境。",
        "## 二、章节梗概\n\n1. 主角翻开税册。\n2. 夹页出现朱字。",
        "## 三、场景拍\n\n- 地点：户房\n- POV：周砚\n- 目标：核税\n- 冲突：朱字无人认\n- 转折：纸是真的\n- 结果：接差\n- 伏笔：考成簿",
        "## 四、给写手的硬规则\n\n- 第三人称限知。\n- 段落/字数按风格范式执行。",
        "## 五、章末钩子\n\n朱字是谁写的？",
        "## 六、本章起讫状态（含情绪起讫）\n\n从例行核税的疲倦 → 看见朱字后的发凉。",
        "## 七、独立成章的依据\n\n朱字第一次出现，必须由本章独立完成。",
        "## 八、厚写与压缩安排\n\n厚写翻册与试纸；压缩交差路程。",
        "## 九、本章情绪任务\n\n让读者先觉得是恶作剧，再发现不是。",
        "## 十、章尾收尾（具体到最后一拍）\n\n他把纸夹回册子，听见门外叫他的名字。",
        "## 十一、章尾承诺与信息缺口\n\n承诺：朱字能改差事；缺口：谁写的、为什么写。",
        "## 十二、信息边界\n\n只说朱字存在，不许说写的人是谁。",
    ]
    return {
        "chapter_title": f"第{chapter}章 朱字",
        "chapter_card_md": f"# 章纲卡 · 第{chapter:02d}章《朱字》\n\n" + "\n\n".join(sections),
        "chapter_cast": [{"name": "周砚", "level": "A", "purpose": "POV"}],
        "foreshadows": [{
            "content": "考成簿上的朱字只有周砚能看见",
            "type": "through_object",
            "planted_chapter": chapter,
            "planned_recover_chapter": chapter + 3,
        }],
    }


def test_normalize_card_requires_all_twelve_sections():
    from server.services.book_bootstrap_service import _normalize_card

    bad = _card()
    bad["chapter_card_md"] = bad["chapter_card_md"].replace("## 十二、信息边界\n\n只说朱字存在，不许说写的人是谁。", "")
    try:
        _normalize_card(bad, {"protagonist": {"name": "周砚"}})
    except ValueError as e:
        assert "## 十二、信息边界" in str(e)
    else:
        raise AssertionError("缺十二节必须报错")


def test_characters_json_keeps_depth_fields():
    from server.services.book_bootstrap_service import _characters_json

    core = {
        "characters": [{
            "name": "周砚",
            "role": "主角",
            "description": "户房贴书",
            "voice": "短句，先报数",
            "syntax_ban": "不许现代腔",
            "want_deep": "表面保差事，真正想名字被写进册子",
            "believes_wrong": "账算得清就没人能赖",
            "weakness_bait": "见不得人当众被逼到墙角",
            "tension": "与胡师爷拧着",
        }]
    }
    data = json.loads(_characters_json(core))
    c = data["characters"][0]
    assert c["want_deep"].startswith("表面保差事")
    assert c["believes_wrong"] == "账算得清就没人能赖"
    assert c["weakness_bait"] == "见不得人当众被逼到墙角"
    assert c["tension"] == "与胡师爷拧着"


def test_write_card_chapter1_does_not_overwrite_five_stage_foreshadow(tmp_path: Path):
    from server.services.book_bootstrap_service import write_card

    (tmp_path / "canon").mkdir()
    five_md = "# 伏笔（第 1 卷·五段式）\n\n## F001｜考成簿\n\n### 埋在哪\n第1章：税册夹页。\n"
    five_json = json.dumps({"foreshadows": [{"id": "F001", "name": "考成簿"}]}, ensure_ascii=False)
    (tmp_path / "canon" / "伏笔.md").write_text(five_md, encoding="utf-8")
    (tmp_path / "canon" / "伏笔.json").write_text(five_json, encoding="utf-8")

    files = write_card(SimpleNamespace(content_root=str(tmp_path)), _card(1), chapter=1)

    assert (tmp_path / "canon" / "伏笔.md").read_text(encoding="utf-8") == five_md
    assert (tmp_path / "canon" / "伏笔.json").read_text(encoding="utf-8") == five_json
    assert not (tmp_path / "canon" / "foreshadow.json").exists()
    assert "outlines/02_章纲卡/第01章.md" in files


def test_write_card_later_chapter_uses_sidecar_not_five_stage(tmp_path: Path):
    from server.services.book_bootstrap_service import write_card

    (tmp_path / "canon").mkdir()
    five_md = "# 伏笔（第 1 卷·五段式）\n\n## F001｜考成簿\n\n### 埋在哪\n第1章：税册夹页。\n"
    (tmp_path / "canon" / "伏笔.md").write_text(five_md, encoding="utf-8")
    (tmp_path / "canon" / "伏笔.json").write_text(
        json.dumps({"foreshadows": [{"id": "F001", "name": "考成簿"}]}, ensure_ascii=False),
        encoding="utf-8",
    )

    files = write_card(SimpleNamespace(content_root=str(tmp_path)), _card(4), chapter=4)

    assert (tmp_path / "canon" / "伏笔.md").read_text(encoding="utf-8") == five_md
    side = (tmp_path / "canon" / "章纲追加伏笔.md").read_text(encoding="utf-8")
    assert "C001" in side and "考成簿上的朱字只有周砚能看见" in side
    assert "canon/章纲追加伏笔.md" in files


def test_previous_state_carries_last_body_and_hook(tmp_path: Path):
    from server.services.chapter_card_service import _previous_state

    root = tmp_path
    (root / "chapters").mkdir(parents=True)
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    (root / "canon").mkdir()
    body = "周砚把陈七茶摊的薄纸折了，塞进袖口。手背第二道暗记还发烫。"
    (root / "chapters" / "第01章.md").write_text(body, encoding="utf-8")
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 章纲卡 · 第01章\n\n## 五、章末钩子\n\n陈七茶摊的差评限三日，周砚手背刚多一道暗记。\n",
        encoding="utf-8",
    )
    (root / "canon" / "chapter_continuity.json").write_text(
        json.dumps({"chapters": {"1": {"summary": "周砚接了陈七差评"}}}, ensure_ascii=False),
        encoding="utf-8",
    )

    text = _previous_state(root, 2)
    assert "陈七茶摊" in text
    assert "第二道暗记" in text


def test_beat_plan_uses_chapter_one_and_requires_bridge_for_chapter_two(tmp_path: Path):
    from server.services import chapter_card_service as S

    root = tmp_path
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    (root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md").write_text(
        "# 第 1 卷卷弧\n\n"
        "### 弧1：薄纸（第1–2章）\n"
        "- 弧内节拍：夹出薄纸；试旁人眼。\n",
        encoding="utf-8",
    )

    plan = S.build_beat_plan(root)
    arc = plan["arcs"][0]
    assert arc["used_by"] == {}
    first = S.get_chapter_beats(root, 1)
    assert first["ok"] is True
    assert [b["id"] for b in first["beats"]] == ["A1-B1", "A1-B2"]

    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 章纲卡 · 第01章\n\n## 三、场景拍\n\n夹纸；试纸。", encoding="utf-8",
    )
    plan = S.build_beat_plan(root)
    assert plan["arcs"][0]["used_by"]["1"] == ["A1-B1", "A1-B2"]

    no_bridge = S.get_chapter_beats(root, 2)
    assert no_bridge["ok"] is False
    assert "bridge_beats" in no_bridge["error"]

    plan["bridge_beats"] = {
        "2": [{"id": "B2-1", "text": "周砚把朱字描到空白纸上，旁人仍看空白"}],
    }
    S._write_json_verified(S._beat_plan_path(root), plan)
    bridge = S.get_chapter_beats(root, 2)
    assert bridge["ok"] is True
    assert bridge["source"] == "bridge"
    assert [b["id"] for b in bridge["beats"]] == ["B2-1"]
    assert "A1-B1" in bridge["used"]


def test_card_beats_sidecar_is_required_and_overlap_is_rejected(tmp_path: Path):
    from server.services import chapter_card_service as S

    root = tmp_path
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "02_章纲卡").mkdir(parents=True)
    (root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md").write_text(
        "# 卷弧\n\n### 弧1：薄纸（第1–2章）\n- 弧内节拍：夹出薄纸；试旁人眼。\n",
        encoding="utf-8",
    )
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 章纲卡 · 第01章\n\n## 三、场景拍\n\n夹纸；试纸。", encoding="utf-8",
    )
    S.build_beat_plan(root)
    (root / "outlines" / "02_章纲卡" / "第02章.md").write_text("# 卡\n", encoding="utf-8")
    assert S.validate_card_beats(root, 2)["ok"] is False

    S._write_card_beats(root, 2, [{"id": "B2-1", "text": "桥接拍"}], "bridge")
    assert S.validate_card_beats(root, 2)["ok"] is True

    # 与第1章已用拍重叠必须拒绝
    S._write_card_beats(root, 2, [{"id": "A1-B1", "text": "旧拍"}], "bridge")
    bad = S.validate_card_beats(root, 2)
    assert bad["ok"] is False
    assert "重叠" in bad["error"]


def test_stale_chapter_card_is_not_a_valid_card(tmp_path: Path):
    from server.services.chapter_card_service import has_chapter_card

    card = tmp_path / "outlines" / "02_章纲卡" / "第03章.md"
    card.parent.mkdir(parents=True)
    card.write_text("> STALE-DO-NOT-USE（旧卡作废）\n\n# 章纲卡 · 第3章《旧卡》\n", encoding="utf-8")
    assert has_chapter_card(tmp_path, 3) is False


def test_forbidden_number_hits_ignores_real_fact_values(tmp_path: Path):
    from server.services.chapter_card_service import _forbidden_number_hits, _fix_card_number_labels

    (tmp_path / "canon").mkdir()
    (tmp_path / "canon" / "numbers.json").write_text(json.dumps({
        "facts": [
            {"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]},
            {"key": "工食银", "value": "二钱四分", "aliases": []},
        ],
        "forbidden": ["一钱二", "一钱五"],
    }, ensure_ascii=False), encoding="utf-8")
    assert _forbidden_number_hits(tmp_path, "房钱一钱五分、工食银二钱四分") == []
    assert _forbidden_number_hits(tmp_path, "差一钱二分") == ["一钱二"]
    assert _fix_card_number_labels("河工十二天工食银二钱四分") == "河工十二天实发二钱四分"


def test_used_beats_are_deduped_when_registered_twice(tmp_path: Path):
    from server.services.chapter_card_service import _all_used_ids

    plan = {
        "arcs": [{"arc": 1, "used_by": {"2": ["B2-1", "B2-2"]}}],
        "bridge_beats": {"2": [{"id": "B2-1"}, {"id": "B2-2"}, {"id": "B2-3"}]},
    }
    assert _all_used_ids(plan) == ["B2-1", "B2-2", "B2-3"]


def test_read_volume_prefers_volume_and_arc(tmp_path: Path):
    from server.services.chapter_card_service import _read_volume

    base = tmp_path / "outlines" / "01_大纲与规划"
    base.mkdir(parents=True)
    (base / "卷纲_第1卷.md").write_text("# 卷纲\n\n卷目标：查清考成簿。", encoding="utf-8")
    (base / "卷弧_第1卷.md").write_text("# 卷弧\n\n弧一：夹页见字。", encoding="utf-8")
    (base / "总纲_第1卷.md").write_text("# 旧总纲\n\n不应优先读。", encoding="utf-8")

    text = _read_volume(tmp_path)
    assert "卷目标：查清考成簿" in text
    assert "弧一：夹页见字" in text
    assert "不应优先读" not in text


def test_foreshadow_parser_reads_five_stage_headings(tmp_path: Path):
    from server.services.canon_sync import load_foreshadow_items, parse_foreshadow_md

    md = (
        "# 伏笔（第 1 卷·五段式）\n\n"
        "## F001｜考成簿\n\n"
        "### 埋在哪\n第1章。税册夹页。\n\n"
        "### 用在哪儿\n第2章对账｜第3章反打。\n\n"
        "### 回收在哪\n第4章揭出朱字来路。\n\n"
        "### 回收时读者会怎样\n读者会回看第一页的夹层。\n\n"
        "### 写作纪律\n不许在第1章解释朱字来历。\n"
    )
    items = parse_foreshadow_md(md)
    assert len(items) == 1 and items[0]["id"] == "F001"
    (tmp_path / "canon").mkdir()
    (tmp_path / "canon" / "伏笔.md").write_text(md, encoding="utf-8")
    loaded = load_foreshadow_items(tmp_path)
    assert len(loaded) == 1
    assert loaded[0]["planted_chapter"] == 1
    assert loaded[0]["planned_recover_chapter"] == 4


@pytest.mark.asyncio
async def test_chapter_card_retries_once_when_sections_missing(tmp_path: Path, monkeypatch):
    from server.services import chapter_card_service as svc
    from server.services import llm_service

    good = _card(3)
    bad = json.loads(json.dumps(good, ensure_ascii=False))
    bad["chapter_card_md"] = bad["chapter_card_md"].replace(
        "## 七、独立成章的依据\n\n朱字第一次出现，必须由本章独立完成。\n\n", ""
    ).replace(
        "## 八、厚写与压缩安排\n\n厚写翻册与试纸；压缩交差路程。\n\n", ""
    )
    calls: list[str] = []

    async def _resolve(*args, **kwargs):
        return "fake-model"

    def _fake_chat(role, messages, **kwargs):
        calls.append(str(messages[0]["content"]))
        payload = bad if len(calls) == 1 else good
        return {"ok": True, "text": json.dumps(payload, ensure_ascii=False), "model": "fake-model"}

    monkeypatch.setattr(llm_service, "resolve_model_for_role", _resolve)
    monkeypatch.setattr(llm_service, "resolve_temperature_for_role", _resolve)
    monkeypatch.setattr(llm_service, "_chat", _fake_chat)

    book = SimpleNamespace(content_root=str(tmp_path), name="测试书", genre="历史", style="市井", owner_id="u1")
    r = await svc.ensure_chapter_card(book, 3)

    assert r["ok"] and r["generated"], r
    assert len(calls) == 2, calls
    assert "## 七、独立成章的依据" in calls[1]
    assert "## 八、厚写与压缩安排" in calls[1]
    assert (tmp_path / "outlines" / "02_章纲卡" / "第03章.md").is_file()


def test_foreshadow_for_chapter_includes_sidecar(tmp_path: Path):
    from server.services.book_bootstrap_service import foreshadow_for_chapter

    (tmp_path / "canon").mkdir()
    (tmp_path / "canon" / "伏笔.json").write_text(
        json.dumps({"foreshadows": [{
            "id": "F001", "name": "考成簿",
            "planted_chapter": 1, "planned_recover_chapter": 4,
            "plant": "第1章：税册夹页。", "use": "第2章对账｜第3章反打。",
            "recover": "第4章揭出朱字来路。", "reader_feel": "读者会回看第一页的夹层。",
            "discipline": "不许在第1章解释朱字来历。",
        }]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (tmp_path / "canon" / "章纲追加伏笔.md").write_text(
        "# 章纲追加伏笔\n\n- C001｜残页上的半枚印｜埋设：第4章。\n",
        encoding="utf-8",
    )

    text = foreshadow_for_chapter(SimpleNamespace(content_root=str(tmp_path)), 4)
    assert "F001｜考成簿" in text
    assert "C001｜残页上的半枚印" in text
    assert "章纲追加伏笔" in text