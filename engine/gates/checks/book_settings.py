# -*- coding: utf-8 -*-
"""book_profile 扩展：章节参数（字数/爽点密度/类型调性）按书配置。

写进 book.json 的 settings 段，缺省值与驿路残影兼容。
"""
import json
import re
import sys
from pathlib import Path
_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc, safe_io

CJK = re.compile(r"[一-鿿]")


def body_lines(text: str) -> list:
    """正文行（唯一口径）：剔除空行、`#` 标题、`写作元信息` 行、`>` 引用行。

    2026-11-18 统一：此前同一章算出三个字数——全文粗算 3025（含标题与元信息）、
    戏检 2994、可读性 3025，差的那三十来字正是「# 第1章」和「写作元信息｜…」两行。
    **判据只许有一个源**，三个消费方（prose_quota / readability / publish_meta）都走这里。
    """
    out = []
    for l in text.splitlines():
        s = l.strip()
        if not s or s.startswith("#") or s.startswith("写作元信息") or s.startswith(">"):
            continue
        out.append(s)
    return out


def count_hanzi(text: str) -> int:
    """正文汉字数（不含标点、不含标题与元信息）。所有字数判定只认这个数。"""
    return sum(len(CJK.findall(x)) for x in body_lines(text))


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


def _books_json_word_range(book: str):
    """唯一字数真源：03_配置/books.json 的 word_range（跨书差异只在这一份）。

    2026-11-26 修（实账）：book.json settings 写 2600/3100，books.json word_range 是
    2200/2500 —— gate 按 books.json 判、book_audit 的 chars_ok 却按 book.json 判，
    同一章在两处被两把尺子量。出资人已批准 2200—2500，故把 books.json 定为一尊：
    这里优先覆盖，book.json 的旧数字只当历史快照，不再生效。
    """
    cfgp = PATHS.books_json
    try:
        cfg = json.loads(cfgp.read_text(encoding="utf-8"))
        r = ((cfg.get("books") or {}).get(book) or {}).get("word_range")
        if r and len(r) == 2:
            return int(r[0]), int(r[1])
    except Exception:  # noqa: BLE001
        return None
    return None


def get_settings(book: str) -> dict:
    """读本书 settings，缺省补默认值。字数上下限以 books.json word_range 为准。"""
    try:
        meta = json.loads(bc.meta_path(book).read_text(encoding='utf-8')) \
            if bc.meta_path(book).exists() else {}
    except (json.JSONDecodeError, OSError):
        meta = {}
    s = dict(DEFAULTS)
    s.update(meta.get("settings") or {})
    wr = _books_json_word_range(book)
    if wr:
        s["word_min"], s["word_max"] = wr
        s["_word_range_source"] = "03_配置/books.json"
    return s


# 藏拙期（无翻转章）的字数放宽，来自绑定范式 dual-engine 第二节「藏拙期变体」。
# 标准章仍用 book.json 的 word_min/word_max，不全局改数字。
#
# 2026-11-16 修（第二本书范式 v1.1）：上限**不许写死**。旧书是 2200-2800，
# 本书 book.json 是 2500-3000 且范式 v1.1 明写「2200-3000，上限不变」——
# 写死 2800 会把 2900 字的合规藏拙期章判成越界，逼作家压字。
# 现在：下限取范式口径 2200，上限跟着本书 word_max 走。
CONCEAL_WORD_MIN = 2200
CONCEAL_WORD_MAX = 2800     # 仅当书没配 word_max 时的兜底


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
        # 上限跟书走：藏拙期只放宽下限，不放宽上限（范式 v1.1 原话「上限不变」）
        return (CONCEAL_WORD_MIN,
                int(s.get("word_max") or CONCEAL_WORD_MAX), "conceal")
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
