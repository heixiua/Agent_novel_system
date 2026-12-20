"""旧书具体物不得残留在通用 prompt/风格库（防止新书复刻旧书）。

背景：2026-12-20 全盘审查 G-02 发现 9 个文件 11 处旧书专名（三斗/王氏/薄纸…）
作为示例注入，模型照抄导致"开新书还是一样的内容"。本测试把清理做成机检（T1/T7）。

规则：通用 prompt 里不许出现旧书《考成簿》的专有名词。
例外：允许在"明确标注为旧书示例/历史说明"的文档里出现——但本测试只扫通用 prompt 目录。
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROMPT_DIR = ROOT / "backend/server/prompting/prompts"
STYLE_LIB = ROOT / "backend/server/prompting/style_library.py"

# 旧书《考成簿》的专名（不是通用网文词）
OLD_BOOK_TERMS = [
    "三斗", "二钱一分", "王氏", "周砚", "朱字", "秋税册", "第九页",
    "薄纸", "工票", "手背", "案角", "暗记", "空白纸", "考成簿",
]

def _scan_files():
    files = list(PROMPT_DIR.glob("*.md")) + [STYLE_LIB]
    return [f for f in files if f.exists()]

def test_no_old_book_terms_in_general_prompts():
    hits = []
    for f in _scan_files():
        text = f.read_text(encoding="utf-8", errors="replace")
        for term in OLD_BOOK_TERMS:
            if term in text:
                # 记录行号便于定位
                for i, line in enumerate(text.splitlines(), 1):
                    if term in line:
                        hits.append(f"{f.relative_to(ROOT)}:{i} 含「{term}」")
    assert not hits, "通用 prompt/风格库残留旧书专名（会引导新书复刻旧书）：\n" + "\n".join(hits[:30])
