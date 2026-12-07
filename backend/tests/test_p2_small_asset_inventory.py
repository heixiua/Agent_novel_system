"""补漏收口 B 项 · asset_inventory.py 路径收口（dist80 / 2026-12-07）。

只验证：书库/配置从 paths.PATHS 唯一出口取，旧 02_书库 / 03_配置 不再出现在源码。
CLI `--save` 的书数/日志落点由本轮手工证据覆盖（不把真实 library 写进 pytest）。
"""
from __future__ import annotations

from pathlib import Path


def test_asset_inventory_uses_paths_library_and_books_json():
    import asset_inventory as ai
    from paths import PATHS

    assert ai.BOOKS == PATHS.library
    assert ai.CONFIG == PATHS.books_json

    cfg = ai._cfg()
    assert "我在南梁写死法" in cfg["books"]
    assert "除名碑" in cfg["books"]


def test_asset_inventory_source_has_no_old_layout_literals():
    src = Path(__file__).resolve().parents[2] / "engine" / "asset_inventory.py"
    text = src.read_text(encoding="utf-8")
    assert "02_书库" not in text
    assert "03_配置" not in text
    assert "PATHS.library" in text
    assert "PATHS.books_json" in text
