#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/ledger.py —— 统一账本入口（accept 终态）。

复用 novel_2 派收.py 的状态机设计：
  待收 → 已接单 → 已收到成果 → 已验收(终态)
  未完清单不含终态；accept 必须带证据（md5/字数/gate），不许写空。

账本落每本书 02_书库/<书>/ledger.md（只追加）。

用法：
  python ledger.py --book 我在南梁写死法 next        # 列出未完卡
  python ledger.py --book 我在南梁写死法 accept T-01 "md5 xxx P1 0 P2 3" --who 用户
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"

TERMINAL = {"已验收", "已取消"}
STATES = ["待收", "已接单", "已收到成果", "已验收", "退回", "续期", "升级", "已取消"]


def ledger_path(book: str) -> Path:
    return BOOKS / book / "ledger.md"


def parse_cards(text: str) -> list[dict]:
    """账本每行一卡：状态｜任务号｜... → dict。"""
    cards = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("｜")]
        if len(parts) >= 2 and parts[0] in STATES:
            cards.append({"status": parts[0], "id": parts[1], "raw": line})
    return cards


def cmd_next(book: str) -> int:
    p = ledger_path(book)
    if not p.is_file():
        print(f"✗ 无账本: {p}")
        return 2
    cards = parse_cards(p.read_text(encoding="utf-8"))
    open_cards = [c for c in cards if c["status"] not in TERMINAL]
    print(f"=== {book} 未完卡 {len(open_cards)} 条 ===")
    for c in open_cards[-20:]:
        print("  " + c["raw"][:160])
    return 0


def cmd_accept(book: str, task_id: str, evidence: str, who: str) -> int:
    if not evidence.strip():
        print("✗ accept 必须带证据（md5/字数/gate），不许写空")
        return 2
    p = ledger_path(book)
    if not p.is_file():
        print(f"✗ 无账本: {p}")
        return 2
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"已验收｜{task_id}｜{now}｜验收人：{who}｜证据：{evidence}\n"
    with p.open("a", encoding="utf-8") as f:
        f.write(line)
    print(f"✓ 已验收 {task_id}（{who}）→ {p.name}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="统一账本入口")
    ap.add_argument("--book", required=True)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("next", help="列出未完卡")
    pa = sub.add_parser("accept", help="记已验收（终态，必须带证据）")
    pa.add_argument("task_id")
    pa.add_argument("evidence")
    pa.add_argument("--who", default="总控")
    a = ap.parse_args()
    if a.cmd == "next":
        return cmd_next(a.book)
    if a.cmd == "accept":
        return cmd_accept(a.book, a.task_id, a.evidence, a.who)
    print("用 next 或 accept")
    return 2


if __name__ == "__main__":
    sys.exit(main())
