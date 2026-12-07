#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""syntax_check.py —— 句法层检查（阶段3，提示级P2，不进硬门禁）。

治顾阿绫式病：词汇够但句法错——"你算的是良心，我算的是钱"是评断句，不是报账句。
读 characters.json 的 syntax_ban（自然语言禁用描述），做宽松模式匹配：
  - 把 syntax_ban 里的关键词抽出来，看该角色台词附近是否出现
  - 只报 P2 提示，人工判断，不拦 gate（避免豆包说的"逼太紧作家写套话"）

用法： python syntax_check.py --book 我在南梁写死法 --chapter 2 [--json]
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

E = Path(__file__).resolve().parents[2]
if str(E) not in sys.path:
    sys.path.insert(0, str(E))
from paths import PATHS  # noqa: E402
BOOKS = PATHS.library

# 从自然语言 syntax_ban 抽可匹配关键词（保守，只取明确的短语）
BAN_KEYWORDS = {
    "评断句": [r"你算的是.{1,8}我算的是", r"你.{1,6}的是.{1,8}我.{1,6}的是"],
    "我觉得": [r"我觉得", r"我认为"],
    "问为什么": [r"为什么"],
    "完整因果句": [r"因为.{2,30}所以"],
    "第一人称解释": [r"我的意思是", r"我想说的是"],
    "发怒": [r"！{1,}", r"混账", r"岂有此理"],
    "柔声": [r"柔声", r"轻声细语"],
}


import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # 01_引擎（chapter_locator 所在）
from chapter_locator import locate as _locate  # 取稿唯一入口（C37）

def chapter_file(book_dir: Path, ch: int) -> Path | None:
    """2026-11-26 C37：取稿走统一入口（原来只认 chapters/ 与 定稿归档，看不到章目录稿）。"""
    return _locate(book_dir, ch)


def main() -> int:
    ap = argparse.ArgumentParser(description="句法层检查（提示级）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    bd = BOOKS / a.book
    cf = bd / "canon" / "characters.json"
    tf = chapter_file(bd, a.chapter)
    if not cf.is_file() or not tf:
        print("✗ 缺角色档案或正文")
        return 2
    d = json.loads(cf.read_text(encoding="utf-8"))
    text = tf.read_text(encoding="utf-8")
    issues = []
    for c in d.get("characters", []):
        bans = c.get("syntax_ban") or []
        if not bans:
            continue
        name = c.get("name") or c.get("id")
        # 取该角色台词附近（含名字的行及后3行）作粗窗口
        lines = text.splitlines()
        window = []
        for i, l in enumerate(lines):
            if name and name in l:
                window.extend(lines[i:i+4])
        wtext = "\n".join(window)
        for ban in bans:
            for label, pats in BAN_KEYWORDS.items():
                if label in ban or any(k in ban for k in [label]):
                    for pat in pats:
                        if re.search(pat, wtext):
                            issues.append({"level": "P2", "role": name, "kind": f"句法疑似：{label}",
                                           "detail": f"禁用『{ban}』，但附近出现匹配模式 {pat}",
                                           "hint": "人工核对：这句像不像这个角色说的话？不像就改句法，不是改词"})
                            break
    p2 = sum(1 for i in issues if i.get("level") == "P2")
    if a.json:
        print(json.dumps({"book": a.book, "chapter": a.chapter, "p0": 0, "p1": 0, "p2": p2,
                          "issues": issues}, ensure_ascii=False, indent=1))
    else:
        print(f"=== 句法层检查 · {a.book} 第{a.chapter}章（提示级）===")
        if not issues:
            print("  ✓ 未发现句法层疑似（多数角色无 syntax_ban，属正常）")
        for i in issues[:15]:
            print(f"  [P2] {i['role']}: {i['kind']} — {i['detail']}")
    print(f"P0=0 P1=0 P2={p2}")
    return 0  # 提示级，永不拦


if __name__ == "__main__":
    sys.exit(main())
