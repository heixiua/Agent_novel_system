"""阶段28：一键开书 5 个系统缺口修复的回归测试。

约定：server.* / lib.* 只在函数/fixture 内 import，避免收集阶段固化 settings。
"""
from __future__ import annotations

import json
from types import SimpleNamespace


def _book(tmp_path):
    return SimpleNamespace(content_root=str(tmp_path), name="测试书", genre="历史", style="冷峻", target_words=100000)


def _world(**kw):
    base = {
        "worldview_md": "## 一、力量体系\n测试",
        "canon_md": "| 类别 | 口径 |\n|---|---|\n| 工食银 | 河工每日工食银三分 |",
        "outline_md": "## 一、一句话卖点\n测试",
        "volume_md": "## 卷目标\n测试",
        "arc_md": "### 弧1：测试\n- 弧内节拍：测试",
    }
    base.update(kw)
    return base


# ---------- 缺口① canon/numbers.json ----------

def test_write_world_creates_numbers_skeleton_with_price_and_food_money(tmp_path):
    from server.services.book_bootstrap_content import write_world

    world = _world(
        price_md="## 一、价目表\n| 项目 | 价格 |\n|---|---|\n| 茶钱 | 二文 |\n| 豆腐一板 | 十二块，每块两文 |\n",
        canon_md="| 类别 | 口径 |\n|---|---|\n| 工食银 | 河工每日工食银三分 |",
    )
    files = write_world(_book(tmp_path), world, None)
    assert "canon/numbers.json" in files
    p = tmp_path / "canon" / "numbers.json"
    assert p.is_file()
    data = json.loads(p.read_text(encoding="utf-8"))
    assert isinstance(data.get("facts"), list) and isinstance(data.get("aliases"), dict)
    assert isinstance(data.get("forbidden"), list)
    vals = {f.get("value") for f in data["facts"]}
    assert "二文" in vals and "三分" in vals and "十二块" in vals
    for f in data["facts"]:
        assert f.get("key") and f.get("value") and f.get("aliases") and f.get("source")

    from server.services.gate_service import run_number_check

    nc = run_number_check("他摸出二文钱。", tmp_path)
    assert nc.get("ok") is True, nc
    assert nc.get("status") != "unavailable"
    assert "error" not in nc


def test_write_world_numbers_skeleton_exists_even_when_no_numbers(tmp_path):
    from server.services.book_bootstrap_content import write_world
    from server.services.gate_service import run_number_check

    world = _world(canon_md="| 类别 | 口径 |\n|---|---|\n| 规矩 | 不许空口无凭 |")
    write_world(_book(tmp_path), world, None)
    p = tmp_path / "canon" / "numbers.json"
    assert p.is_file()
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["facts"] == []
    assert data["forbidden"] == []
    nc = run_number_check("正文没有任何受管金额。", tmp_path)
    assert nc.get("ok") is True and nc.get("status") != "unavailable"


def test_write_numbers_skeleton_merges_chapter_card_numbers(tmp_path):
    from server.services.book_bootstrap_content import write_numbers_skeleton

    world = _world(price_md="## 一、价目表\n| 项目 | 价格 |\n|---|---|\n| 茶钱 | 二文 |")
    card = {"chapter_card_md": "# 章纲卡\n\n- 期限：限半月销，三斗米合二百一十文。"}
    out = write_numbers_skeleton(_book(tmp_path), world, card)
    assert "canon/numbers.json" in out
    data = json.loads((tmp_path / "canon" / "numbers.json").read_text(encoding="utf-8"))
    vals = {f["value"] for f in data["facts"]}
    assert "二文" in vals and "半月" in vals and "三斗" in vals and "二百一十文" in vals


# ---------- 缺口② 故事线重做前清旧节点 ----------

def _story_node(id_, title, ch=1):
    return {
        "id": id_, "title": title, "planned_chapter": ch, "role": "预告",
        "pays_off": "", "reader_waiting": "等", "choice_and_cost": "他付了具体代价",
        "before_after": "之前→之后", "scene": "他看到一场戏", "touches": "主角",
    }


def test_write_storyline_removes_stale_node_files_before_rewrite(tmp_path):
    from server.services.book_bootstrap_content import write_storyline

    book = SimpleNamespace(content_root=str(tmp_path), name="测试书")
    old_blocks = {"主线": [_story_node("主线/01", "旧节点一", 1)]}
    first = write_storyline(book, old_blocks)
    assert isinstance(first, dict)
    story_dir = tmp_path / "canon" / "故事线"
    # 造残留旧节点（含另一条线目录）和不应被删的非节点文件
    (story_dir / "主线" / "02-旧残留二.md").write_text("old", encoding="utf-8")
    (story_dir / "关系线A").mkdir(parents=True, exist_ok=True)
    (story_dir / "关系线A" / "03-旧残留三.md").write_text("old", encoding="utf-8")
    (story_dir / "主线" / "notes.md").write_text("keep me", encoding="utf-8")
    assert len(list(story_dir.rglob("[0-9][0-9]-*.md"))) == 3

    new_blocks = {
        "主线": [_story_node("主线/01", "新节点一", 1), _story_node("主线/02", "新节点二", 2)],
        "悬疑线": [_story_node("悬疑线/01", "新节点三", 3)],
    }
    second = write_storyline(book, new_blocks)
    assert second.removed, "removed 必须记录被清理的旧节点"
    assert len(second["removed"]) == 3
    assert second.get("removed") == second.removed
    # 旧节点全没了，新节点数 == _故事线.md 节点数
    node_files = sorted(p.name for p in story_dir.rglob("*.md")
                        if p.name != "_故事线.md" and p.name[:2].isdigit())
    assert node_files == ["01-新节点一.md", "02-新节点二.md", "01-新节点三.md"] or len(node_files) == 3
    assert not (story_dir / "主线" / "旧节点一.md").exists()
    assert not (story_dir / "主线" / "02-旧残留二.md").exists()
    assert not (story_dir / "关系线A" / "03-旧残留三.md").exists()
    # 不碰 _故事线.md 与其它文件（_故事线.md 被新内容覆盖）
    assert (story_dir / "_故事线.md").is_file()
    assert "新节点一" in (story_dir / "_故事线.md").read_text(encoding="utf-8")
    assert (story_dir / "主线" / "notes.md").read_text(encoding="utf-8") == "keep me"
    md = (story_dir / "_故事线.md").read_text(encoding="utf-8")
    assert len([ln for ln in md.splitlines() if ln.startswith("### ")]) == len(node_files)


# ---------- 缺口③ 新书角色 voice_samples ----------

def test_book_cast_prompt_requires_voice_samples_and_bumped_version():
    from server.prompting.registry import get_prompt

    a = get_prompt("book_cast")
    assert int(a.version) >= 4
    assert "voice_samples" in a.body
    assert a.vars == ("name", "genre", "style", "style_contract", "premise", "setting", "protagonist")


def test_normalize_core_fills_three_voice_samples_by_role_when_missing():
    from server.services.book_bootstrap_content import _normalize_core, _characters_json

    raw = {
        "title": "测试书",
        "protagonist": {"name": "甲", "identity": "贴书", "voice": "短句"},
        "characters": [
            {"name": "甲", "role": "主角", "description": "贴书", "voice": "短句"},
            {"name": "乙", "role": "对手", "description": "上官", "voice": "慢"},
            {"name": "丙", "role": "同伴", "description": "跑腿", "voice": "快"},
            {"name": "丁", "role": "功能性角色", "description": "门房", "voice": "半句"},
        ],
        "chapter_seed": {"opening_event": "开场", "chapter_question": "问题", "ending_hook": "钩子"},
    }
    core = _normalize_core(raw)
    for c in core["characters"]:
        vs = c["voice_samples"]
        assert isinstance(vs, list) and len(vs) == 3, (c["name"], vs)
        assert len(set(vs)) == 3 and all(isinstance(x, str) and x.strip() for x in vs)
    assert "先把数摆平" in core["characters"][0]["voice_samples"][0]  # 主角=算术式短句先报价
    assert "这事，不难办" in core["characters"][1]["voice_samples"][0]  # 对手模板
    assert "你说，我跑" in core["characters"][2]["voice_samples"][0]  # 同伴模板
    assert "不晓得" in core["characters"][3]["voice_samples"][0]  # 功能角色模板
    written = json.loads(_characters_json(core))
    assert all(len(c["voice_samples"]) == 3 for c in written["characters"])


def test_normalize_core_keeps_model_voice_samples_and_fills_short_list():
    from server.services.book_bootstrap_content import _normalize_core

    raw = {
        "title": "测试书",
        "protagonist": {"name": "甲", "identity": "贴书", "voice": "短句"},
        "characters": [
            {"name": "甲", "role": "主角", "voice": "短句",
             "voice_samples": ["账是账。", "人呢？", "先把数摆平。"]},
            {"name": "乙", "role": "对手", "voice": "慢", "voice_samples": ["只给一句。"]},
        ],
        "chapter_seed": {},
    }
    core = _normalize_core(raw)
    assert core["characters"][0]["voice_samples"] == ["账是账。", "人呢？", "先把数摆平。"]
    vs2 = core["characters"][1]["voice_samples"]
    assert len(vs2) == 3 and vs2[0] == "只给一句。" and len(set(vs2)) == 3


def test_write_core_roles_md_contains_voice_samples(tmp_path):
    from server.services.book_bootstrap_content import _normalize_core, write_core as wc

    raw = {
        "title": "测试书",
        "protagonist": {"name": "甲", "identity": "贴书", "voice": "短句"},
        "characters": [{"name": "甲", "role": "主角", "voice": "短句"}],
        "chapter_seed": {},
    }
    core = _normalize_core(raw)
    book = SimpleNamespace(content_root=str(tmp_path), name="测试书", genre="历史", style="冷峻", target_words=100000)
    files = wc(book, core)
    assert "canon/characters.json" in files
    data = json.loads((tmp_path / "canon" / "characters.json").read_text(encoding="utf-8"))
    assert all(len(c["voice_samples"]) == 3 for c in data["characters"])
    assert "口气样本" in (tmp_path / "canon" / "角色.md").read_text(encoding="utf-8")


# ---------- 缺口④ 自动起书名（占位名→核心卡 title，DB+目录同步） ----------

def test_placeholder_book_name_detection():
    from server.services.book_bootstrap_service import _is_placeholder_book_name

    for s in ("", "  ", "新书", "新书实验", "未命名", "未定", "待定", "无题", "新书-1", "测试书"):
        assert _is_placeholder_book_name(s), s
    for s in ("朱字秋税册", "差评要有理有据", "一键书-ab12cd34", "我的小镇"):
        assert not _is_placeholder_book_name(s), s


def test_maybe_rename_book_placeholder_syncs_db_and_directory(isolated_data_dir):
    import asyncio
    from pathlib import Path

    from lib.models import Book
    from server.services.book_bootstrap_service import _maybe_rename_book_from_title

    class _Res:
        def scalar_one_or_none(self):
            return None

    class _Session:
        def __init__(self):
            self.committed = False
            self.refreshed = False

        async def execute(self, _stmt):
            return _Res()

        async def commit(self):
            self.committed = True

        async def rollback(self):
            pass

        async def refresh(self, _obj):
            self.refreshed = True

    old_root = Path(isolated_data_dir) / "u1" / "新书实验"
    old_root.mkdir(parents=True, exist_ok=True)
    (old_root / "probe.txt").write_text("keep", encoding="utf-8")
    book = Book(id="book1234567890abcdef1234567890ab", owner_id="u1", slug="新书实验",
                name="新书实验", content_root=str(old_root))
    sess = _Session()
    info = asyncio.run(_maybe_rename_book_from_title(sess, book, "朱字秋税册", force=False))
    assert info["renamed"] is True and info["moved_dir"] is True
    assert book.name == "朱字秋税册"
    assert book.slug == "朱字秋税册"
    new_root = Path(book.content_root)
    assert new_root == old_root.parent / "朱字秋税册"
    assert new_root.is_dir() and (new_root / "probe.txt").read_text(encoding="utf-8") == "keep"
    assert not old_root.exists()
    assert sess.committed and sess.refreshed

    # 用户自己起的真书名不覆盖（除非显式 force/auto_name）
    real_root = Path(isolated_data_dir) / "u1" / "我的真书名"
    real_root.mkdir(parents=True, exist_ok=True)
    b2 = Book(id="book2234567890abcdef1234567890ab", owner_id="u1", slug="我的真书名",
              name="我的真书名", content_root=str(real_root))
    s2 = _Session()
    i2 = asyncio.run(_maybe_rename_book_from_title(s2, b2, "核心卡另一个书名", force=False))
    assert i2["renamed"] is False and b2.name == "我的真书名" and not s2.committed
    # auto_name=True 才强制以核心卡 title 为准
    i3 = asyncio.run(_maybe_rename_book_from_title(s2, b2, "核心卡另一个书名", force=True))
    assert i3["renamed"] is True and b2.name == "核心卡另一个书名"
    assert Path(b2.content_root) == real_root.parent / "核心卡另一个书名"
    # 核心卡 title 也是占位则不改
    b3 = Book(id="book3234567890abcdef1234567890ab", owner_id="u1", slug="未命名",
              name="未命名", content_root=str(Path(isolated_data_dir) / "u1" / "未命名"))
    i4 = asyncio.run(_maybe_rename_book_from_title(_Session(), b3, "未命名", force=True))
    assert i4["renamed"] is False and b3.name == "未命名"


# ---------- 缺口⑤ 章纲→正文硬口径（禁现代词锁 + 期限一致性） ----------

def test_modern_word_check_flags_electric_pole_p1_and_clean_passes():
    from server.services import gate_service as gs

    bad = gs.run_modern_word_check("谷阿六从电线杆后头转出来，掏出手机看了一眼系统数据。")
    assert bad["ok"] is True and bad["p1"] >= 3
    assert all(i["level"] == "P1" and "现代词" in i["kind"] for i in bad["result"])
    words = {i["detail"].split("「")[1].split("」")[0] for i in bad["result"]}
    assert {"电线杆", "手机", "系统", "数据"} <= words

    clean = gs.run_modern_word_check("谷阿六从粮行侧巷的墙根后头转出来，袖口里揣着那张旧粮票。")
    assert clean["ok"] is True and clean["p1"] == 0 and clean["result"] == []


def test_modern_word_check_wired_into_run_all_summary(monkeypatch):
    from pathlib import Path
    from server.services import gate_service as gs

    monkeypatch.setattr(gs, "run_positive_check", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_fanqie_check", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_ai_tone", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_character_voice", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_dialogue_wall", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_cliches", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_number_check", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_word_range", lambda *a, **k: {"ok": True, "range": [1, 9999], "drift": []})
    monkeypatch.setattr(gs, "run_narration_repetition", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_alive_check", lambda *a, **k: {"ok": True, "result": [], "p0": 0, "p1": 0, "p2": 0, "metrics": {}})

    clean = gs.run_all("他走到墙根下。", "", Path("."), "书", baseline="", chapter=None)
    assert "modern_word_check" in clean["checks"]
    assert clean["level_summary"]["p1"] == 0

    dirty = gs.run_all("他走到电线杆下。", "", Path("."), "书", baseline="", chapter=None)
    assert dirty["checks"]["modern_word_check"] == "ok"
    assert dirty["level_summary"]["p1"] == 1
    issues = gs.collect_issues(dirty)
    assert any(i["from"] == "modern_word_check" and i["level"] == "P1" for i in issues)


def test_deadline_check_half_month_vs_three_days(tmp_path):
    from server.services import gate_service as gs

    bd = tmp_path
    (bd / "outlines" / "02_章纲卡").mkdir(parents=True)
    (bd / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 章纲卡 · 第01章\n南乡秋税短三千石，限半月销。\n", encoding="utf-8")
    ok = gs.run_deadline_check("南乡秋税短三千石，限半月销。", bd, 1)
    assert ok["p1"] == 0 and ok["stats"]["card"] == ["半月"]
    bad = gs.run_deadline_check("给我三天的工夫，三天后本官要看见。", bd, 1)
    assert bad["p1"] == 1 and bad["result"][0]["kind"] == "期限不一致"
    missing = gs.run_deadline_check("他把册子合上，没提日子。", bd, 1)
    assert missing["p1"] == 1 and missing["result"][0]["kind"] == "期限缺失"
    unavail = gs.run_deadline_check("任何正文", bd, 2)
    assert unavail["ok"] is True and unavail.get("status") == "unavailable"
    none_ch = gs.run_deadline_check("任何正文", bd, None)
    assert none_ch["ok"] is True and none_ch.get("status") == "unavailable"


def test_scene_composer_prompt_v9_has_modern_word_and_deadline_rules():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    p = get_prompt("scene_composer")
    assert int(p.version) >= 9
    for kw in ("禁现代词", "电线杆", "手机", "数据", "系统", "程序", "地铁", "网吧",
               "半月", "半个月", "三天", "五日", "期限/数字/日期必须与章纲卡一致"):
        assert kw in p.body, kw
    assert set(p.vars) == {"chapter_card", "scene_plan", "events", "voices", "style",
                           "style_paradigm", "hard_rules", "pov", "must_not_say",
                           "public_facts", "clock", "numbers", "chapter_number",
                           "instruction", "narration_beats"}