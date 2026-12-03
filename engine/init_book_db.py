#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""init_book_db.py —— 从 canon/*.json 建 evidence/<书>.db（2026-11-25 补件）。

背景（B9 出资人裁定「建 DB」）：书1 没有 evidence db，导致
  - backfill_db_entities / json_appear 无源空转
  - book_audit / consistency_gate 的实体类判断读空气
  - items 9 / locations 20 无法与库对账
本文件把三份 canon json + foreshadow 一次性导入 db，作为唯一真源；
json 降为派生视图（之后由 sync_entities.py 反向派生）。

schema 与 backfill 读取字段严格对齐：
  entities(name, kind, first_chapter, last_chapter, book, updated_at)
  foreshadows(id, book, status, planted_chapter, planned_recover_chapter, content, type, updated_at)
  relationships(a, b, kind, book, updated_at)  —— 先建空表，留位

用法：
  python init_book_db.py --book 我在南梁写死法 --dry
  python init_book_db.py --book 我在南梁写死法 --apply
已有 db 时默认不覆盖（--force 才重建，先备份）。
"""
from __future__ import annotations

import argparse
import json
import shutil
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

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
  name TEXT, kind TEXT, first_chapter INTEGER, last_chapter INTEGER,
  book TEXT, updated_at TEXT, PRIMARY KEY (book, kind, name)
);
CREATE TABLE IF NOT EXISTS foreshadows (
  id TEXT, book TEXT, status TEXT, planted_chapter INTEGER,
  planned_recover_chapter INTEGER, content TEXT, type TEXT, updated_at TEXT,
  PRIMARY KEY (book, id)
);
CREATE TABLE IF NOT EXISTS relationships (
  a TEXT, b TEXT, kind TEXT, book TEXT, updated_at TEXT
);
"""


def jload(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def rows_from_canon(bd: Path) -> list[tuple]:
    rows = []

    def add(name, kind, first, last):
        if not name:
            return
        rows.append((str(name), kind,
                     int(first) if isinstance(first, int) else None,
                     int(last) if isinstance(last, int) else None))

    ch = jload(bd / "canon" / "characters.json", {})
    for c in (ch.get("characters") or []):
        d = c.get("debut")
        first = d.get("chapter") if isinstance(d, dict) else (d if isinstance(d, int) else None)
        # name 全 null 是已知基线债（C7）；id 就是正文里用的名字，先拿 id 当 name
        add(c.get("name") or c.get("id"), "character", first, first)

    it = jload(bd / "canon" / "items.json", {})
    for x in (it.get("items") or []):
        add(x.get("name") or x.get("id"), "item",
            x.get("first_appear") or x.get("first_chapter"),
            x.get("last_appear") or x.get("last_chapter") or x.get("last_seen_chapter"))

    lo = jload(bd / "canon" / "locations.json", {})
    for x in (lo.get("items") or []):
        add(x.get("name") or x.get("id"), "location",
            x.get("first_appear") or x.get("first_chapter"),
            x.get("last_appear") or x.get("last_chapter"))
    return rows


def foreshadow_rows(bd: Path) -> list[tuple]:
    fs = jload(bd / "canon" / "foreshadow.json", {})
    out = []
    for x in (fs.get("items") or []):
        out.append((x.get("id"), (x.get("content") or "")[:400], x.get("type"),
                    x.get("status") or "已规划",
                    x.get("planted_chapter"), x.get("planned_recover_chapter")))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    bd = BOOKS / a.book
    if not bd.is_dir():
        print(f"✗ 书不存在：{a.book}")
        return 2
    p = bd / "evidence" / f"{a.book}.db"
    ents = rows_from_canon(bd)
    fss = foreshadow_rows(bd)
    kinds = {}
    for r in ents:
        kinds[r[1]] = kinds.get(r[1], 0) + 1
    print(f"=== {a.book} → {p.name} ===")
    print(f"  实体 {len(ents)} 条：{kinds}")
    print(f"  伏笔 {len(fss)} 条")
    if a.dry or not a.apply:
        print("  [dry] 未落盘（加 --apply 执行）")
        return 0
    if p.is_file() and not a.force:
        print(f"  ✗ 已存在，不覆盖：{p}（要重建加 --force，会先备份）")
        return 1
    if p.is_file():
        bak = p.with_suffix(f".bak_{datetime.now():%Y%m%d_%H%M%S}.db")
        shutil.copy2(p, bak)
        print(f"  备份 {bak.name}")
    con = sqlite3.connect(str(p))
    con.executescript(SCHEMA)
    now = datetime.now().isoformat(timespec="seconds")
    con.executemany(
        "INSERT OR REPLACE INTO entities(name,kind,first_chapter,last_chapter,book,updated_at) "
        "VALUES(?,?,?,?,?,?)",
        [(n, k, f, l, a.book, now) for n, k, f, l in ents])
    con.executemany(
        "INSERT OR REPLACE INTO foreshadows(id,book,status,planted_chapter,"
        "planned_recover_chapter,content,type,updated_at) VALUES(?,?,?,?,?,?,?,?)",
        [(fid, a.book, st, pc, rc, ct, ty, now) for fid, ct, ty, st, pc, rc in fss])
    con.commit()
    n_ent = con.execute("select count(*) from entities where book=?", (a.book,)).fetchone()[0]
    n_fs = con.execute("select count(*) from foreshadows where book=?", (a.book,)).fetchone()[0]
    con.close()
    print(f"  ✓ 写入 {p}：entities {n_ent} 行、foreshadows {n_fs} 行")
    print("  下一步：python sync_entities.py --book %s --apply（json 转为派生视图）" % a.book)
    return 0


if __name__ == "__main__":
    sys.exit(main())
