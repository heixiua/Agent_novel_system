# -*- coding: utf-8 -*-
"""book_profile 扩展：章节参数（字数/爽点密度/类型调性）按书配置。

写进 book.json 的 settings 段，缺省值与驿路残影兼容。
"""
import json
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
