#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""paragraph_diff.py —— 段落级 diff（返稿审计用）。

用户2026-11-23需求：返修岗改完，要能一眼看到"动了哪几段、有没有偷偷改风格外的内容"。
做法：按段落切分改前/改后，用 difflib 做序列比对，输出：
  - 改动段落数 / 未动段落数
  - 每段是 保留 / 删除 / 新增 / 修改（修改附改前改后摘要）
  - 落盘成审计友好格式

用法： python paragraph_diff.py --before a.md --after b.md [--json]
退出码恒0（只报告，不判断好坏）。
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def paras(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines()
            if l.strip() and not l.startswith("#") and l != "---"]


def diff(before: str, after: str) -> dict:
    a, b = paras(before), paras(after)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    changes = []
    kept = deleted = added = modified = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            kept += i2 - i1
        elif tag == "delete":
            deleted += i2 - i1
            for x in a[i1:i2]:
                changes.append({"op": "删除", "before": x[:120], "after": ""})
        elif tag == "insert":
            added += j2 - j1
            for x in b[j1:j2]:
                changes.append({"op": "新增", "before": "", "after": x[:120]})
        else:  # replace
            modified += max(i2 - i1, j2 - j1)
            old = " / ".join(a[i1:i2])[:160]
            new = " / ".join(b[j1:j2])[:160]
            changes.append({"op": "修改", "before": old, "after": new})
    return {"before_paras": len(a), "after_paras": len(b),
            "kept": kept, "deleted": deleted, "added": added, "modified": modified,
            "changed_ratio": round((deleted + added + modified) / max(len(a), 1), 3),
            "changes": changes}


def main() -> int:
    ap = argparse.ArgumentParser(description="段落级 diff（返稿审计）")
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    bp, apf = Path(a.before), Path(a.after)
    if not bp.is_file() or not apf.is_file():
        print("✗ 文件不存在")
        return 2
    r = diff(bp.read_text(encoding="utf-8"), apf.read_text(encoding="utf-8"))
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(f"=== 返稿段落 diff ===")
        print(f"  改前 {r['before_paras']} 段 / 改后 {r['after_paras']} 段")
        print(f"  保留 {r['kept']} / 删除 {r['deleted']} / 新增 {r['added']} / 修改 {r['modified']}")
        print(f"  改动率 {r['changed_ratio']:.0%}")
        for i, c in enumerate(r["changes"][:30], 1):
            print(f"  [{i}] {c['op']}")
            if c["before"]:
                print(f"    - {c['before']}")
            if c["after"]:
                print(f"    + {c['after']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
