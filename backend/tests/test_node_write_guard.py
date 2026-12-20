"""P1-02：node_contract 写入边界接入一键开书写盘入口。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace


def test_check_write_allowed_accepts_core_legal_path():
    """用例 a：合法路径返回 (True, '')。"""
    from server.services import node_contract as nc

    ok, why = nc.check_write_allowed("core", "outlines/00_元数据/book.json")
    assert ok is True
    assert why == ""
    ok2, _ = nc.check_write_allowed("world", "canon/口径表.md")
    assert ok2 is True
    ok3, _ = nc.check_write_allowed("card", "canon/章纲追加伏笔.md")
    assert ok3 is True


def test_check_write_allowed_rejects_out_of_scope():
    """用例 b：越界返回 False 且原因含「不允许写」。"""
    from server.services import node_contract as nc

    ok, why = nc.check_write_allowed("core", "chapters/第01章.md")
    assert ok is False
    assert "不允许写" in why
    assert "core" in why


def test_write_verified_guards_by_node(tmp_path: Path):
    """用例 c：合法路径可写；越界路径抛异常且文件未落盘。"""
    from server.services.book_bootstrap_service import _write_verified

    legal = tmp_path / "outlines" / "00_元数据" / "book.json"
    _write_verified(legal, '{"name": "x"}', node="core")
    assert legal.is_file()
    assert legal.read_text(encoding="utf-8") == '{"name": "x"}\n'

    bad = tmp_path / "chapters" / "第01章.md"
    try:
        _write_verified(bad, "越界正文", node="core")
    except Exception as e:  # noqa: BLE001
        assert "不允许写" in str(e)
    else:
        raise AssertionError("core 写 chapters/ 必须被拒")
    assert not bad.exists()
    assert not (tmp_path / "chapters").exists()

    commit_ok = tmp_path / "chapters" / "第01章.md"
    _write_verified(commit_ok, "合法正文", node="commit")
    assert commit_ok.is_file()


def test_bootstrap_writers_all_paths_pass_own_node_scope(tmp_path: Path):
    """用例 d：各 write_* 落盘文件集正确，且返回的每个 rel 都能通过本 node 白名单。"""
    from server.services import node_contract as nc
    from server.services.book_bootstrap_service import (
        write_card, write_core, write_foreshadow, write_storyline, write_suspense, write_world,
    )

    root = tmp_path
    book = SimpleNamespace(
        content_root=str(root), name="测试书", genre="玄幻脑洞",
        style="系统流·任务升级流", target_words=300000,
    )

    def _assert_allowed(node: str, files: dict, base: Path = root) -> None:
        assert files, f"{node} 没有落盘文件"
        for rel in files:
            ok, why = nc.check_write_allowed(node, rel)
            assert ok, f"{node} 合法落盘路径被白名单误拒：{rel} -> {why}"
            assert (base / rel).is_file(), f"{node} 返回了未落盘文件：{rel}"

    core = {
        "characters": [{"name": "陆簿评", "role": "主角", "description": "评鉴师", "voice": "短句"}],
        "protagonist": {"name": "陆簿评", "want": "保住招牌"},
        "chapter_seed": {"title": "刮漆"},
    }
    core_files = write_core(book, core)
    assert set(core_files) == {
        "canon/characters.json", "canon/角色.md", "bible/风格范式.md",
        "outlines/00_元数据/book.json",
    }
    _assert_allowed("core", core_files)

    world = {
        "worldview_md": "## 一、力量体系\n内容",
        "canon_md": "| 类别 | 口径 | 说明 |\n|---|---|---|\n|a|b|c|",
        "outline_md": "## 一、一句话卖点\n内容",
        "volume_md": "## 卷目标\n内容",
        "arc_md": "### 弧1：开篇\n- 拍\n### 弧2：转折\n- 拍",
        "clock_md": "## 故事起点\n霜降\n## 已知信息边界\n无",
        "price_md": "## 一、价目表\n三十文\n## 二、道具清单\n丹炉",
    }
    world_files = write_world(book, world, graph=None)
    assert "canon/口径表.md" in world_files and "canon/clock.md" in world_files
    assert "canon/价目与道具.md" in world_files
    _assert_allowed("world", world_files)

    story_files = write_storyline(book, {"主线": [{
        "id": "主线/01", "title": "旧账", "planned_chapter": 1, "role": "预告",
        "touches": "主角", "reader_waiting": "他能不能活", "choice_and_cost": "交出账本换命",
        "before_after": "从藏账到交账", "scene": "茶摊对质",
    }]})
    assert "canon/故事线/_故事线.md" in story_files
    _assert_allowed("storyline", story_files)

    susp_files = write_suspense(book, {
        "信息表": "| id | a | b | reader_gap | d | forces_action | f |\n|---|---|---|---|---|---|---|\n",
        "倒叙用法": "从结局倒推", "读者的钟": "三天", "阶段扣留清单": "不说是谁",
    })
    assert set(susp_files) == {"canon/信息悬念地图.md"}
    _assert_allowed("suspense", susp_files)

    fore_files = write_foreshadow(book, {
        "items": [{
            "id": "F001", "name": "考成簿", "plant": "第1章夹页", "use": "第2章｜第4章",
            "recover": "第5章揭出朱字是上司写的，主角因此被灭口追杀",
            "reader_feel": "读者回头想起第1章他为什么不敢翻那页",
            "discipline": "不许提前说出写字的人是谁",
        }],
        "no_plant": "不埋无关身世",
    })
    assert set(fore_files) == {"canon/伏笔.md", "canon/伏笔.json"}
    _assert_allowed("foreshadow", fore_files)

    # 老书分支（无五段式伏笔真源）：write_card 第1章会写旧伏笔文件
    card_root = tmp_path / "card_old"
    card_root.mkdir()
    card_book = SimpleNamespace(content_root=str(card_root))
    card_files = write_card(card_book, {
        "chapter_title": "第1章 朱字",
        "chapter_card_md": "# 章纲卡 · 第01章\n\n正文",
        "chapter_cast": [{"name": "陆簿评", "level": "A", "purpose": "POV"}],
        "foreshadows": [{"content": "考成簿朱字", "type": "through_object",
                         "planted_chapter": 1, "planned_recover_chapter": 4}],
    }, chapter=1)
    assert "outlines/02_章纲卡/第01章.md" in card_files
    assert "canon/chapter_cast_第01章.md" in card_files
    assert "canon/foreshadow.json" in card_files and "canon/伏笔.md" in card_files
    _assert_allowed("card", card_files, card_root)

    # 新书分支（已有五段式伏笔）：后续章写章纲追加伏笔 sidecar
    side_root = tmp_path / "card_side"
    (side_root / "canon").mkdir(parents=True)
    (side_root / "canon" / "伏笔.json").write_text(
        json.dumps({"foreshadows": [{"id": "F001", "name": "考成簿"}]}, ensure_ascii=False),
        encoding="utf-8")
    side_files = write_card(SimpleNamespace(content_root=str(side_root)), {
        "chapter_title": "第4章 朱字",
        "chapter_card_md": "# 章纲卡 · 第04章\n\n正文",
        "chapter_cast": [{"name": "陆簿评", "level": "A", "purpose": "POV"}],
        "foreshadows": [{"content": "考成簿朱字", "type": "through_object",
                         "planted_chapter": 4, "planned_recover_chapter": 7}],
    }, chapter=4)
    assert "canon/章纲追加伏笔.md" in side_files
    _assert_allowed("card", side_files, side_root)