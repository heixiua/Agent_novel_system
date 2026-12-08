"""第四轮 P1 回归：canon 索引 / 档案生成 / 会话材料 / 章纲卡路径。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def test_canon_md_becomes_asset_rows(tmp_path: Path):
    from server.services.canon_sync import collect_from_canon

    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n旧照相馆，二楼暗房。\n\n## 硬规则\n1. 不解释为鬼魂。\n")
    _write(tmp_path / "canon" / "角色.md", "# 角色\n\n## 林晚\n26，绘图员。\n\n## 陈伯\n老街店主。\n")
    _write(tmp_path / "canon" / "伏笔.md", "# 伏笔\n\n- F1 第三种笔迹：第1章埋——状态：待回收。\n- F2 底片逼近：第2章推进。\n")

    rows = collect_from_canon(tmp_path)
    names = {r["name"]: r for r in rows}
    assert names["设定：地点"]["kind"] == "setting"
    assert names["设定：地点"]["rel_path"] == "canon/设定.md"
    assert names["角色：林晚"]["kind"] == "character"
    assert names["角色：林晚"]["summary"].startswith("26")
    assert names["伏笔：F1"]["kind"] == "suspense"
    assert names["伏笔：F2"]["rel_path"] == "canon/伏笔.md"


def test_canon_character_dedupes_against_characters_json(tmp_path: Path):
    """characters.json 与 角色.md 同时存在时，同名角色只能有一张卡。"""
    from server.services.canon_sync import collect_from_canon

    _write(
        tmp_path / "canon" / "characters.json",
        json.dumps([{"name": "林晚", "tier": "A", "voice": "冷静"}], ensure_ascii=False),
    )
    _write(tmp_path / "canon" / "角色.md", "# 角色\n\n## 林晚\n26，绘图员。\n")

    rows = collect_from_canon(tmp_path)
    chars = [r for r in rows if r["kind"] == "character"]
    assert len(chars) == 1, chars
    assert chars[0]["name"] == "林晚"
    assert "声纹" in chars[0]["summary"]


def test_chat_materials_zero_chapter_and_toggle(tmp_path: Path):
    from server.services.chat_materials import build_chat_materials

    _write(tmp_path / "outlines" / "总纲.md", "# 总纲\n\n这是一个总纲。\n")
    _write(tmp_path / "outlines" / "卷纲.md", "# 卷纲\n\n第一卷。\n")
    _write(tmp_path / "outlines" / "02_章纲卡" / "第01章.md", "# 第01章\n\n开篇。\n")
    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n旧城。\n")
    _write(tmp_path / "canon" / "角色.md", "# 角色\n\n## 林晚\n绘图员。\n")
    _write(tmp_path / "canon" / "伏笔.md", "# 伏笔\n\n- F1 笔迹：第1章埋。\n")

    r = build_chat_materials(tmp_path, None)
    keys = {i["key"] for i in r["items"] if i["included_chars"]}
    assert {"master", "volume", "card:第01章", "setting", "characters", "foreshadow"} <= keys
    assert r["included_count"] >= 6
    assert "### 总纲" in r["text"] and "### 章纲卡" in r["text"]

    off = build_chat_materials(tmp_path, None, disabled=["setting"])
    assert next(i for i in off["items"] if i["key"] == "setting")["included_chars"] == 0
    assert "### 设定" not in off["text"]


def test_card_target_normalized_to_canonical_path():
    from server.services.chat_service import normalize_proposal

    p = normalize_proposal({"op": "write_outline", "target": "outlines/第01章章纲.md", "content": "x", "reason": ""})
    assert p["target"] == "outlines/02_章纲卡/第01章.md"
    assert p["normalized_from"] == "outlines/第01章章纲.md"
    q = normalize_proposal({"op": "write_outline", "target": "outlines/总纲.md", "content": "x", "reason": ""})
    assert q["target"] == "outlines/总纲.md"


def test_archive_build_writes_traceable_files(tmp_path: Path):
    from server.services.archive_build_service import build_archive
    from server.services.archive_service import build_chapter_archive, build_whole_archive

    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n光明照相馆，二楼暗房。\n\n## 道具\n底片、登记簿。\n")
    _write(tmp_path / "canon" / "角色.md", "# 角色\n\n## 林晚\n26，绘图员。\n\n## 陈伯\n老街店主。\n")
    _write(tmp_path / "canon" / "伏笔.md", "# 伏笔\n\n- F1 第三种笔迹：第1章埋，第3章揭归属——状态：待回收。\n")
    _write(tmp_path / "chapters" / "第01章.md", "林晚走进暗房，看见一张底片。\n\n她把底片放进抽屉。\n")
    _write(tmp_path / "chapters" / "第02章.md", "第二天，陈伯来到照相馆。\n\n林晚问起周小满。\n")
    _write(tmp_path / "chapters" / "第03章.md", "夜里，林晚在暗房冲洗底片。\n\n第三种笔迹出现了。\n")

    r = build_archive(tmp_path)
    assert r["chapters"] == 3
    assert (tmp_path / "canon" / "chapter_cast_第03章.md").is_file()
    mem = json.loads((tmp_path / "canon" / "memory.json").read_text(encoding="utf-8"))
    ch1 = mem["items"][0]
    text1 = (tmp_path / "chapters" / "第01章.md").read_text(encoding="utf-8")
    assert ch1["source"]["sha256"] == hashlib.sha256(text1.encode("utf-8")).hexdigest()
    assert ch1["source"]["path"] == "chapters/第01章.md"

    whole = build_whole_archive(tmp_path)
    assert all(whole["counts"][k] > 0 for k in ("现状", "随章变化", "数值"))
    ch3 = build_chapter_archive(tmp_path, 3)
    assert not ch3["empty"]
    assert {"梗概", "状态", "位置", "伏笔"} <= {s["tag"] for s in ch3["sections"]}
