#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""duty.py —— 岗位在岗登记（2026-11-25 补件，堵「给未上岗岗位派卡」）。

为什么必须有：引擎里五个岗位是人开的会话，开没开只有人知道，代码一律不知道，
于是「给返修派卡但返修没上岗」「总控替质检判稿」这类越权没人拦得住。
本文件把「谁在岗」变成一份可读可校验的状态，派卡/驳回前一律先查。

真源：03_配置/roles_duty.json
  {"books": {"<书>": {"writer": {"on": true, "session": "...", "since": "..."}, ...}}}

规则：
- 没有该岗记录 = 未在岗（默认关，不是默认开）
- 未在岗岗位：card_gate 不出卡、reject 不许 --to
- 只有人能改（由出资人/总控按人报备执行），AI 不许自己把自己设为在岗

用法：
  python duty.py --init                        # 首次生成（全部关）
  python duty.py --book 我在南梁写死法 --list
  python duty.py --book 我在南梁写死法 --role writer --on --session 会话名
  python duty.py --book 我在南梁写死法 --role reviser --off
  python duty.py --book 我在南梁写死法 --role writer --check   # rc0 在岗 / rc2 未在岗
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
CFG = HERE.parent / "03_配置" / "roles_duty.json"
ROLES = ["control", "writer", "qc", "reviser", "research"]
CN = {"control": "总控", "writer": "作家", "qc": "质检", "reviser": "返修", "research": "调研"}


def load() -> dict:
    if not CFG.is_file():
        return {"_说明": "岗位在岗登记。未登记=未在岗。只由人改，AI 不得自设。", "books": {}}
    return json.loads(CFG.read_text(encoding="utf-8"))


def save(d: dict) -> None:
    """2026-11-26：备份不再往 03_配置 里堆 `.json.bak_<ts>`（跑一次留一个，真源目录越攒越脏，
    出资人已令清 bak）。统一进 `98_归档/覆盖前/`，同名只留最近 1 份，并走 engine_io 原子写。
    """
    CFG.parent.mkdir(parents=True, exist_ok=True)
    bak = None
    if CFG.is_file():
        bd = CFG.parents[1] / "98_归档" / "覆盖前"
        bd.mkdir(parents=True, exist_ok=True)
        bak = bd / f"{CFG.stem}_{datetime.now():%Y%m%d_%H%M%S}{CFG.suffix}"
        shutil.copy2(CFG, bak)
        for old in sorted(bd.glob(f"{CFG.stem}_*{CFG.suffix}"))[:-1]:
            try:
                old.unlink()
            except OSError:
                pass
    try:
        from engine_io import atomic_write  # 同目录；失败退回普通写
        atomic_write(CFG, json.dumps(d, ensure_ascii=False, indent=2) + "\n")
    except Exception:
        CFG.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    if bak:
        print(f"  · 旧配置已备份 {bak.name}（98_归档/覆盖前/，只留最近 1 份）")


def is_on(book: str, role: str) -> tuple[bool, str]:
    d = load()
    b = (d.get("books") or {}).get(book) or {}
    r = b.get(role) or {}
    if not r:
        return False, f"{book}·{CN.get(role, role)} 未登记在岗"
    if not r.get("on"):
        return False, f"{book}·{CN.get(role, role)} 未在岗"
    return True, f"在岗（{r.get('session', '未记会话')}）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book")
    ap.add_argument("--role", choices=ROLES)
    ap.add_argument("--on", action="store_true")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--session", default="")
    ap.add_argument("--books", nargs="*", default=[], help="--init 时一次建几本书")
    a = ap.parse_args()
    d = load()

    if a.init:
        bookings = a.books or ["我在南梁写死法", "除名碑"]
        for bk in bookings:
            d["books"].setdefault(bk, {})
            for r in ROLES:
                d["books"][bk].setdefault(r, {"on": False, "session": "", "since": ""})
        save(d)
        print(f"✓ 已初始化 {CFG}（全部未在岗；用 --role xx --on 逐个开）")
        return 0

    if not a.book:
        print("✗ 需要 --book（或用 --init）")
        return 2

    b = d["books"].setdefault(a.book, {})

    if a.role and (a.on or a.off):
        if a.on and a.off:
            print("✗ --on / --off 只能选一个")
            return 2
        b[a.role] = {"on": bool(a.on), "session": a.session,
                     "since": datetime.now().strftime("%Y-%m-%d %H:%M")}
        save(d)
        print(f"✓ {a.book}·{CN.get(a.role, a.role)} → {'在岗' if a.on else '未在岗'}")
        return 0

    if a.role and a.check:
        ok, msg = is_on(a.book, a.role)
        print(("✓ " if ok else "✗ ") + msg)
        return 0 if ok else 2

    ok_all = True
    print(f"=== {a.book} 岗位在岗 ===")
    for r in ROLES:
        ok, msg = is_on(a.book, r)
        ok_all = ok_all and ok
        print(f"  {'✓' if ok else '✗'} {CN[r]:<3} {msg}")
    return 0 if ok_all else 2


if __name__ == "__main__":
    sys.exit(main())
