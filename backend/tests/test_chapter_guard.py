"""建章防覆盖：索引缺、磁盘有内容时绝不清空正文。

用户实测现场：「点添加章节没反应 / 说第1章已存在 / 但又看不到第一章」。
根因是 assets 接口 500 拖垮整页加载，但顺带暴露了这条更危险的路径：
create_chapter 只查 DB 索引，不查磁盘，一旦索引落后就会把已有正文覆盖成空。
"""
from __future__ import annotations

from pathlib import Path


def _content_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def test_create_chapter_refuses_to_overwrite_existing_file(client, auth, book):
    bid = book["id"]
    root = _content_root(client, auth, bid)
    p = root / "chapters" / "第03章.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# 已有的第三章\n\n这段不能被覆盖。\n", encoding="utf-8")

    # DB 里没有第 3 章索引 → 走到磁盘检查
    r = client.post(f"/api/books/{bid}/chapters", json={"number": 3, "title": "", "text": ""}, headers=auth)
    assert r.status_code == 409, r.text
    assert "重建索引" in r.json()["detail"]
    # 正文原封不动
    assert "这段不能被覆盖" in p.read_text(encoding="utf-8")


def test_create_chapter_allows_filling_empty_file(client, auth, book):
    """0 字节占位文件不算内容，允许写入（否则空章永远建不了）。"""
    bid = book["id"]
    root = _content_root(client, auth, bid)
    p = root / "chapters" / "第04章.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("", encoding="utf-8")

    r = client.post(f"/api/books/{bid}/chapters", json={"number": 4, "title": "空章", "text": "正文来了"}, headers=auth)
    assert r.status_code == 200, r.text
    assert p.read_text(encoding="utf-8") == "正文来了"
