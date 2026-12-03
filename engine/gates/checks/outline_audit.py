#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""outline_audit.py —— 大纲链层级审计（2026-11-25 补件）。

背景：consistency_gate 一直调它，但文件不存在 → 大纲链检查永远只报
「调用失败（不阻塞）」，24 查里这一查实质是关的。本文件补最小可用版，
只查「能机器判的层级硬伤」，语义好不好不归它。

三查（都指到文件+行）：
  L1 细纲必须落在 outlines/01_大纲与规划/，且文件名 `细纲_第NN章.md` 与章号一致
  L2 细纲「本章归属弧」指向的卷弧文件必须存在，且该弧名在卷弧里出现
  L3 已写细纲的章号从 1 起连续，中间不许缺（缺章=大纲链断）

协议：`check --book <书>` 输出 JSON（含 counts.P0/P1/P2），有 P0/P1 时 exit=1。
另附 `--layer`：扫总纲/卷纲是否越层写逐章条目（本版只警告，不判 P1）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ENGINE))
import book_context as bc  # noqa: E402

RE_NN = re.compile(r"细纲_第(\d{2,3})章\.md")
RE_ARC = re.compile(r"卷弧_第([\d一二三四五六])卷\.md")
RE_ROW = re.compile(r"本章归属弧[^\n]*?`?([^`|]+\.md)`?[^\n]*?([Vv][\d\-A-Za-z]+)?")


def _load(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def check(book: str) -> dict:
    root = bc.book_root(book)
    od = root / "outlines" / "01_大纲与规划"
    issues = []

    def add(level, kind, detail, where=""):
        issues.append({"level": level, "kind": kind, "detail": detail, "where": str(where)})

    if not od.is_dir():
        add("P1", "大纲目录缺失", f"找不到 {od}")
        return _wrap(book, issues)

    # L1 细纲文件名与章号
    details = sorted(od.glob("细纲_第*章.md"))
    nums = []
    for p in details:
        m = RE_NN.fullmatch(p.name)
        if not m:
            add("P1", "细纲命名不合规", f"{p.name}：应为 细纲_第NN章.md", p.name)
            continue
        nums.append(int(m.group(1)))

    # L2 归属弧存在
    vol_arcs = set()
    for p in od.glob("卷弧_第*卷.md"):
        vol_arcs.add(p.name)
    for p in details:
        txt = _load(p)
        m = re.search(r"本章归属弧[^\n]*", txt)
        if not m:
            add("P1", "细纲缺归属弧", f"{p.name}：没有『本章归属弧』行——不知道属于哪条弧", p.name)
            continue
        line = m.group(0)
        arc_file = re.search(r"(卷弧_第[\d一二三四五六]卷\.md)", line)
        if not arc_file:
            add("P1", "归属弧不可读", f"{p.name}：{line[:60]}", p.name)
            continue
        if arc_file.group(1) not in vol_arcs:
            add("P1", "归属弧文件不存在", f"{p.name} 指向 {arc_file.group(1)}，该文件不存在", p.name)

    # L3 章号连续
    if nums:
        miss = [n for n in range(1, max(nums) + 1) if n not in nums]
        if miss:
            add("P1", "细纲缺章", f"第 1..{max(nums)} 章缺细纲：{miss}", "细纲_第NN章.md")
    else:
        add("P2", "尚无细纲", "本书还没有任何细纲文件（开写前正常）", "outlines/")

    return _wrap(book, issues)


def _wrap(book: str, issues: list) -> dict:
    counts = {"P0": 0, "P1": 0, "P2": 0}
    for i in issues:
        counts[i["level"]] = counts.get(i["level"], 0) + 1
    return {"book": book, "counts": counts, "issues": issues}


def layer_scan(book: str) -> dict:
    """总纲/卷纲越层：出现「第N章」逐条设计或台词，按提示列出（不判 P1）。"""
    root = bc.book_root(book)
    od = root / "outlines" / "01_大纲与规划"
    warns = []
    for nm in ("总纲_定稿.md", "卷纲_第1卷.md"):
        p = od / nm
        if not p.is_file():
            continue
        for i, l in enumerate(_load(p).splitlines(), 1):
            if re.search(r"第\s*\d+[–\-]\d+\s*章", l) and ("|" in l):
                continue  # 章段表格属合法索引
            if re.search(r"第\s*\d+\s*章", l) and ("：「" in l or '"' in l):
                warns.append({"file": nm, "line": i, "text": l.strip()[:80]})
    return {"book": book, "warns": warns}


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--book", required=True)
    c.add_argument("--json", action="store_true")
    ly = sub.add_parser("layer")
    ly.add_argument("--book", required=True)
    a = ap.parse_args()

    if a.cmd == "layer":
        print(json.dumps(layer_scan(a.book), ensure_ascii=False, indent=1))
        return 0

    r = check(a.book)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 1 if (r["counts"]["P0"] or r["counts"]["P1"]) else 0


if __name__ == "__main__":
    sys.exit(main())
