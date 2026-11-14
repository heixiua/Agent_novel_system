"""
追踪表 SQLite 化（2026-11-07）

把 tracking_db/<书>/ 下的 5 个 JSON 迁进单个 SQLite 库 tracking.db。
借鉴 StoryMemory-Studio 的做法：实体按 (project, name) 唯一，用
INSERT ... ON CONFLICT DO UPDATE 保证**重跑幂等**，空字段不覆盖旧值。

JSON 文件保留原样，作为导出格式与人工可读副本；SQLite 成为唯一的读源。

用法：
    python migrate_tracking_to_sqlite.py            # 建库并导入 JSON + 第4-5章补录
    python migrate_tracking_to_sqlite.py --report   # 只打印当前库里有什么
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TRACKING_DIR = PROJECT_ROOT / "tracking_db"
BOOK = "九曲锈河"
DB_PATH = TRACKING_DIR / f"{BOOK}.db"
RECOVERY_JSON = Path(__file__).resolve().parent / "recovery" / "ch04_05_recovery.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    book          TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- character / location / artifact
    code          TEXT,                   -- 人类可读编号 CHAR_001 / LOC_001 / ART_001
    name          TEXT NOT NULL,
    type          TEXT DEFAULT '',
    first_chapter INTEGER,
    last_chapter  INTEGER,
    status        TEXT DEFAULT 'active',
    owner         TEXT DEFAULT '',
    description   TEXT DEFAULT '',
    attributes    TEXT DEFAULT '{}',      -- JSON
    relationships TEXT DEFAULT '[]',      -- JSON array of codes
    source        TEXT DEFAULT 'json',    -- json / recovery / manual
    updated_at    TEXT,
    UNIQUE(book, kind, name)
);

CREATE TABLE IF NOT EXISTS relationships (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    book        TEXT NOT NULL,
    code        TEXT,
    from_name   TEXT NOT NULL,
    to_name     TEXT NOT NULL,
    relation    TEXT NOT NULL,
    first_chapter INTEGER,
    updated_chapter INTEGER,
    history     TEXT DEFAULT '[]',        -- JSON
    updated_at  TEXT,
    UNIQUE(book, from_name, to_name, relation)
);

CREATE TABLE IF NOT EXISTS foreshadows (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    book             TEXT NOT NULL,
    code             TEXT,                -- F001 …
    content          TEXT NOT NULL,
    type             TEXT DEFAULT '',
    planted_chapter  INTEGER,
    mentioned        TEXT DEFAULT '[]',   -- JSON array of chapters
    resolved_chapter INTEGER,
    status           TEXT DEFAULT 'active',
    related          TEXT DEFAULT '[]',   -- JSON array of names
    -- 纯代码伏笔风险分级用：距上次提及多少章
    gap_chapters     INTEGER,
    risk             TEXT,                -- low(<=3) / medium(8-14) / high(>=15) / stale(未回收且无提及)
    updated_at       TEXT,
    UNIQUE(book, content)
);

CREATE INDEX IF NOT EXISTS idx_entities_kind ON entities(book, kind);
CREATE INDEX IF NOT EXISTS idx_foreshadow_status ON foreshadows(book, status);
"""

# JSON 字段 → 列 的映射（各表 first/last 出现章的字段名不统一，这里统一成整数章号）
KIND_BY_FILE = {
    "characters": "character",
    "locations": "location",
    "artifacts": "artifact",
}


def chapter_of(value) -> int | None:
    """把「第5章」/ "5" / 5 统一成 int；解析不出返回 None。"""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else None


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def upsert_entity(cur, book, kind, item, source, now):
    name = item.get("name")
    if not name:
        return None
    first = chapter_of(item.get("first_appear", item.get("first_appear_chapter")))
    last = chapter_of(item.get("last_appear", item.get("last_appear_chapter")))
    if last is None:
        last = first  # 只给了首现章的补录条目，末现章同为首现章
    cur.execute(
        """INSERT INTO entities (book, kind, code, name, type, first_chapter, last_chapter,
                                 status, owner, description, attributes, relationships,
                                 source, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(book, kind, name) DO UPDATE SET
             code          = COALESCE(NULLIF(excluded.code,''), entities.code),
             type          = COALESCE(NULLIF(excluded.type,''), entities.type),
             first_chapter = COALESCE(entities.first_chapter, excluded.first_chapter),
             last_chapter  = MAX(COALESCE(entities.last_chapter,0), COALESCE(excluded.last_chapter,0)),
             status        = COALESCE(NULLIF(excluded.status,''), entities.status),
             owner         = COALESCE(NULLIF(excluded.owner,''), entities.owner),
             description   = COALESCE(NULLIF(excluded.description,''), entities.description),
             attributes    = CASE WHEN excluded.attributes = '{}' THEN entities.attributes
                                  ELSE excluded.attributes END,
             relationships = CASE WHEN excluded.relationships = '[]' THEN entities.relationships
                                  ELSE excluded.relationships END,
             source        = excluded.source,
             updated_at    = excluded.updated_at""",
        (
            book, kind, item.get("id", ""), name, item.get("type", ""),
            first, last,
            item.get("status", "active"), item.get("owner", ""), item.get("description", ""),
            json.dumps(item.get("attributes", {}), ensure_ascii=False),
            json.dumps(item.get("relationships", []), ensure_ascii=False),
            source, now,
        ),
    )
    return name


def score_foreshadow(risk_now: int, planted: int | None, mentioned: list, resolved: int | None):
    """StoryMemory-Studio payoff_recommender 的简化版：纯代码，零 LLM。"""
    if resolved:
        return 0, "resolved"
    last = max([planted or 0] + list(mentioned or []))
    gap = max(0, risk_now - last)
    if gap >= 15:
        return gap, "high"
    if gap >= 8:
        return gap, "medium"
    return gap, "low"


def progress_chapter(cur) -> int:
    """当前进度章 = 库内所有实体/伏笔出现过的最大章号。
    写死章号会让补录新章后风险分级永远算 low。"""
    val = cur.execute(
        """SELECT MAX(ch) FROM (
             SELECT MAX(last_chapter) ch FROM entities WHERE book=?
             UNION ALL SELECT MAX(first_chapter) FROM entities WHERE book=?
             UNION ALL SELECT MAX(planted_chapter) FROM foreshadows WHERE book=?
             UNION ALL SELECT MAX(resolved_chapter) FROM foreshadows WHERE book=?)""",
        (BOOK, BOOK, BOOK, BOOK),
    ).fetchone()[0]
    return int(val or 0)


def recompute_foreshadow_risk(cur, now: str) -> int:
    """在全部数据落库后统一按进度章重算伏笔风险。
    插入阶段各自算会用到不完整的进度，这里以全库为准重算一次（幂等）。"""
    now_ch = progress_chapter(cur)
    rows = cur.execute(
        "SELECT id, planted_chapter, mentioned, resolved_chapter FROM foreshadows WHERE book=?",
        (BOOK,),
    ).fetchall()
    for fid, planted, mentioned, resolved in rows:
        gap, risk = score_foreshadow(now_ch, planted, json.loads(mentioned or "[]"), resolved)
        cur.execute("UPDATE foreshadows SET gap_chapters=?, risk=?, updated_at=? WHERE id=?",
                    (gap, risk, now, fid))
    print(f"[风险] 以第{now_ch}章为进度，重算 {len(rows)} 条伏笔风险")
    return now_ch


def export_json(conn, now: str) -> int:
    """SQLite → JSON 反向导出。

    JSON 是人工可读副本与 git diff 载体，不再是读源；每次迁移后重写一次，
    保证「人看的文件」和「程序读的库」不会各说各话。
    """
    conn.row_factory = sqlite3.Row
    book_dir = TRACKING_DIR / BOOK
    book_dir.mkdir(parents=True, exist_ok=True)
    written = 0

    def meta(existing):
        prev = existing.get("_meta", {}) if isinstance(existing, dict) else {}
        return {"book": BOOK, "created": prev.get("created", now), "updated": now,
                "_read_source": f"tracking_db/{BOOK}.db"}

    def old(path):
        return load_json(path) if path.exists() else {}

    for table, kind in KIND_BY_FILE.items():
        path = book_dir / f"{table}.json"
        rows = conn.execute("SELECT * FROM entities WHERE book=? AND kind=? ORDER BY id",
                            (BOOK, kind)).fetchall()
        items = []
        for r in rows:
            item = {
                "id": r["code"] or "", "name": r["name"], "type": r["type"] or "",
                "first_appear": f"第{r['first_chapter']}章" if r["first_chapter"] else "",
                "last_appear": f"第{r['last_chapter']}章" if r["last_chapter"] else "",
                "status": r["status"] or "active",
                "added_by": r["source"] or "json",
                "attributes": json.loads(r["attributes"] or "{}"),
            }
            if kind == "artifact":
                item["owner"] = r["owner"] or ""
                item["description"] = r["description"] or ""
            elif kind == "character":
                item["relationships"] = json.loads(r["relationships"] or "[]")
            else:
                item["description"] = r["description"] or ""
            items.append(item)
        path.write_text(
            json.dumps({"_meta": meta(old(path)), table: items},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        written += 1

    path = book_dir / "relationships.json"
    rels = [
        {"id": r["code"] or "", "from": r["from_name"], "to": r["to_name"],
         "relation": r["relation"],
         "established_chapter": str(r["first_chapter"] or ""),
         "updated_chapter": str(r["updated_chapter"] or ""),
         "history": json.loads(r["history"] or "[]")}
        for r in conn.execute("SELECT * FROM relationships WHERE book=? ORDER BY id",
                              (BOOK,)).fetchall()
    ]
    path.write_text(json.dumps({"_meta": meta(old(path)), "relationships": rels},
                               ensure_ascii=False, indent=2), encoding="utf-8")

    path = book_dir / "foreshadows.json"
    fores = [
        {"id": r["code"] or "", "content": r["content"], "type": r["type"] or "",
         "planted_chapter": r["planted_chapter"],
         "mentioned_chapters": json.loads(r["mentioned"] or "[]"),
         "resolved_chapter": r["resolved_chapter"], "status": r["status"] or "active",
         "related_characters": json.loads(r["related"] or "[]")}
        for r in conn.execute("SELECT * FROM foreshadows WHERE book=? ORDER BY id",
                              (BOOK,)).fetchall()
    ]
    path.write_text(json.dumps({"_meta": meta(old(path)), "foreshadows": fores},
                               ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[导出] 已把 {written + 2} 个 JSON 重写为 SQLite 的镜像（人工可读副本）")
    return written


def main(report_only: bool) -> int:
    now = datetime.now().isoformat(timespec="seconds")

    if report_only:
        if not DB_PATH.exists():
            print(f"[ERR] 还没有 {DB_PATH.name}，先不带 --report 跑一次迁移")
            return 1
        conn = sqlite3.connect(str(DB_PATH))
        for kind, n in conn.execute("SELECT kind, COUNT(*) FROM entities GROUP BY kind"):
            print(f"  {kind}: {n}")
        print(f"  relationships: {conn.execute('SELECT COUNT(*) FROM relationships').fetchone()[0]}")
        print(f"  foreshadows:   {conn.execute('SELECT COUNT(*) FROM foreshadows').fetchone()[0]}")
        print("  伏笔风险（截至第5章）:")
        for code, gap, risk, content in conn.execute(
            "SELECT code, gap_chapters, risk, substr(content,1,40) FROM foreshadows ORDER BY risk DESC, gap_chapters DESC"
        ):
            print(f"    [{risk:6}] 隔{gap:>2}章 {code} {content}")
        conn.close()
        return 0

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.executescript(SCHEMA)

    book_dir = TRACKING_DIR / BOOK
    counts = {"character": 0, "location": 0, "artifact": 0}

    # ---- 1. 导入现有 JSON ----
    for table, kind in KIND_BY_FILE.items():
        data = load_json(book_dir / f"{table}.json")
        for item in data.get(table, []):
            if upsert_entity(cur, BOOK, kind, item, "json", now):
                counts[kind] += 1

    rel_data = load_json(book_dir / "relationships.json")
    rel_n = 0
    for item in rel_data.get("relationships", []):
        cur.execute(
            """INSERT INTO relationships (book, code, from_name, to_name, relation,
                                          first_chapter, updated_chapter, history, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(book, from_name, to_name, relation) DO UPDATE SET
                 code = COALESCE(NULLIF(excluded.code,''), relationships.code),
                 updated_chapter = MAX(COALESCE(relationships.updated_chapter,0),
                                       COALESCE(excluded.updated_chapter,0)),
                 history = excluded.history,
                 updated_at = excluded.updated_at""",
            (BOOK, item.get("id", ""), item.get("from", ""), item.get("to", ""),
             item.get("relation", ""), chapter_of(item.get("established_chapter")),
             chapter_of(item.get("updated_chapter")),
             json.dumps(item.get("history", []), ensure_ascii=False), now),
        )
        rel_n += 1

    fore_data = load_json(book_dir / "foreshadows.json")
    fore_n = 0
    for item in fore_data.get("foreshadows", []):
        cur.execute(
            """INSERT INTO foreshadows (book, code, content, type, planted_chapter, mentioned,
                                        resolved_chapter, status, related, gap_chapters, risk, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(book, content) DO UPDATE SET
                 code = COALESCE(NULLIF(excluded.code,''), foreshadows.code),
                 mentioned = excluded.mentioned,
                 gap_chapters = excluded.gap_chapters,
                 risk = excluded.risk,
                 updated_at = excluded.updated_at""",
            (BOOK, item.get("id", ""), item.get("content", ""), item.get("type", ""),
             item.get("planted_chapter"),
             json.dumps(item.get("mentioned_chapters", []), ensure_ascii=False),
             item.get("resolved_chapter"), item.get("status", "active"),
             json.dumps(item.get("related_characters", []), ensure_ascii=False),
             None, None, now),   # gap/risk 由 recompute_foreshadow_risk 统一填
        )
        fore_n += 1

    print(f"[JSON] 实体 {counts}，关系 {rel_n}，伏笔 {fore_n}")
    conn.commit()

    # ---- 2. 套用第4-5章人工补录 ----
    rec = load_json(RECOVERY_JSON)
    if rec:
        # 先改名，避免"新条目已插入 -> 改名撞唯一键"
        for rn in rec.get("renames", []):
            target = cur.execute(
                "SELECT id FROM entities WHERE book=? AND kind='character' AND name=?",
                (BOOK, rn["to"]),
            ).fetchone()
            source = cur.execute(
                "SELECT id FROM entities WHERE book=? AND code=? AND name=?",
                (BOOK, rn["id"], rn["from"]),
            ).fetchone()
            if not source:
                continue  # 已经改过（或从未有旧名）——幂等
            if target:
                # 目标名已存在：把旧行的信息并入目标行后删除旧行，避免同人双条目
                cur.execute(
                    "UPDATE entities SET attributes = CASE WHEN attributes='{}' THEN ? ELSE attributes END, "
                    "updated_at = ? WHERE id = ?",
                    (json.dumps({"曾用名": rn["from"], "合并说明": rn["reason"]}, ensure_ascii=False),
                     now, target[0]),
                )
                cur.execute("DELETE FROM entities WHERE id = ?", (source[0],))
                print(f"[改名] {rn['id']}: {rn['from']} → {rn['to']}（合并进已有条目）")
            else:
                cur.execute(
                    "UPDATE entities SET name = ?, source = 'recovery', updated_at = ? WHERE id = ?",
                    (rn["to"], now, source[0]),
                )
                print(f"[改名] {rn['id']}: {rn['from']} → {rn['to']}")

        for item in rec.get("characters", []):
            merge_code = item.get("merge_into_existing_id")
            if merge_code:
                # 同一个角色的新信息：按 code 更新既有行，不新建条目
                cur.execute(
                    "UPDATE entities SET type = COALESCE(NULLIF(?, ''), type), "
                    "attributes = ?, description = COALESCE(NULLIF(?, ''), description), "
                    "first_chapter = COALESCE(first_chapter, ?), "
                    "last_chapter = MAX(COALESCE(last_chapter,0), COALESCE(?,0)), "
                    "source = 'recovery', updated_at = ? "
                    "WHERE book = ? AND code = ?",
                    (item.get("type", ""),
                     json.dumps(item.get("attributes", {}), ensure_ascii=False),
                     item.get("note", ""), item.get("first_appear_chapter"),
                     item.get("last_appear_chapter"),
                     now, BOOK, merge_code),
                )
                print(f"[合并] {merge_code} ← {item['name']} 的属性")
                continue
            upsert_entity(cur, BOOK, "character", item, "recovery", now)
        for item in rec.get("locations", []):
            upsert_entity(cur, BOOK, "location", item, "recovery", now)
        for item in rec.get("artifacts", []):
            upsert_entity(cur, BOOK, "artifact", item, "recovery", now)
        for item in rec.get("foreshadows", []):
            cur.execute(
                """INSERT INTO foreshadows (book, content, type, planted_chapter, mentioned,
                                            status, related, gap_chapters, risk, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(book, content) DO UPDATE SET
                     type = COALESCE(NULLIF(excluded.type,''), foreshadows.type),
                     updated_at = excluded.updated_at""",
                (BOOK, item["content"], item.get("type", ""), item.get("planted_chapter"),
                 "[]", "active", json.dumps(item.get("related_characters", []), ensure_ascii=False),
                 None, None, now),
            )
        for item in rec.get("relationships", []):
            cur.execute(
                """INSERT INTO relationships (book, from_name, to_name, relation,
                                              first_chapter, updated_chapter, history, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(book, from_name, to_name, relation) DO UPDATE SET
                     updated_chapter = MAX(COALESCE(relationships.updated_chapter,0),
                                           COALESCE(excluded.updated_chapter,0)),
                     updated_at = excluded.updated_at""",
                (BOOK, item["from"], item["to"], item["relation"], item["chapter"],
                 item["chapter"], "[]", now),
            )

        # 补录里的 last_appear 更新（章号只增不减）
        for up in rec.get("existing_updates", []):
            if up.get("last_appear_chapter"):
                cur.execute(
                    "UPDATE entities SET last_chapter = ?, updated_at = ? "
                    "WHERE book = ? AND code = ? AND COALESCE(last_chapter,0) < ?",
                    (up["last_appear_chapter"], now, BOOK, up["id"], up["last_appear_chapter"]),
                )

        conn.commit()

        # 新实体没有 CHAR_/F_/REL_ 编号会导致下游 link/foreshadow 无法引用，按现有最大号续编
        def backfill_codes(table, id_col, prefix, like_pattern, extra_where=""):
            """给没有编号的行续编。like_pattern 匹配既有编号（各表格式不同：
            CHAR_001 / LOC_001 / ART_001 / REL_001 带下划线，伏笔 F001 不带）。"""
            rows = cur.execute(
                f"SELECT id FROM {table} WHERE book=? AND COALESCE({id_col},'')='' "
                f"{extra_where} ORDER BY id",
                (BOOK,),
            ).fetchall()
            if not rows:
                return
            maxn = 0
            for (code,) in cur.execute(
                f"SELECT {id_col} FROM {table} WHERE book=? AND COALESCE({id_col},'') LIKE ? "
                f"{extra_where}",
                (BOOK, like_pattern),
            ):
                digits = "".join(c for c in code if c.isdigit())
                maxn = max(maxn, int(digits) if digits else 0)
            for (eid,) in rows:
                maxn += 1
                cur.execute(f"UPDATE {table} SET {id_col}=? WHERE id=?",
                            (f"{prefix}{maxn:03d}", eid))
            print(f"[编号] {table} {prefix}* 补发 {len(rows)} 个（最新号 {prefix}{maxn:03d}）")

        backfill_codes("entities", "code", "CHAR_", "CHAR_%", "AND kind='character'")
        backfill_codes("entities", "code", "LOC_", "LOC_%", "AND kind='location'")
        backfill_codes("entities", "code", "ART_", "ART_%", "AND kind='artifact'")
        backfill_codes("foreshadows", "code", "F", "F___", "")
        backfill_codes("relationships", "code", "REL_", "REL_%", "")

        conn.commit()
        print(f"[补录] 已套用 {RECOVERY_JSON.name}")

    # ---- 3. 全库落定后统一重算伏笔风险 ----
    recompute_foreshadow_risk(cur, now)
    conn.commit()

    # ---- 4. 反向导出 JSON（人工可读副本）----
    export_json(conn, now)
    conn.close()
    print(f"[OK] 写入 {DB_PATH}")
    print("     下一步：python migrate_tracking_to_sqlite.py --report  查看结果")
    return 0


if __name__ == "__main__":
    sys.exit(main(report_only="--report" in sys.argv))
