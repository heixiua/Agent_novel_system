#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""gen_ledger_digest.py —— 账本摘要生成器（2026-11-24 新增）。

问题：control 岗注入的是 ledger.md 全文（书1 191KB / 书2 225KB），
单次开工吃掉 20 万字符上下文，比一章正文大二十倍，而且九成是已验收的历史卡。
后果：上下文被挤爆，总控反而记不住最近在办的事。

摘要口径（只留总控真正需要的）：
- 所有**未结卡**（已派待接 / 已发 / 待回 / 未回）全文保留
- 最近 RECENT 条记录（不论状态），每行截 200 字
- 头部写明总数与全文位置

用法：python gen_ledger_digest.py --book 除名碑
      python gen_ledger_digest.py --all
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
E = pathlib.Path(__file__).resolve().parent
BOOKS = E.parent / "02_书库"

RECENT = 30
OPEN_RECENT = 15
MAX_LINE = 200
OPEN_WORDS = ("已派待接", "已发", "待回", "未回", "进行中", "待验收", "已收到")
RE_DB = re.compile(r"DB-\d+")


def digest(book: str) -> int:
    b = BOOKS / book
    src = b / "ledger.md"
    if not src.is_file():
        print(f"{book}: 无 ledger.md，跳过")
        return 1
    lines = [l.rstrip() for l in src.read_text(encoding="utf-8").splitlines()]
    db_lines = [l for l in lines if RE_DB.search(l)]
    open_lines = [l for l in db_lines if l.split("｜")[0].strip() in OPEN_WORDS]

    shown_open = open_lines[-OPEN_RECENT:]
    older = len(open_lines) - len(shown_open)
    out = [f"# 账本摘要 · {book}",
           "",
           f"> 全文 {len(lines)} 行 / {len(db_lines)} 条记录，原文见 `02_书库/{book}/ledger.md`。",
           f"> 本摘要由 gen_ledger_digest.py 生成：未结卡全留，最近 {RECENT} 条每行截 {MAX_LINE} 字。",
           "",
           f"## 一、未结卡（共 {len(open_lines)} 条，最近 {len(shown_open)} 条）", ""]
    if older > 0:
        out.append(f"（更早的 {older} 条未结卡已折叠：多为状态未更新的旧卡，需要时查全文）")
        out.append("")
    if shown_open:
        for l in shown_open:
            out.append(l[:400])
            out.append("")
    else:
        out.append("（无未结卡）")
        out.append("")

    out += [f"## 二、最近 {RECENT} 条", ""]
    for l in db_lines[-RECENT:]:
        out.append(l[:MAX_LINE])
        out.append("")

    dst = b / "ledger_摘要.md"
    dst.write_text("\n".join(out), encoding="utf-8")
    size = dst.stat().st_size
    print(f"{book}: {len(open_lines)} 条未结 + 最近 {min(len(db_lines), RECENT)} 条 → ledger_摘要.md {size//1024}KB"
          f"（原文 {src.stat().st_size//1024}KB）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="账本摘要生成器")
    ap.add_argument("--book")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if a.all:
        books = [p.name for p in BOOKS.iterdir() if (p / "ledger.md").is_file()]
        for bk in books:
            digest(bk)
        return 0
    if not a.book:
        ap.error("需要 --book 或 --all")
    return digest(a.book)


if __name__ == "__main__":
    sys.exit(main())
