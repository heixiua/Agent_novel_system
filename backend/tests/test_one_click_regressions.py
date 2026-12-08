"""一键开书暴露的两个解析回归：合法 JSON 不能被“修补”改坏；foreshadow.json 不能被拼成 canon/canon。"""
from __future__ import annotations

import json
from pathlib import Path


def test_parse_json_loose_keeps_valid_json_intact():
    from server.services.llm_service import parse_json_loose

    raw = json.dumps(
        {
            "title": "夜抄",
            "protagonist": {
                "name": "沈白",
                "voice": "短句，惯说'按例''待我核过'。绝不说'我保证'。",
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    got = parse_json_loose(raw)
    assert isinstance(got, dict)
    assert got["protagonist"]["name"] == "沈白"
    assert "按例" in got["protagonist"]["voice"]


def test_parse_json_loose_repairs_missing_opening_quote():
    """夜抄15 实测：模型把 "role":功能性角色", 的起始引号漏了。"""
    from server.services.llm_service import parse_json_loose

    raw = (
        '{\n'
        '  "characters": [\n'
        '    {\n'
        '      "role":功能性角色",\n'
        '      "description": "死囚"\n'
        '    }\n'
        '  ]\n'
        '}'
    )
    got = parse_json_loose(raw)
    assert isinstance(got, dict), raw
    assert got["characters"][0]["role"] == "功能性角色"


def test_parse_json_loose_repairs_raw_newline_and_object_open():
    """夜抄16 实测：logline 内有裸换行，且 "protagonist": { 被误补逗号。"""
    from server.services.llm_service import parse_json_loose

    raw = (
        '{\n'
        '  "title": "夜抄",\n'
        '  "logline": "第一行。\n'
        '  第二行还没闭合",\n'
        '  "themes": ["知命", "改命"],\n'
        '  "protagonist": {\n'
        '    "name": "宋濯"\n'
        '  }\n'
        '}'
    )
    got = parse_json_loose(raw)
    assert isinstance(got, dict), raw
    assert got["title"] == "夜抄"
    assert got["protagonist"]["name"] == "宋濯"


def test_load_foreshadow_items_reads_canon_foreshadow_json(tmp_path: Path):
    from server.services.canon_sync import load_foreshadow_items

    canon = tmp_path / "canon"
    canon.mkdir()
    (canon / "foreshadow.json").write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "F001",
                        "content": "烧掉的误抄页",
                        "status": "待回收",
                        "planted_chapter": 1,
                    }
                ],
                "stats": {"total": 1},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    items = load_foreshadow_items(tmp_path)
    assert [it["id"] for it in items] == ["F001"]
    assert items[0]["planted_chapter"] == 1
