# -*- coding: utf-8 -*-
"""book_profile 扩展：章节参数（字数/爽点密度/类型调性）按书配置。

写进 book.json 的 settings 段，缺省值与驿路残影兼容。
"""
import json
import re
import sys
sys.path.insert(0, '.')
import book_context as bc, safe_io

DEFAULTS = {
    # 章节字数区间（纯中文字，不含标点）
    "word_min": 3000,
    "word_max": 4000,
    # 每章最少爽点/钩子数（爽文要 >=1，严肃文学可 0）
    "payoff_per_chapter": 0,
    # 类型调性：tragedy / power-fantasy / suspense / romance / literary
    "tone": "tragedy",
    # 单章允许的最大"静止段落"占比（爽文要低，避免闷）
    "static_ratio_max": 0.3,
}

STYLE_PRESETS = {
    "power-fantasy": {   # 番茄爽文
        "word_min": 2500, "word_max": 3000,
        "payoff_per_chapter": 1, "tone": "power-fantasy",
        "static_ratio_max": 0.15,
    },
    "tragedy": {         # 驿路残影这类
        "word_min": 3000, "word_max": 4000,
        "payoff_per_chapter": 0, "tone": "tragedy",
        "static_ratio_max": 0.3,
    },
    "suspense": {
        "word_min": 3000, "word_max": 3500,
        "payoff_per_chapter": 1, "tone": "suspense",
        "static_ratio_max": 0.2,
    },
}


def get_settings(book: str) -> dict:
    """读本书 settings，缺省补默认值。"""
    try:
        meta = json.loads(bc.meta_path(book).read_text(encoding='utf-8')) \
            if bc.meta_path(book).exists() else {}
    except (json.JSONDecodeError, OSError):
        meta = {}
    s = dict(DEFAULTS)
    s.update(meta.get("settings") or {})
    return s


# 藏拙期（无翻转章）的字数放宽，来自绑定范式 dual-engine 第二节「藏拙期变体」。
# 标准章仍用 book.json 的 word_min/word_max，不全局改数字。
CONCEAL_WORD_MIN = 2200
CONCEAL_WORD_MAX = 2800


def conceal_chapter(book: str, chapter: int) -> bool:
    """本章是否藏拙期。单一事实源 = 该章细纲里的「藏拙期」标记。

    为什么用细纲而不是卷弧章号硬编码：
      V1-A（1-5 章）是本书第一处藏拙期，但换书/换卷后章段会变，
      卷弧本身也没有「藏拙期」标签。细纲由作家按 outline-splitter 出，
      已明确写「藏拙期变体约束: 字数2200-2800」，是最可靠的判据。
    """
    try:
        p = bc.outline_dir(book) / f"细纲_第{int(chapter):02d}章.md"
        if not p.exists():
            return False
        t = p.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    return bool(re.search(r"藏拙期", t))


def chapter_word_range(book: str, chapter: int) -> tuple:
    """返回本章生效的 (min, max, mode)。

    mode: "conceal" 藏拙期 / "standard" 标准章。
    供 cmd_save_chapter 的 warn_length、book_audit.publish_meta 的
    chars_ok、以及打磨判定共用 —— 三处口径统一到这里，不再各读各的。
    """
    s = get_settings(book)
    if conceal_chapter(book, chapter):
        return CONCEAL_WORD_MIN, CONCEAL_WORD_MAX, "conceal"
    return int(s.get("word_min") or 0), int(s.get("word_max") or 99999), "standard"


def apply_preset(book: str, preset: str) -> dict:
    """套用风格预设并写进 book.json。"""
    if preset not in STYLE_PRESETS:
        raise ValueError(f"未知预设 {preset}（可选 {list(STYLE_PRESETS)}）")
    p = bc.meta_path(book)
    meta = json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
    meta.setdefault("settings", {}).update(STYLE_PRESETS[preset])
    meta["settings"]["preset"] = preset
    safe_io.write_text_atomic(p, json.dumps(meta, ensure_ascii=False, indent=1),
                              mark_complete=False)
    return get_settings(book)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    bk = sys.argv[1] if len(sys.argv) > 1 else "驿路残影"
    print(json.dumps(get_settings(bk), ensure_ascii=False, indent=1))
