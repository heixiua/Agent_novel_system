#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""foreshadow_check.py —— 第 28 查：伏笔真源的结构与章号口径（2026-11-26 新增）。

只抓「不许」，不判「好不好看」：
  P1（真硬伤，不可放行）
    - foreshadow.json 缺失 / 无 items
    - id 缺失或重复
    - identity_secret 缺 planned_recover_chapter（该类型定义就是「要求回收」）
    - planned_recover_chapter < planted_chapter（回收在埋设之前）
    - single_beat 带 planned_recover_chapter（该类型「禁止回收」）
    - 条目章号超出全书总章数（全书 = volumes × chapters_per_volume）
    - highlight_chapters 含超出总章数的章号
  P2（交人，不拦）
    - 书配置缺 volumes/total_chapters → 越界无法判（不是「通过」，是「没基准」）
    - through_object 带 planned_recover_chapter（口径：不要求回收）
    - 回收点所在卷尚无卷纲（回收点落在没有卷纲支撑的区间）

范围：
  --chapter N  只判与第 N 章有关的条目（planted_chapter==N 或 N 在 highlight_chapters 里），
               保证「本章埋的线烂尾」能当场拦，又不让远卷问题误伤当前章。
  --book-only  全量判（书级审计用；selfcheck 走 collect(book, None) 同一份逻辑）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

HERE = Path(__file__).resolve().parent          # gates/checks
GATES = HERE.parent                             # gates
ENGINE = GATES.parent                           # 01_引擎
SYS = ENGINE.parent                             # novel_engine
BOOKS = PATHS.library
CFG = PATHS.books_json


def _jl(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def book_cfg(book: str) -> dict:
    d = _jl(CFG, {}) or {}
    for k in ("books", "书库", "items"):
        v = d.get(k)
        if isinstance(v, dict) and book in v:
            return v[book] or {}
        if isinstance(v, list):
            for x in v:
                if isinstance(x, dict) and x.get("name") == book:
                    return x
    if book in d:
        return d[book] or {}
    return {}


def total_chapters(book: str) -> tuple[int | None, str]:
    """全书总章数。优先 total_chapters，其次 volumes × chapters_per_volume。"""
    c = book_cfg(book)
    tot = c.get("total_chapters")
    if isinstance(tot, int) and tot > 0:
        return tot, "total_chapters"
    v, pv = c.get("volumes"), c.get("chapters_per_volume")
    if isinstance(v, int) and v > 0 and isinstance(pv, int) and pv > 0:
        return v * pv, f"volumes{v}×chapters_per_volume{pv}"
    return None, "未配置 volumes/total_chapters"


def covered_volumes(book: str) -> int:
    """已有卷纲/卷弧覆盖到的最大卷号。没有则 0。

    2026-11-26 修（假红）：原来只认文件名 `卷纲_第N卷.md`，碰上合并文件
    `卷纲_第2–6卷.md` 就完全看不见——第 2–6 卷卷纲已经写完并落盘，闸门仍报
    「现有卷纲至第1卷」，四条 FS_RECOVER_NO_OUTLINE 天天挂着。判据要认内容，
    不能只认一种文件命名：
      · 文件名 `卷纲_第N卷.md` / `卷弧_第N卷.md` → N
      · 文件名形如 `卷纲_第2–6卷.md`（区间式）→ 取区间右端
    """
    d = BOOKS / book / "outlines"
    mx = 0
    for p in d.rglob("卷*_第*.md"):
        name = p.name
        m = re.search(r"卷[纲弧]_第\s*(\d+)\s*[–—~-]\s*(\d+)\s*卷", name)
        if m:
            mx = max(mx, int(m.group(2)))
            continue
        m = re.search(r"卷[纲弧]_第\s*(\d+)\s*卷", name)
        if m:
            mx = max(mx, int(m.group(1)))
    return mx


def collect(book: str, chapter: int | None = None) -> tuple[list[dict], int]:
    """跑判定，返回 (issues, 已判条目数)。chapter=None 时全量判（书级）。"""
    book_only = chapter is None
    fp = BOOKS / book / "canon" / "foreshadow.json"
    issues: list[dict] = []
    if not fp.is_file():
        issues.append({"level": "P1",
                       "msg": "FS_SOURCE_MISSING canon/foreshadow.json 不存在——伏笔无真源，所有伏笔检查都不能当通过"})
        return issues, 0
    d = _jl(fp, {}) or {}
    items = d.get("items") or []
    if not items:
        issues.append({"level": "P1", "msg": "FS_SOURCE_EMPTY foreshadow.json 的 items 为空"})
        return issues, 0

    tot, tot_src = total_chapters(book)
    if tot is None:
        issues.append({"level": "P2",
                       "msg": f"FS_NO_TOTAL 书配置缺全书章数（{tot_src}）→ 章号越界这一类判不了（是没基准，不是通过）"})
    pv = book_cfg(book).get("chapters_per_volume")
    cov = covered_volumes(book)

    ids: dict[str, int] = {}
    checked = 0
    for x in items:
        if not isinstance(x, dict):
            continue
        fid = str(x.get("id") or "").strip()
        kind = str(x.get("kind") or x.get("type") or "").strip()
        plant = x.get("planted_chapter")
        rec = x.get("planned_recover_chapter")
        hl = x.get("highlight_chapters") or []

        in_scope = book_only
        if not in_scope:
            in_scope = (isinstance(plant, int) and plant == chapter) or \
                       (isinstance(hl, list) and chapter in hl)
        if not in_scope:
            continue

        if not fid:
            issues.append({"level": "P1", "msg": f"FS_NO_ID 有条目缺 id（第{plant}章 planted）"})
            continue
        ids[fid] = ids.get(fid, 0) + 1
        if ids[fid] == 2:
            issues.append({"level": "P1", "msg": f"FS_DUP_ID {fid} 重复出现——真源里同一 id 只能有一条"})

        if kind == "identity_secret" and not isinstance(rec, int):
            issues.append({"level": "P1",
                           "msg": f"FS_NO_RECOVER {fid}（identity_secret）缺 planned_recover_chapter——该类型定义就是要求回收"})
        if isinstance(rec, int) and isinstance(plant, int) and rec < plant:
            issues.append({"level": "P1", "msg": f"FS_RECOVER_BEFORE_PLANT {fid} 回收章 {rec} 早于埋设章 {plant}"})
        if kind == "single_beat" and isinstance(rec, int):
            issues.append({"level": "P1",
                           "msg": f"FS_SINGLE_HAS_RECOVER {fid}（single_beat）带了 planned_recover_chapter——该类型禁止回收"})
        if kind == "through_object" and isinstance(rec, int):
            issues.append({"level": "P2",
                           "msg": f"FS_THROUGH_HAS_RECOVER {fid}（through_object）带了回收章 {rec}——口径是不要求回收，确认是否有意"})

        if tot:
            for lbl, v in (("planted_chapter", plant), ("planned_recover_chapter", rec)):
                if isinstance(v, int) and v > tot:
                    issues.append({"level": "P1", "msg": f"FS_OVER_TOTAL {fid} {lbl}={v} 超出全书 {tot} 章（{tot_src}）"})
            over_hl = [h for h in hl if isinstance(h, int) and h > tot]
            if over_hl:
                issues.append({"level": "P1", "msg": f"FS_OVER_TOTAL {fid} highlight_chapters 含 {over_hl} 超出全书 {tot} 章"})

        if book_only and isinstance(rec, int) and isinstance(pv, int) and pv > 0 and cov:
            vol = (rec - 1) // pv + 1
            if vol > cov:
                issues.append({"level": "P2",
                               "msg": f"FS_RECOVER_NO_OUTLINE {fid} 回收点第{vol}卷（第{rec}章）尚无卷纲（现有卷纲至第{cov}卷）——回收点没有落地支撑"})
        checked += 1
    return issues, checked


def report(a, issues, checked) -> int:
    p1 = sum(1 for x in issues if x["level"] == "P1")
    p2 = sum(1 for x in issues if x["level"] == "P2")
    for x in issues:
        print(f"  [{x['level']}] {x['msg']}")
    scope = "全书" if a.book_only else f"第{a.chapter}章相关"
    if not issues:
        print(f"  · {scope}伏笔 {checked} 条：结构与章号口径无硬伤")
    else:
        print(f"  · {scope}伏笔 {checked} 条，问题 {len(issues)} 项")
    print(f"合计 P1: {p1}  P2: {p2}（P1=结构/章号硬伤；P2=口径待确认/无卷纲/无基准）")
    if getattr(a, "json", False):
        print(json.dumps({"p0": 0, "p1": p1, "p2": p2, "issues": issues}, ensure_ascii=False))
    return 2 if p1 else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--book-only", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.chapter is None:
        a.book_only = True
    issues, checked = collect(a.book, None if a.book_only else a.chapter)
    return report(a, issues, checked)


if __name__ == "__main__":
    sys.exit(main())
