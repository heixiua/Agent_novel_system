#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""sync_entities.py —— db.entities → items.json / locations.json 只读派生（2026-11-25 补件）。

背景：backfill.py 的注释一直说「items.json/locations.json 由 sync_entities.py
从 db 派生（只读，回填不碰）」，但这个文件从来没写 → 派生链断，items 9 条、
locations 20 条永远停在旧值，谁也说不清它们是不是真的。

规则（保守，不删数据）：
  - db 是唯一真源；json 只是派生视图。
  - 无 db：直接退出，不动 json（并打印 unverified，不假装同步过）。
  - 有 db：db 里有的条目 → 覆盖生成；json 里有、db 里没有的 → 保留并标 legacy。
  - 写 json 前备份到 evidence/sync_backup_<ts>.json，改完打印差异数。

用法：
  python sync_entities.py --book 除名碑            # 预演
  python sync_entities.py --book 除名碑 --apply    # 落盘
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
SYS = HERE.parent
BOOKS = SYS / "02_书库"


def db_path(book: str) -> Path:
    return BOOKS / book / "evidence" / f"{book}.db"


def _read_json(p: Path, key: str) -> list:
    if not p.is_file():
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    v = d.get(key) if isinstance(d, dict) else d
    return v if isinstance(v, list) else []


def derive(book: str, kind: str) -> tuple[list, bool]:
    """返回 (派生条目, 是否有 db)。db 行 → 条目（保留 json 旧字段做底）。"""
    p = db_path(book)
    if not p.is_file():
        return [], False
    con = sqlite3.connect(str(p))
    rows = con.execute(
        "select name, first_chapter, last_chapter from entities where book=? and kind=?",
        (book, kind)).fetchall()
    con.close()
    out = []
    for name, first, last in rows:
        if not name:
            continue
        out.append({"name": name, "first_appear": first, "last_appear": last,
                    "status": "db派生", "source": "db"})
    return out, True


def merge(old: list, new: list) -> tuple[list, int, int]:
    """db 条目覆盖同名旧条目；db 无、旧有的保留并标 legacy。"""
    by_name = {str(x.get("name")): x for x in old if isinstance(x, dict)}
    out, replaced = [], 0
    for n in new:
        nm = str(n.get("name"))
        base = dict(by_name.get(nm) or {})
        base.update(n)
        base.pop("legacy", None)
        out.append(base)
        replaced += 1
    legacy = 0
    for x in old:
        if not isinstance(x, dict):
            continue
        if str(x.get("name")) not in {str(n.get("name")) for n in new}:
            y = dict(x)
            y["legacy"] = True
            y["note"] = "db 无此实体：旧派生值，待人工确认后清"
            out.append(y)
            legacy += 1
    return out, replaced, legacy


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    bd = BOOKS / a.book
    if not bd.is_dir():
        print(f"✗ 书不存在：{a.book}")
        return 2
    total = 0
    for kind, fname, key in (("item", "items.json", "items"),
                             ("location", "locations.json", "items")):
        fp = bd / "canon" / fname
        old = _read_json(fp, key)
        new, has_db = derive(a.book, kind)
        if not has_db:
            print(f"  {fname}: 无 db → 未派生（unverified，不动原文件 {len(old)} 条）")
            continue
        merged, replaced, legacy = merge(old, new)
        print(f"  {fname}: db {replaced} 条 / 旧 {len(old)} 条 → 合并 {len(merged)} 条（legacy {legacy}）")
        total += 1
        if not a.apply:
            continue
        keep = {}
        if fp.is_file():
            bak = bd / "evidence" / f"sync_backup_{kind}_{datetime.now():%Y%m%d_%H%M%S}.json"
            bak.parent.mkdir(parents=True, exist_ok=True)
            bak.write_text(fp.read_text(encoding="utf-8"), encoding="utf-8")
            print(f"      备份 {bak.name}")
            try:
                _old = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(_old, dict):
                    # 保留旧顶层人工注解（_void_note 等），派生只重算 items，不许把这些说明冲掉
                    keep = {k: v for k, v in _old.items()
                            if k not in ("items", "updated_at", "source")}
            except Exception:
                keep = {}
        payload = dict(keep)
        payload.update({"book": a.book, "items": merged,
                        "updated_at": datetime.now().isoformat(timespec="seconds"),
                        "source": "sync_entities.py（db 派生，items/locations 只读）"})
        fp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"      写入 {fname}")
    print(f"合计派生 {total} 个文件" + ("（未落盘，加 --apply）" if not a.apply else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
