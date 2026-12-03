# -*- coding: utf-8 -*-
"""word_range_guard.py —— 字数口径的**唯一判据实现**（2026-11-26，第三次同类问题固化）。

为什么要抽出来：同一套「四位数区间 ≠ books.json word_range 就报」的正则，
先写在 card_gate（派卡前拦细纲），又写在 selfcheck（全库活口径哨兵），
两边各抓一遍、各修一次假阳性（`2000-20000` 被切成 `2000-2000`）。
第三次再抄就是第四份 —— 索性只留一份，两个消费方都调这里。

对外：
    get_range(book) -> (lo, hi) | None          读 03_配置/books.json
    find_drift(text, wr) -> [(行号, 原文, 说明)]  扫文本里的字数区间
    scan_files(book, paths) -> [(相对路径, 行号, 原文)]  按书批量扫

判据（写死，不要再在别处改）：
  · 只认「两个四位数」的区间，两端都不许粘连更多数字（`2000-20000` 是上下文预算，不是单章字数）；
  · 数值须落在 1500—4500（章号区、年份自然排除）；
  · 行内含 作废/勿再/不再/停用/旧口径/历史口径/已停/是错的/更正/已纠/纠正 → 豁免（那是在声明旧数无效）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

try:
    from paths import PATHS  # type: ignore
    CFG = PATHS.books_json
except Exception:  # noqa: BLE001  兜底（独立运行）
    ENGINE = Path(__file__).resolve().parent
    ROOT = ENGINE.parent
    CFG = ROOT / "engine" / "config" / "books.json"

RANGE_RE = re.compile(r"(?<!\d)(\d{4})(?!\d)\s*[–\-—~～至到]\s*(\d{4})(?!\d)")
VOID_RE = re.compile(r"作废|勿再|不再|停用|旧口径|历史口径|已停|是错的|更正|已纠|纠正")


def get_range(book: str) -> tuple[int, int] | None:
    try:
        cfg = json.loads(CFG.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    wr = ((cfg.get("books") or {}).get(book) or {}).get("word_range")
    if wr and len(wr) == 2:
        return int(wr[0]), int(wr[1])
    return None


def find_drift(text: str, wr: tuple[int, int]) -> list[tuple[int, str, str]]:
    """返回 [(行号, 命中原文, 说明)]。wr 为 books.json 的 word_range。"""
    out = []
    for ln, line in enumerate(text.splitlines(), 1):
        if VOID_RE.search(line):
            continue
        for m in RANGE_RE.finditer(line):
            x, y = int(m.group(1)), int(m.group(2))
            if not (1500 <= x <= 4500 and 1500 <= y <= 4500):
                continue
            if (x, y) != wr:
                out.append((ln, m.group(0), f"≠ books.json {wr[0]}—{wr[1]}"))
    return out


def scan_files(book: str, paths: list[Path]) -> list[tuple[str, int, str]]:
    wr = get_range(book)
    if not wr:
        return []
    rows = []
    for p in paths:
        try:
            if not p.is_file():
                continue
            t = p.read_text(encoding="utf-8")
        except OSError:
            continue
        for ln, hit, why in find_drift(t, wr):
            rows.append((_rel(p, book), ln, f"{hit} {why}"))
    return rows


def _rel(p: Path, book: str) -> str:
    for base in (BOOKS / book, ROOT):
        try:
            return p.relative_to(base).as_posix()
        except ValueError:
            continue
    return p.as_posix()


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    bk = sys.argv[1] if len(sys.argv) > 1 else ""
    print("word_range:", get_range(bk))
    print("自测 find_drift('正文 2600–3100 字') ->", find_drift("正文 2600–3100 字", (2200, 2500)))
    print("自测 豁免('旧口径 2600—3100 作废') ->", find_drift("旧口径 2600—3100 作废", (2200, 2500)))
    print("自测 预算('2000-20000字') ->", find_drift("读前 N 章 2000-20000字", (2200, 2500)))
