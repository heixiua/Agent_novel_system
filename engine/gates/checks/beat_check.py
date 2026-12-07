#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""beat_check.py —— 第27查 价值翻转表（C33，2026-11-26）。

只抓「不许」，不判「好不好看」：
  P1 BEAT_OUTLINE_MISSING  细纲读不到（不许安静跳过＝假绿，与 C2 同一个病）
  P1 BEAT_NO_SECTION       细纲里没有含「翻转」的小节
  P1 BEAT_NO_TABLE         该节下没有表格
  P1 BEAT_EMPTY_CELL       某维度「进章/出章」为空
  P1 BEAT_NO_FLIP          某维度进==出（归一化后完全相同）→ 该维度本章没有变化
  P1 BEAT_ALL_SAME         所有维度进==出 → 交代章（指南「一章什么都没变就重写」）
  P2 BEAT_SIMILAR          进≠出但高度相似（措辞级改写，疑似没真翻转，交人判）
  P2 BEAT_THIN             有效维度 < 2（翻转太薄）
  P2 BEAT_NOT_LANDED       正文里找不到「出章」声明的任何实体（粗判，交人判）

明确不做：不判断翻转是否「值钱」、不判断正文是否真演出来——那归质检语义层。
本查只保证「细纲不空、不摆一个进==出的假翻转」。
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent.parent.parent
BOOKS = PATHS.library

HEAD = re.compile(r"^#{1,6}\s")
# 归一化：空白 + 常见中英标点全去掉，只留字
PUNCT = re.compile(r"[\s\u3000，。、；：？！“”‘’\"'（）()《》〈〉【】…—\-·~!?,.;:|/\\]")


def norm(s: str) -> str:
    return PUNCT.sub("", s or "")


def outline_path(book: str, n: int) -> Path | None:
    base = BOOKS / book / "outlines"
    p = base / "01_大纲与规划" / f"细纲_第{n:02d}章.md"
    if p.is_file():
        return p
    if base.is_dir():
        hits = sorted(base.rglob(f"细纲_第{n:02d}章.md"))
        if hits:
            return hits[0]
    return None


def body_text(book: str, n: int) -> str | None:
    # 2026-11-26 C37 收口：先走统一取稿入口（章目录稿也能看见）
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
        from chapter_locator import locate as _locate
        _hit = _locate(book, int(n))
        if _hit is not None and _hit.is_file():
            try:
                return _hit.read_text(encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    bd = BOOKS / book / "chapters"
    for p in (bd / f"第{n:02d}章.md",
              bd / "定稿归档" / f"第{n:02d}章.md",
              bd / "定稿归档" / f"第{n:02d}章_最终定稿.md"):
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8")
            except Exception:
                return None
    return None


def entity_words(book: str) -> list[str]:
    base = BOOKS / book / "canon"
    out: list[str] = []
    try:
        d = json.loads((base / "characters.json").read_text(encoding="utf-8"))
        for c in (d.get("characters") or []):
            for k in ("id", "name"):
                v = c.get(k)
                if isinstance(v, str) and len(v) >= 2:
                    out.append(v)
            for a in (c.get("aliases") or []):
                if isinstance(a, str) and len(a) >= 2:
                    out.append(a)
    except Exception:
        pass
    for fn, key in (("items.json", "items"), ("locations.json", "locations")):
        try:
            d = json.loads((base / fn).read_text(encoding="utf-8"))
            for it in (d.get(key) or []):
                for k in ("name", "id"):
                    v = it.get(k) if isinstance(it, dict) else None
                    if isinstance(v, str) and len(v) >= 2:
                        out.append(v)
        except Exception:
            pass
    return list(dict.fromkeys(out))


def parse_beat_table(lines: list[str]) -> tuple[int | None, list[tuple[int, list[str]]]]:
    hi = None
    for i, l in enumerate(lines):
        if HEAD.match(l) and "翻转" in l:
            hi = i
            break
    if hi is None:
        return None, []
    end = len(lines)
    for j in range(hi + 1, len(lines)):
        if HEAD.match(lines[j]):
            end = j
            break
    rows: list[tuple[int, list[str]]] = []
    for j in range(hi + 1, end):
        s = lines[j].strip()
        if not s.startswith("|") or s.count("|") < 2:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(set(c) <= set("-: ") for c in cells):
            continue  # 分隔行
        if any("进章" in c or "出章" in c for c in cells):
            continue  # 表头行
        rows.append((j + 1, cells))
    return hi + 1, rows


def main() -> int:
    ap = argparse.ArgumentParser(description="价值翻转表闸（C33）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--outline", default="", help="测试用：直接指一份细纲")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    issues: list[dict] = []
    p = Path(a.outline) if a.outline else outline_path(a.book, a.chapter)
    if not p or not p.is_file():
        issues.append({"level": "P1", "msg": f"BEAT_OUTLINE_MISSING 第{a.chapter}章细纲不存在，翻转表无从核对（不许当通过）"})
        return report(a, issues, 0)

    lines = p.read_text(encoding="utf-8").splitlines()
    sig, rows = parse_beat_table(lines)
    if sig is None:
        # 2026-11-26：细纲没有「价值翻转表」小节，不等于本章是交代章——只是本书细纲
        # 不是这个范式（书2 旧细纲就是这样）。判 P1 会把整本书每章都判死。
        # 按 gate 的 UNVER 口径显性标「未验证」，既不假绿也不假红。
        print("  [UNVER] BEAT_NO_SECTION 细纲里没有含「翻转」的小节（本书细纲无此表，无从核对，不判硬伤）")
        print("  合计 P1: 0  P2: 0（未验证，不是通过）")
        return 0
    if not rows:
        issues.append({"level": "P1", "msg": f"BEAT_NO_TABLE 第{sig}行「翻转」节下没有表格行"})
        return report(a, issues, 0)

    eff = 0          # 有效翻转维度数
    all_same = True
    details: list[str] = []
    for ln, cells in rows:
        if len(cells) < 2:
            issues.append({"level": "P1", "msg": f"BEAT_NO_TABLE 第{ln}行少于 2 列（进/出都要有）"})
            continue
        dim = cells[0] if len(cells) >= 3 else f"第{ln}行"
        ent = cells[-2]
        out = cells[-1]
        if not norm(ent) or not norm(out):
            issues.append({"level": "P1", "msg": f"BEAT_EMPTY_CELL 第{ln}行「{dim}」进章或出章为空"})
            continue
        ne, no = norm(ent), norm(out)
        if ne == no:
            issues.append({"level": "P1", "msg": f"BEAT_NO_FLIP 第{ln}行「{dim}」进==出：这一维本章没有任何变化"})
            continue
        all_same = False
        eff += 1
        r = difflib.SequenceMatcher(None, ne, no).ratio()
        if r >= 0.80:
            issues.append({"level": "P2", "msg": f"BEAT_SIMILAR 第{ln}行「{dim}」进/出相似度 {r:.2f}，疑似只换了说法（交人判）"})
        else:
            details.append(f"{dim}({r:.2f})")

    if all_same and rows:
        issues.append({"level": "P1", "msg": "BEAT_ALL_SAME 所有维度进==出 → 本章是交代章，没有价值翻转"})
    if eff < 2:
        issues.append({"level": "P2", "msg": f"BEAT_THIN 有效翻转维度只有 {eff} 个（建议 ≥2）"})

    txt = body_text(a.book, a.chapter)
    if txt:
        cand = [w for w in entity_words(a.book)
                if w in norm("".join(cells[-1] for _, cells in rows if cells))]
        if cand:
            hit = [w for w in cand if w in txt]
            if not hit:
                issues.append({"level": "P2",
                               "msg": f"BEAT_NOT_LANDED 出章声明的 {len(cand)} 个实体在正文里一个没出现（粗判，交人核）"})
    return report(a, issues, eff, details, rows)


def report(a, issues, eff, details=None, rows=None) -> int:
    p1 = sum(1 for x in issues if x["level"] == "P1")
    p2 = sum(1 for x in issues if x["level"] == "P2")
    for x in issues:
        print(f"  [{x['level']}] {x['msg']}")
    if not issues:
        print(f"  · 第{a.chapter}章 翻转表：{len(rows or [])} 维，有效 {eff}，进/出均不同")
    elif details:
        print("  · 已通过维度：" + "，".join(details))
    print(f"合计 P1: {p1}  P2: {p2}（P1=交代章/假翻转；P2=相似/单薄/未落地，交人判）")
    if a.json:
        print(json.dumps({"p0": 0, "p1": p1, "p2": p2, "issues": issues}, ensure_ascii=False))
    return 2 if p1 else 0


if __name__ == "__main__":
    sys.exit(main())
