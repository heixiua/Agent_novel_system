#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""evidence_layout.py —— 证据目录四类归置（2026-11-25 深盘补口）。

为什么要有它：
`evidence/` 里长期堆着只写不读的留痕（`void_*.json` 作废审计、`backfill_candidates_*.json`
回填候选），和 gate 证据、质检报告混在一层。时间一长，人分不清哪个是"当前判据"、
哪个是"历史流水"，seal/find_evidence 也要扫一屋子文件。

四类（本工具只动 AUDIT 类，其余只报告）：
  1. GATE    `<书>_第NN章_YYYYMMDD_HHMMSS.json`  —— gate 证据，留 evidence/（每章 2 份），历史进 evidence_archive/
  2. QC      `qc_第NN章_*.md`                   —— 质检双轨之一，留 evidence/
  3. AUDIT   `void_*.json`、`backfill_candidates_*.json` —— 只写不读的流水，移 evidence/audit/
  4. LEGACY  其他（`_baseline.json`、`_guard_snapshot.json`、早期 txt/md、.db）—— 只报告，等人判，不自动移

用法：
  python evidence_layout.py --book 我在南梁写死法          # 预演
  python evidence_layout.py --all --apply                 # 真移 AUDIT 类
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "02_书库"

GATE_RE = re.compile(r"第\d+章_\d{8}_\d{6}\.json$")
QC_RE = re.compile(r"qc_第\d+章_")
AUDIT_RE = re.compile(r"(^void_|^backfill_candidates_)")


def classify(book: str, name: str) -> str:
    if name.startswith(f"{book}_") and GATE_RE.search(name):
        return "GATE"
    if QC_RE.search(name):
        return "QC"
    if AUDIT_RE.search(name):
        return "AUDIT"
    return "LEGACY"


def run(book: str, apply: bool) -> int:
    ev = LIB / book / "evidence"
    if not ev.is_dir():
        print(f"  {book}: 无 evidence 目录")
        return 0
    cnt = {"GATE": 0, "QC": 0, "AUDIT": 0, "LEGACY": 0}
    legacy = []
    moved = 0
    for p in sorted(ev.iterdir()):
        if not p.is_file():
            continue
        c = classify(book, p.name)
        cnt[c] += 1
        if c == "LEGACY":
            legacy.append(p.name)
            continue
        if c == "AUDIT" and apply:
            dst = ev / "audit" / p.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dst))
            moved += 1
    print(f"  {book}: GATE {cnt['GATE']} / QC {cnt['QC']} / AUDIT {cnt['AUDIT']}"
          f" / LEGACY {cnt['LEGACY']}" + (f"（已移 {moved} 份到 evidence/audit/）" if apply else ""))
    if legacy:
        print(f"    LEGACY（只报告不自动移，等人判）：{'、'.join(legacy[:8])}"
              + (" …" if len(legacy) > 8 else ""))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="证据目录四类归置")
    ap.add_argument("--book")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    books = [b for b in (json.loads((ROOT / "03_配置" / "books.json").read_text(encoding="utf-8"))["books"])] \
        if a.all else ([a.book] if a.book else [])
    if not books:
        print("用 --book <书> 或 --all")
        return 2
    print("=== 证据归置" + ("（apply）" if a.apply else "（dry）") + " ===")
    for b in books:
        run(b, a.apply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
