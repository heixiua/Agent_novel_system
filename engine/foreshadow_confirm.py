#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""foreshadow_confirm.py —— 伏笔状态写回唯一入口（2026-11-25 补件）。

为什么必须有这个文件：backfill 只出「候选」不改真源（语义判断不能自动），
但如果没有写回口，候选就永远停在 evidence 里，伏笔闭环断在最后一步。
本文件是「人/质检判完 → 写进 canon/foreshadow.json」的唯一机器通道。

状态机（只允许单向推进，不许跳级、不许回退）：
  已规划 --埋--> 已埋 --收--> 已回收
  single_beat 单点高光：不接受任何确认（禁止回收）

用法：
  python foreshadow_confirm.py --book 我在南梁写死法 --chapter 1 --id FS-001 --status 已埋 --by 质检豆包 --dry
  ... 去掉 --dry 落盘（先自动备份 .bak_<时间>）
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
BOOKS = HERE.parent / "02_书库"

ORDER = {"已规划": 0, "已埋": 1, "已回收": 2}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--status", required=True, choices=["已埋", "已回收"])
    ap.add_argument("--by", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    fp = BOOKS / a.book / "canon" / "foreshadow.json"
    if not fp.is_file():
        print(f"✗ 无真源 {fp}")
        return 2
    d = json.loads(fp.read_text(encoding="utf-8"))
    hit = None
    for it in d.get("items", []):
        if it.get("id") == a.id:
            hit = it
            break
    if hit is None:
        print(f"✗ 伏笔 {a.id} 不在 {a.book}")
        return 2

    kind = hit.get("kind") or hit.get("type")
    if kind == "single_beat":
        print(f"✗ {a.id} 是 single_beat 单点高光，禁止回收/确认（契约 §7）")
        return 2

    cur = hit.get("status") or "已规划"
    if cur not in ORDER:
        print(f"✗ 未知当前状态 {cur}")
        return 2
    if ORDER[a.status] - ORDER[cur] != 1:
        print(f"✗ 非法跃迁：{cur} → {a.status}（只许单向推进一步）")
        return 2
    # 与规划章号对账：埋必须落在 planted_chapter，收必须落在 planned_recover_chapter
    if a.status == "已埋":
        pc = hit.get("planted_chapter")
        if isinstance(pc, int) and pc != a.chapter:
            print(f"⚠ {a.id} 规划埋在第{pc}章，本章是第{a.chapter}章 —— 章节错位，需人工确认是否改规划")
    if a.status == "已回收":
        rc = hit.get("planned_recover_chapter")
        if isinstance(rc, int) and rc != a.chapter:
            print(f"⚠ {a.id} 规划回收在第{rc}章，本章是第{a.chapter}章 —— 章节错位")

    print(f"=== {a.book} {a.id}：{cur} → {a.status}（第{a.chapter}章 / {a.by}）===")
    print(f"  { (hit.get('content') or '')[:60] }")
    if a.dry:
        print("  [dry] 未落盘")
        return 0

    # 2026-11-26：备份从 canon/ 挪到 98_归档/backup/，且只留最近 1 份。
    # 原来 .bak 直接堆在 canon/ 里，跑一次留一个，真源目录越攒越脏（出资人已令清 bak）。
    bdir = HERE.parent / "98_归档" / "backup"
    bdir.mkdir(parents=True, exist_ok=True)
    bak = bdir / f"{fp.stem}.{datetime.now():%Y%m%d_%H%M%S}{fp.suffix}.bak"
    shutil.copy2(fp, bak)
    for old in sorted(bdir.glob(f"{fp.stem}.*{fp.suffix}.bak"))[:-1]:
        old.unlink()
    now = datetime.now().isoformat(timespec="seconds")
    hit["status"] = a.status
    if a.status == "已埋":
        hit["planted_chapter"] = a.chapter
        hit["planted_at"] = now
    else:
        hit["recovered_chapter"] = a.chapter
        hit["recovered_at"] = now
    hit["confirmed_by"] = a.by
    if a.note:
        hit["confirm_note"] = a.note
    fp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  ✓ 已写回 {fp.name}（备份 {bak.name}）")
    print("  下一步：python backfill.py --book %s --chapter %d --dry 复核候选是否清空" % (a.book, a.chapter))
    return 0


if __name__ == "__main__":
    sys.exit(main())
