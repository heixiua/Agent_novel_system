"""回归：写法模板必须进书，角色卡必须可定点编辑。

锁两件事：
1. 一键开书写 `bible/风格范式.md`，不是只存一个自由文本标签；
2. characters.json 单角色转 Markdown / 解析回结构化字段，不丢声纹。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace


def test_style_library_has_eight_executable_templates():
    from server.prompting.style_library import list_styles, render_style_contract
    styles = list_styles()
    assert len(styles) == 8
    assert {s["name"] for s in styles} >= {"番茄爽文·打脸升级流", "系统流·任务升级流"}
    body = render_style_contract("轻松毒舌·证据流打假")
    assert "风格范式：市井烟火·毒舌现实流" in body
    assert "反AI红线" in body
    assert "禁止段尾升华" in body


def test_unknown_style_falls_back_to_custom_contract():
    from server.prompting.style_library import render_style_contract

    body = render_style_contract("我自己的怪风格")
    assert "风格范式：我自己的怪风格" in body
    assert "反AI红线" in body


def test_write_core_creates_style_contract(tmp_path: Path):
    from server.services.book_bootstrap_service import write_core

    book = SimpleNamespace(
        content_root=str(tmp_path),
        name="测试书",
        genre="玄幻脑洞",
        style="系统流·任务升级流",
        target_words=300000,
    )
    core = {
        "characters": [{"name": "陆簿评", "role": "主角", "description": "评鉴师", "voice": "短句"}],
        "protagonist": {"name": "陆簿评", "want": "保住招牌"},
        "chapter_seed": {"title": "刮漆"},
    }
    files = write_core(book, core)
    assert "bible/风格范式.md" in files
    text = (tmp_path / "bible" / "风格范式.md").read_text(encoding="utf-8")
    assert "系统流·任务升级流" in text
    meta = json.loads((tmp_path / "outlines" / "00_元数据" / "book.json").read_text(encoding="utf-8"))
    assert meta["style_template"] == "system_task"
    assert meta["style_contract"] == "bible/风格范式.md"


def test_create_book_helper_writes_style_contract(tmp_path: Path):
    from server.routers.books import _write_style_contract

    _write_style_contract(tmp_path, "悬疑压迫·冷峻专业流")
    text = (tmp_path / "bible" / "风格范式.md").read_text(encoding="utf-8")
    assert "悬疑压迫·冷峻专业流" in text
    assert "禁止解释型心理描写" in text


def test_character_md_roundtrip_keeps_all_editor_fields():
    from server.routers.assets import _character_md, _parse_character_md

    c = {
        "id": "suan",
        "name": "算盘姑",
        "role": "配角",
        "description": "会算账",
        "voice": "短句，先报数",
        "syntax_ban": "绝不哭穷",
        "appearance": "瘦，袖口磨白",
        "background": "账房出身",
        "personality": ["护短", "嘴硬"],
        "goals": ["守住账本"],
        "inner_conflict": ["怕被弃"],
        "secrets": ["私账"],
        "weaknesses": ["认钱"],
        "age": "四十",
        "gender": "女",
    }
    md = _character_md(c)
    parsed = _parse_character_md(md)
    assert parsed["role"] == "配角"
    assert parsed["description"] == "会算账"
    assert parsed["voice"] == "短句，先报数"
    assert parsed["syntax_ban"] == "绝不哭穷"
    assert parsed["personality"] == ["护短", "嘴硬"]
    assert parsed["age"] == "四十"
    assert parsed["gender"] == "女"


def test_character_md_empty_sections_do_not_bleed_into_next_heading():
    from server.routers.assets import _parse_character_md

    md = (
        "# 算盘姑\n\n## 角色定位\n同伴\n\n## 简要描述\n描述\n\n"
        "## 性格\n\n## 目标\n\n## 说话规则\n短句\n\n"
        "## 核心属性\n年龄：未定\n性别：未定\n"
    )
    parsed = _parse_character_md(md)
    assert parsed["personality"] == []
    assert parsed["goals"] == []
    assert parsed["voice"] == "短句"


def test_frontend_style_names_match_backend():
    from server.prompting.style_library import list_styles

    root = Path(__file__).resolve().parents[2]
    ts = (root / "frontend" / "src" / "features" / "books" / "stylePresets.ts").read_text(encoding="utf-8")
    names = set()
    for line in ts.splitlines():
        if 'name: "' in line:
            names.add(line.split('name: "', 1)[1].split('"', 1)[0])
    assert names == {s["name"] for s in list_styles()}
