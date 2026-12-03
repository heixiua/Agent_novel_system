"""基础设施 · 路径与常量

所有路径解析的唯一出口。别处不许自己拼路径。
"""
from __future__ import annotations
from pathlib import Path

# workbench/
HERE = Path(__file__).resolve().parent.parent
# Replicate_anything/
ROOT = HERE.parent

ENG_ROOT = ROOT / "novel_engine_local"
BOOKS = ENG_ROOT / "02_书库"
GATE = ENG_ROOT / "01_引擎" / "gates" / "gate.py"

# 宪法目录（2026-11-29 定的，备份/导出不许放 workbench 里）
ARCHIVE = ENG_ROOT / "98_归档" / "工作稿备份"
EXPORT = ENG_ROOT / "98_归档" / "导出"
AUDIT = ENG_ROOT / "06_日志" / "save_audit.jsonl"
PENDING_ASSETS = ENG_ROOT / "98_归档" / "资产草稿待审"

# 静态资源（前端）
STATIC = HERE

CHAPTER_DIR = "chapters"
OUTLINE_DIR = "outlines"
CANON_DIR = "canon"


def book_dir(book: str) -> Path:
    return BOOKS / book


def chapter_path(book: str, n: int) -> Path:
    """章节正文路径。文件名格式 第NN章.md"""
    return book_dir(book) / CHAPTER_DIR / f"第{n:02d}章.md"


def outlines_dir(book: str) -> Path:
    return book_dir(book) / OUTLINE_DIR


def canon_dir(book: str) -> Path:
    return book_dir(book) / CANON_DIR


def resolve_chapter(book: str, n: int) -> Path | None:
    """找到章节文件（兼容 第N章.md 与 第NN章.md 两种命名）。"""
    d = book_dir(book) / CHAPTER_DIR
    for pat in (f"第{n:02d}章.md", f"第{n}章.md"):
        p = d / pat
        if p.is_file():
            return p
    # 兜底：模糊匹配
    if d.is_dir():
        for p in d.glob(f"第*{n}章*.md"):
            return p
    return None


def target_path(book: str, n: int, target: str) -> Path:
    """保存目标：work=工作稿 / final=定稿归档 / export=导出副本。"""
    if target == "final":
        return ARCHIVE / book / f"第{n:02d}章.定稿.md"
    if target == "export":
        return EXPORT / book / f"第{n:02d}章.md"
    return chapter_path(book, n)
