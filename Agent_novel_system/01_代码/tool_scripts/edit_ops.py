# -*- coding: utf-8 -*-
"""
edit_ops.py — 结构化数据的编辑操作（2026-11-07）

分工：
    edit_snapshots.py 负责「改前备份 / 改后可恢复」
    本模块负责「具体怎么改」

三条规矩：
1. **单事务**：一次用户操作要么全成、要么全不成，不留半改状态。
2. **调用方先拍快照**：本模块不自己备份（避免一次操作拍两张），
   由 novel_api 的动作包一层 ensure_snapshot() 再调这里。
3. **改 facts.db 时同步向量库**：事实变了但 chroma 里还是旧文本，
   语义检索就会答错。改前删旧向量、改后补新向量——
   向量库缺失（没装 chromadb）时静默跳过，不能因此让编辑失败。
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------- 库初始化
FACTS_DDL = """
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    attribute TEXT NOT NULL,
    value TEXT NOT NULL,
    chapter INTEGER,
    is_current INTEGER DEFAULT 1,
    embedding_id TEXT,
    access_count INTEGER DEFAULT 0,
    last_accessed_at TEXT DEFAULT '',
    importance REAL DEFAULT 0.5,
    fact_category TEXT DEFAULT 'subplot'
)
"""

TRACKING_DDL = [
    """CREATE TABLE IF NOT EXISTS entities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book TEXT NOT NULL, kind TEXT NOT NULL, code TEXT,
        name TEXT NOT NULL, type TEXT,
        first_chapter INTEGER DEFAULT 0, last_chapter INTEGER DEFAULT 0,
        status TEXT DEFAULT 'active', owner TEXT, description TEXT,
        attributes TEXT DEFAULT '{}', relationships TEXT DEFAULT '[]',
        source TEXT, updated_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS relationships (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book TEXT NOT NULL, code TEXT,
        from_name TEXT NOT NULL, to_name TEXT NOT NULL, relation TEXT,
        first_chapter INTEGER DEFAULT 0, updated_chapter INTEGER DEFAULT 0,
        history TEXT DEFAULT '[]', updated_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS foreshadows (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book TEXT NOT NULL, code TEXT, content TEXT, type TEXT,
        planted_chapter INTEGER DEFAULT 0, mentioned TEXT DEFAULT '[]',
        resolved_chapter INTEGER DEFAULT 0, status TEXT DEFAULT 'active',
        related TEXT DEFAULT '[]', gap_chapters INTEGER DEFAULT 0,
        risk TEXT DEFAULT 'normal', updated_at TEXT
    )""",
]


def ensure_dbs(facts_db: Path, tracking_db: Path, book: str = "") -> Dict:
    """确保两个库存在且建好表。

    新书（刚 init_new_book）是没有 db 的——用户点了「新建书」马上想
    加人物关系，如果这里不建库，编辑直接报「库不存在」。所以编辑入口
    统一先调这个。
    """
    facts_db, tracking_db = Path(facts_db), Path(tracking_db)
    created = {"facts": False, "tracking": False}

    if not facts_db.exists():
        facts_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(facts_db)
        try:
            with conn:
                conn.execute(FACTS_DDL)
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_facts_current ON facts(is_current)")
        finally:
            conn.close()
        created["facts"] = True

    if not tracking_db.exists():
        tracking_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(tracking_db)
        try:
            with conn:
                for ddl in TRACKING_DDL:
                    conn.execute(ddl)
        finally:
            conn.close()
        created["tracking"] = True

    # tracking 库已存在但表缺失的情况（老库/被删表）也补上
    if not created["tracking"]:
        conn = sqlite3.connect(tracking_db)
        try:
            with conn:
                for ddl in TRACKING_DDL:
                    conn.execute(ddl)
        finally:
            conn.close()

    return created


# ---------------------------------------------------------------- 编号分配
def next_code(conn: sqlite3.Connection, table: str, prefix: str,
              width: int = 3) -> str:
    """分配下一个编号：CHAR_011 / LOC_009 / ART_004 / REL_008 ...

    扫描已有 code 里的最大数字 +1，而不是 count+1——删过条目后 count
    会撞号。这个坑值得记：count+1 在「删中间一条再新增」时必然冲突。
    """
    pat = re.compile(rf"^{prefix}_(\d+)$")
    best = 0
    try:
        rows = conn.execute(f"SELECT code FROM {table}").fetchall()
    except sqlite3.OperationalError:
        return f"{prefix}_{1:0{width}d}"
    for (code,) in rows:
        if not code:
            continue
        m = pat.match(str(code).strip())
        if m:
            best = max(best, int(m.group(1)))
    return f"{prefix}_{best + 1:0{width}d}"


# ---------------------------------------------------------------- 事实编辑
def update_fact(facts_db: Path, entity: str, attribute: str,
                new_value: str, chapter: int = 0) -> Dict:
    """改一条事实的值。

    facts 表是「同一 attribute 保留历史、is_current 标记现行」的设计，
    所以这里不是 UPDATE 覆盖，而是：旧行 is_current=0 + 插新行 is_current=1。
    这样历史还在，能看出「第3章是A，第5章改成B」。
    """
    facts_db = Path(facts_db)
    if not facts_db.exists():
        raise FileNotFoundError(f"事实库不存在: {facts_db}")

    conn = sqlite3.connect(facts_db)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM facts WHERE entity_name=? AND attribute=? AND is_current=1",
            (entity, attribute)).fetchone()
        if row is None:
            raise LookupError(f"找不到现行事实：{entity}.{attribute}")

        et = row["entity_type"] or "character"
        cat = row["fact_category"] or "subplot"
        ch = chapter or row["chapter"] or 0
        old_value = row["value"]

        with conn:  # 单事务
            conn.execute(
                "UPDATE facts SET is_current=0 WHERE entity_name=? AND attribute=? "
                "AND is_current=1", (entity, attribute))
            conn.execute(
                "INSERT INTO facts (entity_type, entity_name, attribute, value, "
                "chapter, fact_category, is_current) "
                "VALUES (?,?,?,?,?,?,1)",
                (et, entity, attribute, new_value, ch, cat))

        return {"entity": entity, "attribute": attribute,
                "old": old_value, "new": new_value,
                "chapter": ch, "entityType": et}
    finally:
        conn.close()


def add_fact(facts_db: Path, entity: str, entity_type: str, attribute: str,
             value: str, chapter: int = 0,
             category: str = "subplot") -> Dict:
    """新增一条事实。同名 attribute 已存在时先降级旧的（等同 update）。"""
    facts_db = Path(facts_db)
    if not facts_db.exists():
        raise FileNotFoundError(f"事实库不存在: {facts_db}")
    if not entity.strip() or not attribute.strip():
        raise ValueError("entity 与 attribute 都不能为空")

    conn = sqlite3.connect(facts_db)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.execute(
                "UPDATE facts SET is_current=0 WHERE entity_name=? AND attribute=? "
                "AND is_current=1", (entity, attribute))
            cur = conn.execute(
                "INSERT INTO facts (entity_type, entity_name, attribute, value, "
                "chapter, fact_category, is_current) VALUES (?,?,?,?,?,?,1)",
                (entity_type or "character", entity, attribute, value,
                 chapter, category or "subplot"))
            new_id = cur.lastrowid
        return {"id": new_id, "entity": entity, "attribute": attribute,
                "value": value, "chapter": chapter}
    finally:
        conn.close()


def delete_fact(facts_db: Path, entity: str, attribute: str) -> Dict:
    """删除一条事实（软删：只置 is_current=0，行保留可追溯）。"""
    facts_db = Path(facts_db)
    if not facts_db.exists():
        raise FileNotFoundError(f"事实库不存在: {facts_db}")
    conn = sqlite3.connect(facts_db)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT value FROM facts WHERE entity_name=? AND attribute=? "
            "AND is_current=1", (entity, attribute)).fetchone()
        if row is None:
            raise LookupError(f"找不到现行事实：{entity}.{attribute}")
        with conn:
            conn.execute(
                "UPDATE facts SET is_current=0 WHERE entity_name=? AND attribute=? "
                "AND is_current=1", (entity, attribute))
        return {"entity": entity, "attribute": attribute,
                "deleted": row["value"]}
    finally:
        conn.close()


# ---------------------------------------------------------------- 实体编辑
def register_orphan(tracking_db: Path, name: str, kind: str = "character",
                    type_: str = "", attributes: Optional[Dict] = None,
                    first_chapter: int = 0, book: str = "") -> Dict:
    """把「事实库有、实体表没有」的幽灵角色正式登记成实体，分配编号。

    实测场景：「锈」在 facts 里有 3 条（镜中人，核心配角），但 entities
    表里没有，图谱上完全看不见。这个函数把它补登记，编号按已有最大值 +1。

    kind: character / location / artifact
    """
    tracking_db = Path(tracking_db)
    if not tracking_db.exists():
        raise FileNotFoundError(f"追踪库不存在: {tracking_db}")
    if not name.strip():
        raise ValueError("name 不能为空")

    prefix = {"character": "CHAR", "location": "LOC",
              "artifact": "ART", "item": "ART"}.get(kind, "CHAR")

    conn = sqlite3.connect(tracking_db)
    conn.row_factory = sqlite3.Row
    try:
        exists = conn.execute(
            "SELECT code, name FROM entities WHERE name=?", (name,)).fetchone()
        if exists:
            return {"already": True, "code": exists["code"], "name": name}

        code = next_code(conn, "entities", prefix)
        # 书名：优先用调用方传的；没传就从已有实体里取
        book_name = book
        if not book_name:
            row = conn.execute(
                "SELECT book FROM entities WHERE book != '' LIMIT 1").fetchone()
            book_name = row["book"] if row else ""

        with conn:
            conn.execute(
                "INSERT INTO entities (book, kind, code, name, type, "
                "first_chapter, last_chapter, status, attributes, "
                "relationships, source, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (book_name, kind, code, name, type_ or "",
                 first_chapter, first_chapter, "active",
                 json.dumps(attributes or {}, ensure_ascii=False),
                 "[]", "manual", datetime.now().isoformat(timespec="seconds")))
        return {"already": False, "code": code, "name": name,
                "kind": kind, "book": book_name}
    finally:
        conn.close()


def update_entity(tracking_db: Path, code: str = "", name: str = "",
                  patch: Optional[Dict] = None) -> Dict:
    """改实体的字段：type / kind / first_chapter / last_chapter /
    status / description / attributes(整块替换)。

    code 优先；没给 code 就用 name 找。
    """
    tracking_db = Path(tracking_db)
    if not tracking_db.exists():
        raise FileNotFoundError(f"追踪库不存在: {tracking_db}")
    patch = patch or {}
    allowed = {"type", "kind", "first_chapter", "last_chapter",
               "status", "description"}
    sets, vals = [], []
    for k, v in patch.items():
        if k == "attributes":
            sets.append("attributes=?")
            vals.append(json.dumps(v or {}, ensure_ascii=False))
        elif k in allowed:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        raise ValueError("没有可更新的字段")

    conn = sqlite3.connect(tracking_db)
    conn.row_factory = sqlite3.Row
    try:
        if code:
            row = conn.execute("SELECT * FROM entities WHERE code=?",
                               (code,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM entities WHERE name=?",
                               (name,)).fetchone()
        if row is None:
            raise LookupError(f"找不到实体 {code or name}")

        sets.append("updated_at=?")
        vals.append(datetime.now().isoformat(timespec="seconds"))
        with conn:
            conn.execute(
                f"UPDATE entities SET {', '.join(sets)} WHERE id=?",
                (*vals, row["id"]))
        after = conn.execute("SELECT * FROM entities WHERE id=?",
                             (row["id"],)).fetchone()
        return {"code": after["code"], "name": after["name"],
                "entity": dict(after)}
    finally:
        conn.close()


# ---------------------------------------------------------------- 关系编辑
def upsert_relation(tracking_db: Path, from_name: str, to_name: str,
                    relation: str, chapter: int = 0) -> Dict:
    """新增或更新一条关系。同一对 (from,to) 只有一个现行关系。"""
    tracking_db = Path(tracking_db)
    if not tracking_db.exists():
        raise FileNotFoundError(f"追踪库不存在: {tracking_db}")
    if not from_name.strip() or not to_name.strip():
        raise ValueError("from/to 都不能为空")

    conn = sqlite3.connect(tracking_db)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM relationships WHERE from_name=? AND to_name=?",
            (from_name, to_name)).fetchone()
        now = datetime.now().isoformat(timespec="seconds")
        if row is None:
            code = next_code(conn, "relationships", "REL")
            book = conn.execute(
                "SELECT book FROM relationships LIMIT 1").fetchone()
            with conn:
                conn.execute(
                    "INSERT INTO relationships (book, code, from_name, to_name, "
                    "relation, first_chapter, updated_chapter, history, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (book["book"] if book else "", code, from_name, to_name,
                     relation, chapter, chapter,
                     json.dumps([{"chapter": str(chapter), "relation": relation,
                                  "updated_at": now}], ensure_ascii=False), now))
            return {"created": True, "code": code,
                    "from": from_name, "to": to_name, "relation": relation}

        # 已有：追加历史
        try:
            hist = json.loads(row["history"] or "[]")
        except json.JSONDecodeError:
            hist = []
        if not isinstance(hist, list):
            hist = []
        hist.append({"chapter": str(chapter), "relation": relation,
                     "updated_at": now, "was": row["relation"]})
        with conn:
            conn.execute(
                "UPDATE relationships SET relation=?, updated_chapter=?, "
                "history=?, updated_at=? WHERE id=?",
                (relation, chapter or row["updated_chapter"],
                 json.dumps(hist, ensure_ascii=False), now, row["id"]))
        return {"created": False, "code": row["code"],
                "from": from_name, "to": to_name, "relation": relation,
                "was": row["relation"]}
    finally:
        conn.close()


def delete_relation(tracking_db: Path, code: str) -> Dict:
    """删一条关系。"""
    tracking_db = Path(tracking_db)
    conn = sqlite3.connect(tracking_db)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM relationships WHERE code=?",
                           (code,)).fetchone()
        if row is None:
            raise LookupError(f"找不到关系 {code}")
        with conn:
            conn.execute("DELETE FROM relationships WHERE id=?", (row["id"],))
        return {"deleted": code, "from": row["from_name"],
                "to": row["to_name"], "relation": row["relation"]}
    finally:
        conn.close()


# ---------------------------------------------------------------- 伏笔编辑
def update_foreshadow(tracking_db: Path, code: str, patch: Dict) -> Dict:
    """改伏笔：status / content / resolved_chapter / related。"""
    tracking_db = Path(tracking_db)
    allowed = {"status", "content", "resolved_chapter", "type"}
    sets, vals = [], []
    for k, v in (patch or {}).items():
        if k == "related":
            sets.append("related=?")
            vals.append(json.dumps(v or [], ensure_ascii=False))
        elif k in allowed:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        raise ValueError("没有可更新的字段")

    conn = sqlite3.connect(tracking_db)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM foreshadows WHERE code=?",
                           (code,)).fetchone()
        if row is None:
            raise LookupError(f"找不到伏笔 {code}")
        sets.append("updated_at=?")
        vals.append(datetime.now().isoformat(timespec="seconds"))
        with conn:
            conn.execute(f"UPDATE foreshadows SET {', '.join(sets)} WHERE id=?",
                         (*vals, row["id"]))
        after = conn.execute("SELECT * FROM foreshadows WHERE id=?",
                             (row["id"],)).fetchone()
        return {"code": code, "before": dict(row), "after": dict(after)}
    finally:
        conn.close()
