#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""gen_chapter_cast.py —— 章级在场名单生成器（可复用，替代手写）。

2026-11-25 重构（出资人：闭环不能靠总控事后手动跑）：
  真源顺序改为 **细纲 → continuity（已写完的章）→ 正文兜底**。
  理由是原先从 continuity 取 cast，而 continuity 是"写完的事实账"，用它定"写前的预算"
  既倒因为果，也让新书/重写章永远生成不出名单（continuity 是空的）。
  细纲第 6 节本来就要求作家填 A/B/C 与"本章禁出现"，它才是写前的规划真源。
  闸门（card_gate 第五查）细纲通过后会自动调用本生成器，不需要人记着跑。

用法： python gen_chapter_cast.py --book 我在南梁写死法 --chapter 5
       python gen_chapter_cast.py --book 除名碑 --chapter 5
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
E = pathlib.Path(__file__).resolve().parent  # 01_引擎
BOOKS = E.parent / "02_书库"  # novel_engine/02_书库
BUDGET = {"A": "≤1/3章，可专业场景/伏笔", "B": "≤8段，动作带话", "C": "≤3段，说完就走"}
TIER_ROWS = {"A 主戏": "A", "B 在场且有台词": "B", "C 仅被提及": "C"}
PAREN = re.compile(r"[（(][^）)]{0,30}[）)]")


def find_outline(bd: pathlib.Path, n: int) -> pathlib.Path | None:
    od = bd / "outlines"
    if not od.is_dir():
        return None
    c = sorted(od.rglob(f"细纲_第{n:02d}章.md"))
    return c[0] if c else None


def _names(cell: str, strict: bool = False) -> list[str]:
    """从「沈砚（主角）、顾阿绫」这种格子里抽人名：先去括号备注，再按分隔符切。
    strict=True 用于「本章禁出现」：那里作家会写"阿禾不说话、王劭不在场"这类句子，
    只留 2-4 字、且不含动词性字的纯名字，免得把短语当人名列进名单。"""
    cell = PAREN.sub("", cell or "").strip()
    parts = re.split(r"[、，,／/；;\s]+", cell)
    bad = set("不没未见说用拿算给让把和与及等该需可要须观干预涉及")
    out = []
    for p in parts:
        p = p.strip(" 　·-—。")
        if strict:
            if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", p) and not (set(p) & bad):
                out.append(p)
        elif p and re.fullmatch(r"[\u4e00-\u9fff]{2,6}", p):
            out.append(p)
    return out


def parse_outline(bd: pathlib.Path, n: int) -> dict:
    """解析细纲：四锚点日期/地点 + 第6节 A/B/C 名单 + 本章禁出现。读不到返回 {}。"""
    p = find_outline(bd, n)
    if not p:
        return {}
    txt = p.read_text(encoding="utf-8")
    res = {"path": p.as_posix(), "cast": [], "date": "", "place": "", "forbid": []}
    # 0 四锚点：| date_in_story | 大同十一年·三月十九 |
    for line in txt.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.strip().startswith("|") else []
        if len(cells) >= 2:
            k, v = cells[0], cells[1]
            if k in ("date_in_story", "time_start") and v and not res["date"]:
                res["date"] = v
            if k.startswith("place") and v and not res["place"]:
                res["place"] = v
    # 6 在场名单：| A 主戏 | 沈砚 | ... |
    for line in txt.splitlines():
        m = re.match(r"^\|\s*(A 主戏|B 在场且有台词|C 仅被提及)\s*\|(.*)\|\s*$", line.strip())
        if not m:
            continue
        tier = TIER_ROWS[m.group(1)]
        cells = m.group(2).split("|")
        for name in _names(cells[0] if cells else ""):
            res["cast"].append((name, tier))
    # 本章禁出现
    m = re.search(r"\*\*本章禁出现\*\*[：:]\s*(.+)", txt)
    if m:
        res["forbid"] = _names(m.group(1), strict=True)
    return res


def generate(book: str, n: int, write_current: bool = True, quiet: bool = False) -> int:
    b = BOOKS / book
    cc = json.loads((b / "canon" / "chapter_continuity.json").read_text(encoding="utf-8"))
    chars = json.loads((b / "canon" / "characters.json").read_text(encoding="utf-8"))["characters"]
    valid = {(c.get("name") or c.get("id")) for c in chars}
    tier_of = {(c.get("name") or c.get("id")): c.get("tier", "C") for c in chars}
    ch = (cc.get("chapters") or {}).get(str(n)) or {}

    ol = parse_outline(b, n)
    if ol.get("cast"):
        cast, tier_from_ol = [c for c, _ in ol["cast"]], {c: t for c, t in ol["cast"]}
        src = f"细纲（{pathlib.Path(ol['path']).name}）"
    else:
        cast, tier_from_ol = list(ch.get("cast") or []), {}
        src = "continuity"
    if not cast:
        # 兜底：从正文提已知人名
        txt = ""
        for p in (b / "chapters").rglob(f"第{n:02d}章*.md"):
            txt = p.read_text(encoding="utf-8")
            break
        cast = [name for name in valid if name and name in txt][:8]
        src = "正文兜底"

    date = ol.get("date") or ch.get("date", "—")
    place = ol.get("place") or ch.get("place", "—")
    summary = str(ch.get("summary") or "")[:500] or "（continuity 未登记，按细纲本章三问/场景表）"

    out = [f"# 第{n}章 在场名单 · {book}", "",
           f"日期：{date}  地点：{place}", "",
           "> 本章在场角色+级别+笔墨预算。不在名单的人不许出场。", "",
           f"> 来源：{src}｜闸门细纲通过后自动生成（2026-11-25）", "",
           "| 角色 | 级别 | 本章预算 |", "|---|---|---|"]
    for name in cast:
        # C58（2026-11-26）：原来先取 characters.json 的登记级 tier，再退细纲——
        # 于是全局 A 的角色被「按登记级顶 A」，把本章根本不出场/仅被提及的人拉进 A。
        # 在场性与分级是**本章规划**（细纲 §6），characters.json 只提供档案（有没有这个人）。
        t = tier_from_ol.get(name) or tier_of.get(name, "C")
        tag = "" if name in tier_of else "（未登记）"
        out.append(f"| {name}{tag} | {t} | {BUDGET.get(t, BUDGET['C'])} |")
    if ol.get("forbid"):
        out += ["", "## 本章禁出现", "、".join(ol["forbid"]), ""]
    out += ["", "## 本章势能", summary, ""]

    p = b / "canon" / "chapter_cast.md"
    if write_current:
        p.write_text("\n".join(out), encoding="utf-8")
    hist = b / "canon" / f"chapter_cast_第{n:02d}章.md"
    hist.write_text("\n".join(out), encoding="utf-8")
    if quiet:
        return 0
    cur = "chapter_cast.md（当前）+ " if write_current else ""
    print(f"{book} 第{n}章: {len(cast)}人（源：{src}）→ {cur}{hist.name}（存档）")
    return 0


def generate_all(book: str) -> int:
    """按 continuity 已登记的章批量生成（回填历史章，避免旧章一直报错位）。"""
    b = BOOKS / book
    cc = json.loads((b / "canon" / "chapter_continuity.json").read_text(encoding="utf-8"))
    chs = sorted(int(k) for k in (cc.get("chapters") or {}) if str(k).isdigit())
    if not chs:
        print(f"{book}: continuity 无登记章")
        return 0
    for n in chs:
        generate(book, n, write_current=False)
    print(f"{book}: 已生成/回填 {len(chs)} 章（第{chs[0]}–{chs[-1]}章）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="章级在场名单生成器")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--all", action="store_true", help="按 continuity 已登记章批量回填历史档（不动当前）")
    a = ap.parse_args()
    if a.all:
        return generate_all(a.book)
    if not a.chapter:
        ap.error("需要 --chapter N 或 --all")
    return generate(a.book, a.chapter)


if __name__ == "__main__":
    sys.exit(main())
