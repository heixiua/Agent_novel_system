"""装配上下文：7 块 → 13 块（2026-12-08）。

锁住新补的六块真源：世界观 / 总纲 / 卷纲 / 卷弧 / 风格范式+正面样本 / clock。
旧书兼容：只有 `总纲_第1卷.md` 时当总纲读，卷纲不重复喂同一份。
"""
from pathlib import Path


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def test_context_has_new_blocks(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _write(root / "outlines" / "01_大纲与规划" / "世界观设定.md", "# 世界观\n\n## 一、力量体系\n炼气五档")
    _write(root / "outlines" / "01_大纲与规划" / "总纲_定稿.md", "# 总纲\n\n## 二、核心冲突引擎\n丹堂要灭口")
    _write(root / "outlines" / "01_大纲与规划" / "卷纲_第1卷.md", "# 第 1 卷卷纲\n\n## 弧表\n弧1｜废丹｜第1–30章")
    _write(root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md", "# 卷弧\n\n### 弧1：废丹（第1–30章）")
    _write(root / "bible" / "风格范式.md", "# 风格\n\n短句，数据化")
    _write(root / "materials" / "正面样本.md", "# 正面样本\n\n他先看账，再看人")
    _write(root / "canon" / "clock.md", "# 时间线\n\n第1章清晨，陆簿评不知道账册被烧")

    ctx = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()
    assert ctx["ok"] is True
    by = {p["label"]: p for p in ctx["parts"]}
    labels = list(by)
    assert any(x.startswith("世界观设定") for x in labels), labels
    assert any(x.startswith("总纲") for x in labels), labels
    assert any(x.startswith("卷纲") for x in labels), labels
    assert any(x.startswith("卷弧") for x in labels), labels
    assert any(x.startswith("风格范式与正面样本") for x in labels), labels
    assert any(x.startswith("时间线与信息差") for x in labels), labels
    for key in labels:
        if key.startswith(("世界观设定", "总纲", "卷纲", "卷弧", "风格范式", "时间线")):
            assert by[key]["bytes"] > 0, by[key]
    assert len(ctx["parts"]) >= 13, labels


def test_context_legacy_outline_name_fallback_no_duplicate(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _write(root / "outlines" / "01_大纲与规划" / "总纲_第1卷.md", "# 旧卷纲\n\n## 卷目标\n倒台")
    ctx = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()
    by = {p["label"]: p for p in ctx["parts"]}
    out = next(v for k, v in by.items() if k.startswith("总纲"))
    assert "旧卷纲" in out["text"]
    vol = next(v for k, v in by.items() if k.startswith("卷纲"))
    assert vol["bytes"] == 0, "同一份 总纲_第1卷.md 不能在总纲与卷纲里重复喂"
