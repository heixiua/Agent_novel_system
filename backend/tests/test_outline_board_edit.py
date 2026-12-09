"""卷纲编辑入口：board 必须给出卷纲文件相对路径，且保存只写这一份。"""
from __future__ import annotations

from pathlib import Path


def _content_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def test_outline_board_volume_exposes_editable_volume_path(client, auth, book):
    bid = book["id"]
    root = _content_root(client, auth, bid)
    rel = "01_大纲与规划/卷纲_第1卷.md"
    _write(root / "outlines" / rel, "# 第 1 卷卷纲\n\n## 卷目标\n先把旧账翻过来。")
    _write(root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md", "# 卷弧\n\n### 弧1：旧账（第1–10章）")

    board = client.get(f"/api/books/{bid}/outlines/board", headers=auth)
    assert board.status_code == 200, board.text
    vols = board.json()["volumes"]
    v1 = next(v for v in vols if v["volume_no"] == 1)
    assert v1["rel_path"] == rel
    assert "先把旧账翻过来" in v1["expand_content"]

    # 模拟「编辑卷纲」弹窗保存：写回同一相对路径，读回必须一致
    new_text = "# 第 1 卷卷纲\n\n## 卷目标\n旧账翻过来，规矩不改。\n"
    saved = client.patch(f"/api/books/{bid}/outlines?rel_path={rel}", headers=auth, json={"text": new_text})
    assert saved.status_code == 200, saved.text
    assert (root / "outlines" / rel).read_text(encoding="utf-8") == new_text
    assert saved.json()["item"]["rel_path"] == rel
