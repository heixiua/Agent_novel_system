"""
追踪系统 — 追踪小说写作过程中动态新增的人物、法宝、关系链、伏笔等。

用法：
    python tracking_system.py init --book "九曲锈河"
    python tracking_system.py extract --chapter 1 --book "九曲锈河"
    python tracking_system.py list --book "九曲锈河" --type characters
    python tracking_system.py add --book "九曲锈河" --type character --data '{"name":"张三","role":"散修","first_appear":"第3章"}'
    python tracking_system.py link --book "九曲锈河" --from "林渊" --to "顾轻舟" --relation "观察者" --chapter 5
    python tracking_system.py foreshadow --id "H001" --status "mentioned" --chapter 10 --book "九曲锈河"
    python tracking_system.py report --book "九曲锈河"
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PYTHON_EXE = sys.executable
PYTHON_ARGS = []

TOOL_SCRIPTS_DIR = PROJECT_ROOT / "tool_scripts"
API_CALL_SCRIPT = TOOL_SCRIPTS_DIR / "codex_api_call.py"
sys.path.insert(0, str(TOOL_SCRIPTS_DIR))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
TRACKING_DIR = PROJECT_ROOT / "tracking_db"
CHAPTERS_DIR = bc.chapters_dir()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("tracking_system")


# ---------------------------------------------------------------------------
# 追踪表数据管理
# ---------------------------------------------------------------------------

class TrackingSystem:
    """追踪系统核心类，管理所有追踪表的读写与校验。"""

    def __init__(self, book_name: str):
        self.book_name = book_name
        self.book_dir = TRACKING_DIR / self._safe_name(book_name)
        self.book_dir.mkdir(parents=True, exist_ok=True)

        # 追踪表文件路径
        # 注意：这些 JSON 现已降级为**导出格式**。读源改为 tracking_db/<书>.db
        # （maintenance/migrate_tracking_to_sqlite.py 迁移生成）。_load() 在 SQLite
        # 库存在时会优先读库；_save() 仍写 JSON，供人工查看与 git diff。
        self._files = {
            "characters": self.book_dir / "characters.json",
            "artifacts": self.book_dir / "artifacts.json",
            "relationships": self.book_dir / "relationships.json",
            "foreshadows": self.book_dir / "foreshadows.json",
            "locations": self.book_dir / "locations.json",
            "group_image": self.book_dir / "group_image.json",
        }

    @staticmethod
    def _safe_name(name: str) -> str:
        """将书名转为安全的目录名"""
        return re.sub(r'[\\/:*?"<>|]', '_', name).strip()

    # ---- 读写 ----

    @property
    def _sqlite_path(self) -> Path:
        # 2026-11-08：统一走 book_context 的多书化路径（书库/<书>/05_追踪库/<书>.db），
        # 原来的 TRACKING_DIR/tracking_db/<书>.db 已是空壳/旧位置，不再写入。
        return bc.tracking_db_path(self.book_name)

    def _load(self, table: str) -> dict:
        """加载指定追踪表：优先 SQLite（唯一读源），无库时回退 JSON。"""
        if self._sqlite_path.exists() and table != "group_image":
            try:
                return self._load_from_sqlite(table)
            except Exception as e:
                logger.warning(f"SQLite 读取 {table} 失败，回退 JSON: {e}")
        path = self._files.get(table)
        if not path or not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning(f"追踪表 {table} JSON 解析失败，返回空数据")
            return {}

    def _load_from_sqlite(self, table: str) -> dict:
        """把 SQLite 行还原成与 JSON 相同的结构，保证下游代码零改动。"""
        import sqlite3

        conn = sqlite3.connect(f"file:{self._sqlite_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            if table in ("characters", "locations", "artifacts"):
                kind = {"characters": "character", "locations": "location",
                        "artifacts": "artifact"}[table]
                rows = conn.execute(
                    "SELECT * FROM entities WHERE book=? AND kind=? ORDER BY id",
                    (self.book_name, kind),
                ).fetchall()
                items = []
                for r in rows:
                    item = {
                        "id": r["code"] or "",
                        "name": r["name"],
                        "type": r["type"] or "",
                        "first_appear": f"第{r['first_chapter']}章" if r["first_chapter"] else "",
                        "last_appear": f"第{r['last_chapter']}章" if r["last_chapter"] else "",
                        "status": r["status"] or "active",
                        "attributes": json.loads(r["attributes"] or "{}"),
                        "description": r["description"] or "",
                    }
                    if kind == "artifact":
                        item["owner"] = r["owner"] or ""
                    if kind == "character":
                        item["relationships"] = json.loads(r["relationships"] or "[]")
                    items.append(item)
                return {table: items}

            if table == "relationships":
                rows = conn.execute(
                    "SELECT * FROM relationships WHERE book=? ORDER BY id",
                    (self.book_name,),
                ).fetchall()
                return {
                    "relationships": [
                        {
                            "id": r["code"] or "",
                            "from": r["from_name"], "to": r["to_name"],
                            "relation": r["relation"],
                            "established_chapter": str(r["first_chapter"] or ""),
                            "updated_chapter": str(r["updated_chapter"] or ""),
                            "history": json.loads(r["history"] or "[]"),
                        } for r in rows
                    ]
                }

            if table == "foreshadows":
                rows = conn.execute(
                    "SELECT * FROM foreshadows WHERE book=? ORDER BY id",
                    (self.book_name,),
                ).fetchall()
                return {
                    "foreshadows": [
                        {
                            "id": r["code"] or "",
                            "content": r["content"], "type": r["type"] or "",
                            "planted_chapter": r["planted_chapter"],
                            "mentioned_chapters": json.loads(r["mentioned"] or "[]"),
                            "resolved_chapter": r["resolved_chapter"],
                            "status": r["status"] or "active",
                            "related_characters": json.loads(r["related"] or "[]"),
                            # 三态分离（旧库无此列时兼容为默认值）
                            "revealed_to_reader": bool(r["revealed_to_reader"]) if "revealed_to_reader" in r.keys() else False,
                            "known_by": json.loads(r["known_by"] or "[]") if "known_by" in r.keys() else [],
                        } for r in rows
                    ]
                }
        finally:
            conn.close()
        return {}

    def _save(self, table: str, data: dict):
        """保存指定追踪表"""
        path = self._files.get(table)
        if not path:
            return
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _save(self, table: str, data: dict):
        """保存指定追踪表：JSON 供人工查看，SQLite 作为读源同步更新。"""
        path = self._files.get(table)
        if not path:
            return
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if table != "group_image":
            try:
                self._sync_sqlite(table, data)
            except Exception as e:
                logger.warning(f"同步 SQLite 追踪表 {table} 失败（JSON 已写入）: {e}")

    def _sync_sqlite(self, table: str, data: dict):
        """把整张表按 (book, 主键) 全量镜像进 SQLite。

        采用「删本书该表全部行 + 重插」而非增量，等价于 StoryMemory-Studio 的
        DELETE WHERE chapter_id=? 再重插：重跑同一章幂等，不会累积重复行。
        """
        import sqlite3

        db = self._sqlite_path
        first_run = not db.exists()
        conn = sqlite3.connect(str(db))
        try:
            if first_run:
                logger.warning(
                    f"追踪库 {db.name} 不存在，本次按 JSON 新建。"
                    f"已有旧库的书请先跑 maintenance/migrate_tracking_to_sqlite.py"
                )
            conn.executescript(self._SQLITE_SCHEMA)

            # 幂等迁移：已存在的旧库没有三态列时补上（2026-11-08）
            if table == "foreshadows":
                existing = {row[1] for row in conn.execute(
                    "PRAGMA table_info(foreshadows)").fetchall()}
                if "revealed_to_reader" not in existing:
                    conn.execute(
                        "ALTER TABLE foreshadows ADD COLUMN revealed_to_reader INTEGER DEFAULT 0")
                if "known_by" not in existing:
                    conn.execute(
                        "ALTER TABLE foreshadows ADD COLUMN known_by TEXT DEFAULT '[]'")

            if table in ("characters", "locations", "artifacts"):
                kind = {"characters": "character", "locations": "location",
                        "artifacts": "artifact"}[table]
                conn.execute("DELETE FROM entities WHERE book=? AND kind=?",
                             (self.book_name, kind))
                for item in data.get(table, []):
                    name = item.get("name")
                    if not name:
                        continue
                    conn.execute(
                        """INSERT OR REPLACE INTO entities
                           (book, kind, code, name, type, first_chapter, last_chapter,
                            status, owner, description, attributes, relationships,
                            source, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (self.book_name, kind, item.get("id", ""), name,
                         item.get("type", ""),
                         self._chapter_of(item.get("first_appear")),
                         self._chapter_of(item.get("last_appear")),
                         item.get("status", "active"), item.get("owner", ""),
                         item.get("description", ""),
                         json.dumps(item.get("attributes", {}), ensure_ascii=False),
                         json.dumps(item.get("relationships", []), ensure_ascii=False),
                         "json_write", datetime.now().isoformat(timespec="seconds")),
                    )
            elif table == "relationships":
                conn.execute("DELETE FROM relationships WHERE book=?", (self.book_name,))
                for item in data.get("relationships", []):
                    conn.execute(
                        """INSERT OR REPLACE INTO relationships
                           (book, code, from_name, to_name, relation,
                            first_chapter, updated_chapter, history, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (self.book_name, item.get("id", ""), item.get("from", ""),
                         item.get("to", ""), item.get("relation", ""),
                         self._chapter_of(item.get("established_chapter")),
                         self._chapter_of(item.get("updated_chapter")),
                         json.dumps(item.get("history", []), ensure_ascii=False),
                         datetime.now().isoformat(timespec="seconds")),
                    )
            elif table == "foreshadows":
                conn.execute("DELETE FROM foreshadows WHERE book=?", (self.book_name,))
                for item in data.get("foreshadows", []):
                    revealed = 1 if item.get("revealed_to_reader") else 0
                    known_by = item.get("known_by", [])
                    if known_by is None:
                        known_by = []
                    conn.execute(
                        """INSERT OR REPLACE INTO foreshadows
                           (book, code, content, type, planted_chapter, mentioned,
                            resolved_chapter, status, related, gap_chapters, risk, updated_at,
                            revealed_to_reader, known_by)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (self.book_name, item.get("id", ""), item.get("content", ""),
                         item.get("type", ""), item.get("planted_chapter"),
                         json.dumps(item.get("mentioned_chapters", []), ensure_ascii=False),
                         item.get("resolved_chapter"), item.get("status", "active"),
                         json.dumps(item.get("related_characters", []), ensure_ascii=False),
                         None, None, datetime.now().isoformat(timespec="seconds"),
                         revealed, json.dumps(known_by, ensure_ascii=False)),
                    )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _chapter_of(value) -> Optional[int]:
        """「第5章」/ "5" / 5 → int；解析不出返回 None。"""
        if value is None:
            return None
        if isinstance(value, int):
            return value
        digits = "".join(ch for ch in str(value) if ch.isdigit())
        return int(digits) if digits else None

    # 与 maintenance/migrate_tracking_to_sqlite.py 保持一致的表结构
    _SQLITE_SCHEMA = """
    CREATE TABLE IF NOT EXISTS entities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book TEXT NOT NULL, kind TEXT NOT NULL, code TEXT, name TEXT NOT NULL,
        type TEXT DEFAULT '', first_chapter INTEGER, last_chapter INTEGER,
        status TEXT DEFAULT 'active', owner TEXT DEFAULT '', description TEXT DEFAULT '',
        attributes TEXT DEFAULT '{}', relationships TEXT DEFAULT '[]',
        source TEXT DEFAULT 'json', updated_at TEXT,
        UNIQUE(book, kind, name)
    );
    CREATE TABLE IF NOT EXISTS relationships (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book TEXT NOT NULL, code TEXT, from_name TEXT NOT NULL, to_name TEXT NOT NULL,
        relation TEXT NOT NULL, first_chapter INTEGER, updated_chapter INTEGER,
        history TEXT DEFAULT '[]', updated_at TEXT,
        UNIQUE(book, from_name, to_name, relation)
    );
    CREATE TABLE IF NOT EXISTS foreshadows (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book TEXT NOT NULL, code TEXT, content TEXT NOT NULL, type TEXT DEFAULT '',
        planted_chapter INTEGER, mentioned TEXT DEFAULT '[]', resolved_chapter INTEGER,
        status TEXT DEFAULT 'active', related TEXT DEFAULT '[]',
        gap_chapters INTEGER, risk TEXT, updated_at TEXT,
        revealed_to_reader INTEGER DEFAULT 0,
        known_by TEXT DEFAULT '[]',
        UNIQUE(book, content)
    );
    """

    # ---- 初始化 ----

    def init(self):
        """初始化新书的追踪表"""
        if any(p.exists() for p in self._files.values()):
            logger.warning(f"书「{self.book_name}」的追踪表已存在，跳过初始化")
            return False

        now = datetime.now().isoformat()
        templates = {
            "characters": {
                "_meta": {"book": self.book_name, "created": now, "updated": now},
                "characters": [],
            },
            "artifacts": {
                "_meta": {"book": self.book_name, "created": now, "updated": now},
                "artifacts": [],
            },
            "relationships": {
                "_meta": {"book": self.book_name, "created": now, "updated": now},
                "relationships": [],
            },
            "foreshadows": {
                "_meta": {"book": self.book_name, "created": now, "updated": now},
                "foreshadows": [],
            },
            "locations": {
                "_meta": {"book": self.book_name, "created": now, "updated": now},
                "locations": [],
            },
            "group_image": {
                "_meta": {"book": self.book_name, "created": now, "updated": now},
                "characters": [],
            },
        }

        for table, data in templates.items():
            self._save(table, data)

        logger.info(f"✅ 书「{self.book_name}」的追踪表已初始化")
        logger.info(f"   存储路径: {self.book_dir}")
        return True

    def _touch_meta(self, table: str):
        """更新追踪表的 _meta.updated 时间戳"""
        data = self._load(table)
        if "_meta" not in data:
            data["_meta"] = {"book": self.book_name, "created": datetime.now().isoformat()}
        data["_meta"]["updated"] = datetime.now().isoformat()
        self._save(table, data)

    # ---- 生成ID ----

    def _gen_char_id(self) -> str:
        data = self._load("characters")
        chars = data.get("characters", [])
        max_id = 0
        for c in chars:
            cid = c.get("id", "")
            m = re.match(r"CHAR_(\d+)", cid)
            if m:
                max_id = max(max_id, int(m.group(1)))
        return f"CHAR_{max_id + 1:03d}"

    def _gen_hook_id(self) -> str:
        data = self._load("foreshadows")
        hooks = data.get("foreshadows", [])
        max_id = 0
        for h in hooks:
            hid = h.get("id", "")
            m = re.match(r"F(\d+)", hid)
            if m:
                max_id = max(max_id, int(m.group(1)))
        return f"F{max_id + 1:03d}"

    def _gen_rel_id(self) -> str:
        data = self._load("relationships")
        rels = data.get("relationships", [])
        max_id = 0
        for r in rels:
            rid = r.get("id", "")
            m = re.match(r"REL_(\d+)", rid)
            if m:
                max_id = max(max_id, int(m.group(1)))
        return f"REL_{max_id + 1:03d}"

    def _gen_loc_id(self) -> str:
        data = self._load("locations")
        locs = data.get("locations", [])
        max_id = 0
        for l in locs:
            lid = l.get("id", "")
            m = re.match(r"LOC_(\d+)", lid)
            if m:
                max_id = max(max_id, int(m.group(1)))
        return f"LOC_{max_id + 1:03d}"

    def _gen_art_id(self) -> str:
        data = self._load("artifacts")
        arts = data.get("artifacts", [])
        max_id = 0
        for a in arts:
            aid = a.get("id", "")
            m = re.match(r"ART_(\d+)", aid)
            if m:
                max_id = max(max_id, int(m.group(1)))
        return f"ART_{max_id + 1:03d}"

    # ---- 添加人物 ----

    def add_character(self, data: dict):
        """添加新人物到追踪表"""
        table = self._load("characters")
        chars = table.get("characters", [])

        name = data.get("name", "")
        if not name:
            logger.error("人物名称不能为空")
            return None

        # 检查重复
        for c in chars:
            if c.get("name") == name:
                logger.warning(f"人物「{name}」已存在 (id={c.get('id')})，跳过添加")
                return c.get("id")

        char_id = self._gen_char_id()
        chapter = data.get("first_appear", "")

        entry = {
            "id": char_id,
            "name": name,
            "type": data.get("type", "配角"),
            "first_appear": chapter,
            "last_appear": chapter,
            "status": "active",
            "added_by": data.get("added_by", "agent"),
            "added_at": chapter,
            "attributes": data.get("attributes", {}),
            "relationships": data.get("relationships", []),
        }

        chars.append(entry)
        table["characters"] = chars
        self._save("characters", table)
        self._touch_meta("characters")
        logger.info(f"✅ 人物「{name}」已添加 (id={char_id})")
        return char_id

    # ---- 添加法宝 ----

    def add_artifact(self, data: dict):
        """添加新法宝/道具"""
        table = self._load("artifacts")
        arts = table.get("artifacts", [])

        name = data.get("name", "")
        if not name:
            logger.error("法宝名称不能为空")
            return None

        for a in arts:
            if a.get("name") == name:
                logger.warning(f"法宝「{name}」已存在 (id={a.get('id')})，跳过添加")
                return a.get("id")

        art_id = self._gen_art_id()
        chapter = data.get("first_appear", "")

        entry = {
            "id": art_id,
            "name": name,
            "type": data.get("type", "法器"),
            "first_appear": chapter,
            "last_appear": chapter,
            "status": "active",
            "added_by": data.get("added_by", "agent"),
            "added_at": chapter,
            "attributes": data.get("attributes", {}),
            "owner": data.get("owner", ""),
            "description": data.get("description", ""),
        }

        arts.append(entry)
        table["artifacts"] = arts
        self._save("artifacts", table)
        self._touch_meta("artifacts")
        logger.info(f"✅ 法宝「{name}」已添加 (id={art_id})")
        return art_id

    # ---- 添加地点 ----

    def add_location(self, data: dict):
        """添加新地点"""
        table = self._load("locations")
        locs = table.get("locations", [])

        name = data.get("name", "")
        if not name:
            logger.error("地点名称不能为空")
            return None

        for l in locs:
            if l.get("name") == name:
                logger.warning(f"地点「{name}」已存在 (id={l.get('id')})，跳过添加")
                return l.get("id")

        loc_id = self._gen_loc_id()
        chapter = data.get("first_appear", "")

        entry = {
            "id": loc_id,
            "name": name,
            "type": data.get("type", "城镇"),
            "first_appear": chapter,
            "last_appear": chapter,
            "status": "active",
            "added_by": data.get("added_by", "agent"),
            "added_at": chapter,
            "attributes": data.get("attributes", {}),
            "description": data.get("description", ""),
        }

        locs.append(entry)
        table["locations"] = locs
        self._save("locations", table)
        self._touch_meta("locations")
        logger.info(f"✅ 地点「{name}」已添加 (id={loc_id})")
        return loc_id

    # ---- 添加伏笔 ----

    def add_foreshadow(self, data: dict):
        """添加新伏笔"""
        table = self._load("foreshadows")
        hooks = table.get("foreshadows", [])

        content = data.get("content", "")
        if not content:
            logger.error("伏笔内容不能为空")
            return None

        hook_id = data.get("id") or self._gen_hook_id()
        chapter = data.get("planted_chapter", data.get("chapter", ""))

        # 章节号统一为整数
        planted_int = self._parse_chapter_num(chapter)

        entry = {
            "id": hook_id,
            "content": content,
            "type": data.get("type", "世界观"),
            "planted_chapter": planted_int or chapter,
            "mentioned_chapters": data.get("mentioned_chapters", []),
            "resolved_chapter": data.get("resolved_chapter"),
            "status": data.get("status", "active"),
            "related_characters": data.get("related_characters", []),
            # 三态分离：revealed_to_reader=是否已向读者揭示；known_by=哪些角色已知
            "revealed_to_reader": bool(data.get("revealed_to_reader", False)),
            "known_by": data.get("known_by", []),
        }

        hooks.append(entry)
        table["foreshadows"] = hooks
        self._save("foreshadows", table)
        self._touch_meta("foreshadows")
        logger.info(f"✅ 伏笔「{content[:40]}...」已添加 (id={hook_id})")
        return hook_id

    # ---- 群像追踪 ----

    def add_group_image_character(self, name: str, data: dict) -> str:
        """添加角色的群像追踪数据"""
        table = self._load("group_image")
        chars = table.get("characters", [])

        # 检查是否已存在
        for c in chars:
            if c.get("name") == name:
                logger.warning(f"角色「{name}」已在群像追踪表中 (id={c.get('id')})")
                return c.get("id")

        # 确保人物在 characters 追踪表中存在
        char_data = self._load("characters")
        existing_chars = char_data.get("characters", [])
        char_in_table = None
        for c in existing_chars:
            if c.get("name") == name:
                char_in_table = c
                break

        char_id = char_in_table.get("id") if char_in_table else self.add_character(
            {"name": name, "type": "配角", "added_by": "agent"}
        )

        if not char_id:
            char_id = self._gen_char_id()

        entry = {
            "id": char_id,
            "name": name,
            "arc_stage": data.get("arc_stage", "序章"),
            "motivation": data.get("motivation", ""),
            "growth_arc": data.get("growth_arc", ""),
            "independent_storyline": data.get("independent_storyline", ""),
            "tragic_flag": data.get("tragic_flag", False),
            "signature_action": data.get("signature_action", ""),
            "speech_pattern": data.get("speech_pattern", ""),
            "key_lines": data.get("key_lines", []),
            "emotional_rhythm": data.get("emotional_rhythm", {
                "current": "",
                "trend": "稳定",
            }),
            "relationships_with_others": data.get("relationships_with_others", []),
        }

        chars.append(entry)
        table["characters"] = chars
        self._save("group_image", table)
        self._touch_meta("group_image")
        logger.info(f"✅ 群像追踪「{name}」已添加 (id={char_id})")
        return char_id

    def update_arc_stage(self, name: str, stage: str, chapter: int) -> bool:
        """更新角色的弧线阶段"""
        table = self._load("group_image")
        chars = table.get("characters", [])

        for c in chars:
            if c.get("name") == name:
                c["arc_stage"] = stage
                table["characters"] = chars
                self._save("group_image", table)
                self._touch_meta("group_image")
                logger.info(f"✅ 角色「{name}」弧线阶段更新为: {stage} (第{chapter}章)")
                return True

        logger.warning(f"角色「{name}」不在群像追踪表中")
        return False

    def update_emotional_rhythm(self, name: str, current: str, trend: str, chapter: int) -> bool:
        """更新角色的情绪状态"""
        table = self._load("group_image")
        chars = table.get("characters", [])

        for c in chars:
            if c.get("name") == name:
                c["emotional_rhythm"] = {
                    "current": current,
                    "trend": trend,
                }
                table["characters"] = chars
                self._save("group_image", table)
                self._touch_meta("group_image")
                logger.info(f"✅ 角色「{name}」情绪更新为: {current} ({trend}) (第{chapter}章)")
                return True

        logger.warning(f"角色「{name}」不在群像追踪表中")
        return False

    def add_key_line(self, name: str, line: str) -> bool:
        """添加角色的关键台词"""
        table = self._load("group_image")
        chars = table.get("characters", [])

        for c in chars:
            if c.get("name") == name:
                c.setdefault("key_lines", []).append(line)
                table["characters"] = chars
                self._save("group_image", table)
                self._touch_meta("group_image")
                logger.info(f"✅ 角色「{name}」添加关键台词: {line[:40]}...")
                return True

        logger.warning(f"角色「{name}」不在群像追踪表中")
        return False

    def get_ensemble_health(self) -> dict:
        """检查群像健康度"""
        group_data = self._load("group_image")
        group_chars = group_data.get("characters", [])

        has_independent = [c for c in group_chars if c.get("independent_storyline")]
        no_independent = [c for c in group_chars if not c.get("independent_storyline")]
        warnings = []

        char_data = self._load("characters")
        all_chars = char_data.get("characters", [])
        max_ch = self._get_max_chapter()

        for gc in group_chars:
            name = gc.get("name", "")
            char_info = None
            for c in all_chars:
                if c.get("name") == name:
                    char_info = c
                    break
            last_appear = char_info.get("last_appear", "") if char_info else ""
            last_ch = self._parse_chapter_num(last_appear) if last_appear else None
            if max_ch and last_ch and (max_ch - last_ch) > 5:
                warnings.append(f"角色「{name}」已{max_ch - last_ch}章未出场 (末出: {last_appear})")

        return {
            "total": len(group_chars),
            "has_independent": len(has_independent),
            "no_independent": len(no_independent),
            "no_independent_names": [c.get("name") for c in no_independent],
            "warnings": warnings,
        }

    # ---- 关系链 ----

    def link_characters(self, from_name: str, to_name: str, relation: str, chapter):
        """添加或更新人物关系"""
        chars_table = self._load("characters")
        chars = chars_table.get("characters", [])

        # 查找两个人物
        from_char = None
        to_char = None
        for c in chars:
            if c.get("name") == from_name:
                from_char = c
            if c.get("name") == to_name:
                to_char = c

        if not from_char:
            logger.error(f"人物「{from_name}」未在追踪表中")
            return None
        if not to_char:
            logger.error(f"人物「{to_name}」未在追踪表中")
            return None

        chapter_str = self._format_chapter(chapter)

        # 关系表
        rel_table = self._load("relationships")
        rels = rel_table.get("relationships", [])

        # 检查是否已有关系
        rel_id = None
        for r in rels:
            participants = {r.get("from", ""), r.get("to", "")}
            if participants == {from_name, to_name}:
                rel_id = r.get("id")
                # 更新关系
                r["relation"] = relation
                r["updated_chapter"] = chapter_str
                if "history" not in r:
                    r["history"] = []
                r["history"].append({
                    "chapter": chapter_str,
                    "relation": relation,
                    "updated_at": datetime.now().isoformat(),
                })
                logger.info(f"✅ 关系「{from_name}」↔「{to_name}」已更新为: {relation}")
                break

        if not rel_id:
            rel_id = self._gen_rel_id()
            rels.append({
                "id": rel_id,
                "from": from_name,
                "to": to_name,
                "relation": relation,
                "established_chapter": chapter_str,
                "updated_chapter": chapter_str,
                "history": [{
                    "chapter": chapter_str,
                    "relation": relation,
                    "updated_at": datetime.now().isoformat(),
                }],
            })

        rel_table["relationships"] = rels
        self._save("relationships", rel_table)
        self._touch_meta("relationships")

        # 更新人物表中的关系引用
        for char_obj, name in [(from_char, from_name), (to_char, to_name)]:
            if rel_id not in char_obj.get("relationships", []):
                char_obj.setdefault("relationships", []).append(rel_id)
            # 更新最后出场
            char_obj["last_appear"] = self._max_chapter_str(
                char_obj.get("last_appear", ""), chapter_str
            )

        chars_table["characters"] = chars
        self._save("characters", chars_table)
        self._touch_meta("characters")

        return rel_id

    # ---- 伏笔状态更新 ----

    def update_foreshadow_status(self, hook_id: str, status: str, chapter):
        """更新伏笔状态"""
        table = self._load("foreshadows")
        hooks = table.get("foreshadows", [])

        target = None
        for h in hooks:
            if h.get("id") == hook_id:
                target = h
                break

        if not target:
            logger.error(f"伏笔 {hook_id} 不存在")
            return False

        chapter_int = self._parse_chapter_num(chapter)
        target["status"] = status

        if status == "mentioned":
            if chapter_int is not None and chapter_int not in target.get("mentioned_chapters", []):
                target.setdefault("mentioned_chapters", []).append(chapter_int)
        elif status == "resolved":
            if chapter_int is not None:
                target["resolved_chapter"] = chapter_int
            else:
                target["resolved_chapter"] = chapter

        table["foreshadows"] = hooks
        self._save("foreshadows", table)
        self._touch_meta("foreshadows")
        logger.info(f"✅ 伏笔 {hook_id} 状态已更新为: {status} (第{chapter}章)")
        return True

    def set_foreshadow_knowledge(self, hook_id: str, *, revealed_to_reader: bool = None,
                                 known_by: list = None) -> bool:
        """伏笔三态分离写入口（2026-11-08）。

        - revealed_to_reader：该伏笔是否已向读者揭示（正文里已经写破/亮明）。
        - known_by：哪些角色已知该信息（认知拓扑，防止角色未卜先知，
          也防止未揭示的「作者真相」被提前写进某角色的认知里）。
        """
        table = self._load("foreshadows")
        hooks = table.get("foreshadows", [])
        target = next((h for h in hooks if h.get("id") == hook_id), None)
        if not target:
            logger.error(f"伏笔 {hook_id} 不存在")
            return False
        if revealed_to_reader is not None:
            target["revealed_to_reader"] = bool(revealed_to_reader)
        if known_by is not None:
            target["known_by"] = list(known_by or [])
        table["foreshadows"] = hooks
        self._save("foreshadows", table)
        self._touch_meta("foreshadows")
        logger.info(f"✅ 伏笔 {hook_id} 知识态已更新: "
                     f"revealed={target.get('revealed_to_reader')}, known_by={target.get('known_by')}")
        return True

    # ---- 列表查看 ----

    def list_table(self, table_type: str) -> str:
        """列出追踪表内容"""
        type_map = {
            "characters": "characters",
            "character": "characters",
            "char": "characters",
            "artifacts": "artifacts",
            "artifact": "artifacts",
            "art": "artifacts",
            "relationships": "relationships",
            "relationship": "relationships",
            "relation": "relationships",
            "rel": "relationships",
            "foreshadows": "foreshadows",
            "foreshadow": "foreshadows",
            "hook": "foreshadows",
            "locations": "locations",
            "location": "locations",
            "loc": "locations",
            "group_image": "group_image",
            "group": "group_image",
            "ensemble": "group_image",
        }

        table_key = type_map.get(table_type.lower())
        if not table_key:
            return f"❌ 未知追踪表类型: {table_type}\n可用: characters, artifacts, relationships, foreshadows, locations, group_image"

        data = self._load(table_key)
        items = data.get(table_key, [])

        if not items:
            return f"📭 {table_key} 追踪表为空"

        lines = [f"📋 {table_key} 追踪表 ({len(items)}条):", "─" * 50]

        if table_key == "characters":
            for c in items:
                lines.append(
                    f"  [{c.get('id','?')}] {c.get('name','?')} "
                    f"| {c.get('type','?')} | 首出: {c.get('first_appear','?')} "
                    f"| 末出: {c.get('last_appear','?')} | {c.get('status','?')}"
                )
        elif table_key == "artifacts":
            for a in items:
                lines.append(
                    f"  [{a.get('id','?')}] {a.get('name','?')} "
                    f"| {a.get('type','?')} | 首出: {a.get('first_appear','?')} "
                    f"| 持有者: {a.get('owner','?')}"
                )
        elif table_key == "relationships":
            for r in items:
                lines.append(
                    f"  [{r.get('id','?')}] {r.get('from','?')} ↔ {r.get('to','?')} "
                    f"| {r.get('relation','?')} | 建立: {r.get('established_chapter','?')}"
                )
        elif table_key == "foreshadows":
            for h in items:
                lines.append(
                    f"  [{h.get('id','?')}] {h.get('content','?')[:50]}... "
                    f"| 类型: {h.get('type','?')} | 埋入: {h.get('planted_chapter','?')} "
                    f"| 状态: {h.get('status','?')}"
                )
        elif table_key == "locations":
            for l in items:
                lines.append(
                    f"  [{l.get('id','?')}] {l.get('name','?')} "
                    f"| {l.get('type','?')} | 首出: {l.get('first_appear','?')} "
                    f"| 末出: {l.get('last_appear','?')}"
                )
        elif table_key == "group_image":
            for gc in items:
                lines.append(
                    f"  [{gc.get('id','?')}] {gc.get('name','?')} "
                    f"| 弧线: {gc.get('arc_stage','?')} "
                    f"| 情绪: {gc.get('emotional_rhythm',{}).get('current','?')} "
                    f"| 独立故事线: {'✅' if gc.get('independent_storyline') else '❌'}"
                )

        return "\n".join(lines)

    # ---- 报告生成 ----

    def generate_report(self) -> str:
        """生成完整追踪报告"""
        lines = []
        lines.append("=" * 60)
        lines.append(f"  《{self.book_name}》追踪报告")
        lines.append(f"  生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append("=" * 60)

        # 人物统计
        chars_data = self._load("characters")
        chars = chars_data.get("characters", [])
        system_chars = [c for c in chars if c.get("added_by") == "system"]
        agent_chars = [c for c in chars if c.get("added_by") == "agent"]
        active_chars = [c for c in chars if c.get("status") == "active"]

        lines.append(f"\n📊 人物统计: {len(chars)}人 (预设{len(system_chars)} / Agent新增{len(agent_chars)} / 活跃{len(active_chars)})")

        # 法宝统计
        arts_data = self._load("artifacts")
        arts = arts_data.get("artifacts", [])
        lines.append(f"📊 法宝统计: {len(arts)}件")

        # 关系统计
        rels_data = self._load("relationships")
        rels = rels_data.get("relationships", [])
        lines.append(f"📊 关系链统计: {len(rels)}条")

        # 伏笔统计
        hooks_data = self._load("foreshadows")
        hooks = hooks_data.get("foreshadows", [])
        active_hooks = [h for h in hooks if h.get("status") == "active"]
        mentioned_hooks = [h for h in hooks if h.get("status") == "mentioned"]
        resolved_hooks = [h for h in hooks if h.get("status") == "resolved"]
        lines.append(f"📊 伏笔统计: {len(hooks)}个 (活跃{len(active_hooks)} / 提及{len(mentioned_hooks)} / 回收{len(resolved_hooks)})")

        # 地点统计
        locs_data = self._load("locations")
        locs = locs_data.get("locations", [])
        lines.append(f"📊 地点统计: {len(locs)}处")

        # 完整性检查
        lines.append("\n" + "─" * 50)
        lines.append("🔍 完整性检查")
        lines.append("─" * 50)

        warnings = []

        # 检查: 超过50章未回收的伏笔
        for h in hooks:
            if h.get("status") in ("active", "mentioned"):
                planted = h.get("planted_chapter")
                if isinstance(planted, int):
                    # 尝试获取当前最大章节号
                    max_ch = self._get_max_chapter()
                    if max_ch and max_ch - planted > 50:
                        warnings.append(
                            f"⚠️ 伏笔 {h.get('id')}「{h.get('content','')[:40]}...」"
                            f"已超过50章未回收 (埋入: 第{planted}章)"
                        )

        # 检查: 关系链对称性
        rels_list = rels_data.get("relationships", [])
        char_names = {c["name"] for c in chars}
        for r in rels_list:
            from_n = r.get("from", "")
            to_n = r.get("to", "")
            # 检查人物是否存在
            if from_n not in char_names:
                warnings.append(f"⚠️ 关系链 {r.get('id')} 中的人物「{from_n}」未在人物追踪表中")
            if to_n not in char_names:
                warnings.append(f"⚠️ 关系链 {r.get('id')} 中的人物「{to_n}」未在人物追踪表中")

        # 检查: 人物关系引用完整性
        for c in chars:
            for rid in c.get("relationships", []):
                found = any(r.get("id") == rid for r in rels_list)
                if not found:
                    warnings.append(f"⚠️ 人物「{c.get('name')}」引用了不存在的关系链 {rid}")

        if warnings:
            lines.append(f"\n发现 {len(warnings)} 个问题:")
            for w in warnings:
                lines.append(f"  {w}")
        else:
            lines.append("\n✅ 未发现完整性问题")

        # 群像健康度检查
        lines.append("\n" + "─" * 50)
        lines.append("🎭 群像健康度")
        lines.append("─" * 50)

        group_data = self._load("group_image")
        group_chars = group_data.get("characters", [])

        for gc in group_chars:
            name = gc.get("name", "?")
            arc = gc.get("arc_stage", "?")
            has_independent = bool(gc.get("independent_storyline"))
            tragic = gc.get("tragic_flag", False)

            # 检查最近出场
            char_data = self._load("characters")
            char_info = None
            for c in char_data.get("characters", []):
                if c.get("name") == name:
                    char_info = c
                    break

            last_appear = char_info.get("last_appear", "?") if char_info else "?"
            last_ch = self._parse_chapter_num(last_appear) if last_appear else None
            max_ch = self._get_max_chapter()

            warning = ""
            if max_ch and last_ch and (max_ch - last_ch) > 5:
                warning = f" ⚠️ 已{max_ch - last_ch}章未出场"

            tragic_mark = " 💀悲剧角色" if tragic else ""
            indie_mark = " ✅独立故事线" if has_independent else " ⚠️缺少独立故事线"

            lines.append(f"  [{gc.get('id','?')}] {name} | 弧线: {arc} | 末出: {last_appear}{tragic_mark}{indie_mark}{warning}")

        # 人物详情
        if chars:
            lines.append("\n" + "─" * 50)
            lines.append("👤 人物详情")
            lines.append("─" * 50)
            for c in chars:
                attrs = c.get("attributes", {})
                attr_str = ", ".join(f"{k}: {v}" for k, v in attrs.items()) if attrs else "无"
                lines.append(f"\n  [{c.get('id')}] {c.get('name')}")
                lines.append(f"    类型: {c.get('type')} | 首出: {c.get('first_appear')} | 末出: {c.get('last_appear')}")
                lines.append(f"    状态: {c.get('status')} | 来源: {c.get('added_by')}")
                lines.append(f"    属性: {attr_str}")

        # 伏笔详情
        if hooks:
            lines.append("\n" + "─" * 50)
            lines.append("📝 伏笔详情")
            lines.append("─" * 50)
            for h in hooks:
                status_icon = {"active": "🔴", "mentioned": "🟡", "resolved": "🟢"}.get(h.get("status"), "⚪")
                lines.append(f"\n  {status_icon} [{h.get('id')}] {h.get('content')}")
                lines.append(f"    类型: {h.get('type')} | 埋入: 第{h.get('planted_chapter')}章")
                if h.get("mentioned_chapters"):
                    lines.append(f"    提及: 第{', '.join(str(c) for c in h['mentioned_chapters'])}章")
                if h.get("resolved_chapter"):
                    lines.append(f"    回收: 第{h.get('resolved_chapter')}章")
                lines.append(f"    状态: {h.get('status')}")

        return "\n".join(lines)

    # ---- LLM 自动提取 ----

    def extract_from_chapter(self, chapter_num: int) -> dict:
        """从章节正文中提取新增人物、法宝、伏笔、关系变化"""
        chapter_path = CHAPTERS_DIR / f"第{chapter_num:02d}章.md"
        if not chapter_path.exists():
            logger.error(f"章节文件不存在: {chapter_path}")
            return {"success": False, "error": f"章节文件不存在: {chapter_path}"}

        content = chapter_path.read_text(encoding="utf-8")
        logger.info(f"📖 读取第{chapter_num}章正文 ({len(content)}字)")

        # 加载已有追踪数据作为上下文
        existing_chars = self._load("characters").get("characters", [])
        existing_arts = self._load("artifacts").get("artifacts", [])
        existing_hooks = self._load("foreshadows").get("foreshadows", [])
        existing_rels = self._load("relationships").get("relationships", [])

        known_names = json.dumps(
            [c["name"] for c in existing_chars], ensure_ascii=False
        )
        known_arts = json.dumps(
            [a["name"] for a in existing_arts], ensure_ascii=False
        )
        known_hooks = json.dumps(
            [{"id": h["id"], "content": h["content"], "status": h["status"]}
             for h in existing_hooks], ensure_ascii=False, indent=2
        )
        known_rels = json.dumps(
            [{"from": r["from"], "to": r["to"], "relation": r["relation"]}
             for r in existing_rels], ensure_ascii=False, indent=2
        )

        prompt = f"""你是一个小说追踪审计员。请仔细阅读以下章节正文，提取新增的追踪信息。

## 已有追踪数据（避免重复提取）

已知人物: {known_names}
已知法宝: {known_arts}
已知关系: {known_rels}
已知伏笔: {known_hooks}

## 第{chapter_num}章正文

{content[:12000]}

## 提取要求

请以JSON格式输出以下内容（只输出JSON，不要其他文字）：

```json
{{
  "new_characters": [
    {{
      "name": "人物名",
      "type": "主角/配角/反派/路人",
      "first_appear": "第{chapter_num}章",
      "attributes": {{"修为": "凡人", "身份": "铁匠学徒"}},
      "added_by": "agent"
    }}
  ],
  "new_artifacts": [
    {{
      "name": "法宝名",
      "type": "法器/法宝/丹药/功法/材料",
      "first_appear": "第{chapter_num}章",
      "owner": "持有者名",
      "description": "简要描述",
      "added_by": "agent"
    }}
  ],
  "new_relationships": [
    {{
      "from": "人物A",
      "to": "人物B",
      "relation": "师徒/盟友/敌对/亲人/暧昧",
      "chapter": "{chapter_num}"
    }}
  ],
  "new_foreshadows": [
    {{
      "content": "伏笔内容描述",
      "type": "物品/人物/事件/世界观",
      "planted_chapter": {chapter_num},
      "related_characters": ["关联人物名"]
    }}
  ],
  "foreshadow_updates": [
    {{
      "id": "已有伏笔ID",
      "status": "mentioned或resolved",
      "chapter": {chapter_num}
    }}
  ],
  "new_locations": [
    {{
      "name": "地点名",
      "type": "城镇/宗门/秘境/野外",
      "first_appear": "第{chapter_num}章",
      "description": "简要描述",
      "added_by": "agent"
    }}
  ]
}}
```

注意事项：
- 只提取本章新增的，已在"已知"列表中的不要重复添加
- 如果某类没有新增，返回空数组 []
- 伏笔updates要引用已有伏笔的id
- 人物type从以下选择：主角、配角、反派、路人
- 法宝type从以下选择：法器、法宝、丹药、功法、材料
- 关系从以下选择：师徒、盟友、敌对、亲人、暧昧、同门、主仆"""

        result = run_api_call(
            agent="auditor",
            prompt=prompt,
            max_tokens=4096,
            temperature=0.2,
        )

        if not result.get("success"):
            return {"success": False, "error": result.get("error", "API调用失败")}

        # 解析LLM返回的JSON
        raw = result.get("content", "")
        parsed = self._parse_json_from_response(raw)

        if not parsed:
            return {"success": False, "error": "无法解析LLM返回的JSON"}

        # 应用提取结果
        stats = self._apply_extraction(parsed, chapter_num)

        return {"success": True, "stats": stats, "raw": parsed}

    def _parse_json_from_response(self, raw: str) -> Optional[dict]:
        """从LLM响应中提取JSON"""
        # 尝试直接解析
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass

        # 尝试提取 ```json ... ``` 代码块
        m = re.search(r'```json\s*\n(.*?)\n```', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1).strip())
            except json.JSONDecodeError:
                pass

        # 尝试提取 {...} 最外层
        m = re.search(r'\{[\s\S]*\}', raw)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass

        logger.error(f"无法解析LLM响应: {raw[:500]}")
        return None

    def _apply_extraction(self, parsed: dict, chapter_num: int) -> dict:
        """将LLM提取结果应用到追踪表"""
        stats = {
            "new_characters": 0,
            "new_artifacts": 0,
            "new_relationships": 0,
            "new_foreshadows": 0,
            "new_locations": 0,
            "foreshadow_updates": 0,
        }

        for c in parsed.get("new_characters", []):
            if c.get("name"):
                self.add_character(c)
                stats["new_characters"] += 1

        for a in parsed.get("new_artifacts", []):
            if a.get("name"):
                self.add_artifact(a)
                stats["new_artifacts"] += 1

        for r in parsed.get("new_relationships", []):
            if r.get("from") and r.get("to") and r.get("relation"):
                self.link_characters(
                    r["from"], r["to"],
                    r["relation"],
                    r.get("chapter", chapter_num),
                )
                stats["new_relationships"] += 1

        # ── 自动发现的伏笔 → 走「提案」，不直接进台账（2026-11-10）
        #
        # 为什么改：实测第 1 章跑一次就自动新增 F006/F007/F008 三条。
        # 这些是 LLM 从正文里"觉得像伏笔"的东西，不受卷弧规划控制，
        # 会和手写的 F001-F005 混在一起，越积越多，最后没人知道哪条是真的。
        # 参考 novel-studio：AI 抽取先落提案，人工勾选采纳后才入账。
        # 现在自动发现的落 .proposals/facts，由人决定要不要提升为台账伏笔。
        for h in parsed.get("new_foreshadows", []):
            if not h.get("content"):
                continue
            h.setdefault("planted_chapter", chapter_num)
            _proposed = False
            try:
                from proposal import ProposalStore
                ProposalStore(self.book_name).propose(
                    "facts",
                    {"type": "new_foreshadow", **h},
                    note=f"第{chapter_num}章自动发现伏笔（未入台账，待人工采纳）",
                    chapter=chapter_num)
                _proposed = True
            except Exception:
                _proposed = False
            if not _proposed:
                # 提案机制不可用时才退回直接入账（保底不丢信息）
                self.add_foreshadow(h)
            stats["new_foreshadows"] += 1

        for l in parsed.get("new_locations", []):
            if l.get("name"):
                self.add_location(l)
                stats["new_locations"] += 1

        for u in parsed.get("foreshadow_updates", []):
            if u.get("id") and u.get("status"):
                self.update_foreshadow_status(
                    u["id"], u["status"],
                    u.get("chapter", chapter_num),
                )
                stats["foreshadow_updates"] += 1

        return stats

    # ---- 辅助方法 ----

    @staticmethod
    def _parse_chapter_num(chapter) -> Optional[int]:
        """从章节字符串中提取数字"""
        if isinstance(chapter, int):
            return chapter
        if isinstance(chapter, str):
            m = re.search(r'\d+', chapter)
            if m:
                return int(m.group(0))
        return None

    @staticmethod
    def _format_chapter(chapter) -> str:
        """格式化章节号"""
        if isinstance(chapter, int):
            return f"第{chapter}章"
        return str(chapter)

    @staticmethod
    def _max_chapter_str(a: str, b: str) -> str:
        """返回较大的章节号字符串"""
        na = TrackingSystem._parse_chapter_num(a)
        nb = TrackingSystem._parse_chapter_num(b)
        if na is not None and nb is not None:
            return a if na >= nb else b
        return b or a

    def _get_max_chapter(self) -> Optional[int]:
        """获取当前追踪到的最大章节号"""
        max_ch = 0
        chars = self._load("characters").get("characters", [])
        for c in chars:
            ch = self._parse_chapter_num(c.get("last_appear", ""))
            if ch is not None:
                max_ch = max(max_ch, ch)
        hooks = self._load("foreshadows").get("foreshadows", [])
        for h in hooks:
            ch = self._parse_chapter_num(h.get("planted_chapter", ""))
            if ch is not None:
                max_ch = max(max_ch, ch)
        return max_ch if max_ch > 0 else None


# ---------------------------------------------------------------------------
# API 调用辅助
# ---------------------------------------------------------------------------

def run_api_call(
    agent: str,
    prompt: str,
    max_tokens: int = 4096,
    temperature: float = 0.7,
) -> dict:
    """调用 codex_api_call.py"""
    if not API_CALL_SCRIPT.exists():
        return {
            "success": False,
            "error": f"API调用脚本不存在: {API_CALL_SCRIPT}",
        }

    cmd = [
        PYTHON_EXE, *PYTHON_ARGS,
        str(API_CALL_SCRIPT),
        "--agent", agent,
        "--prompt", prompt,
        "--max-tokens", str(max_tokens),
        "--temperature", str(temperature),
        "--json",
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(PROJECT_ROOT), timeout=360,
        )
        if result.returncode != 0:
            return {"success": False, "error": result.stderr[:500]}
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "API调用超时(180s)"}
    except json.JSONDecodeError:
        return {"success": True, "content": result.stdout.strip()}
    except Exception as e:
        return {"success": False, "error": str(e)[:500]}


# ---------------------------------------------------------------------------
# 命令行接口
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="追踪系统 — 管理小说写作过程中的动态追踪表",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python tracking_system.py init --book "九曲锈河"
  python tracking_system.py extract --chapter 1 --book "九曲锈河"
  python tracking_system.py list --book "九曲锈河" --type characters
  python tracking_system.py add --book "九曲锈河" --type character --data '{"name":"张三","role":"散修","first_appear":"第3章"}'
  python tracking_system.py link --book "九曲锈河" --from "林渊" --to "顾轻舟" --relation "观察者" --chapter 5
  python tracking_system.py foreshadow --id "F001" --status "mentioned" --chapter 10 --book "九曲锈河"
  python tracking_system.py report --book "九曲锈河"
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # ---- init ----
    p_init = subparsers.add_parser("init", help="初始化新书的追踪表")
    p_init.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")

    # ---- extract ----
    p_extract = subparsers.add_parser("extract", help="从章节中提取新增追踪信息")
    p_extract.add_argument("--chapter", "-c", type=int, required=True, help="章节号")
    p_extract.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")

    # ---- list ----
    p_list = subparsers.add_parser("list", help="查看追踪表")
    p_list.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")
    p_list.add_argument(
        "--type", "-t", default="characters",
        help="追踪表类型: characters, artifacts, relationships, foreshadows, locations (默认: characters)",
    )

    # ---- add ----
    p_add = subparsers.add_parser("add", help="手动添加追踪条目")
    p_add.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")
    p_add.add_argument(
        "--type", "-t", required=True,
        choices=["character", "artifact", "location", "foreshadow"],
        help="条目类型",
    )
    p_add.add_argument("--data", "-d", required=True, help="JSON格式的数据")

    # ---- link ----
    p_link = subparsers.add_parser("link", help="更新人物关系链")
    p_link.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")
    p_link.add_argument("--from", dest="from_name", required=True, help="人物A")
    p_link.add_argument("--to", dest="to_name", required=True, help="人物B")
    p_link.add_argument("--relation", "-r", required=True, help="关系类型")
    p_link.add_argument("--chapter", "-c", type=int, required=True, help="章节号")

    # ---- foreshadow ----
    p_foreshadow = subparsers.add_parser("foreshadow", help="更新伏笔状态")
    p_foreshadow.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")
    p_foreshadow.add_argument("--id", required=True, help="伏笔ID")
    p_foreshadow.add_argument(
        "--status", "-s", required=True,
        choices=["active", "mentioned", "resolved"],
        help="伏笔状态",
    )
    p_foreshadow.add_argument("--chapter", "-c", type=int, required=True, help="章节号")

    # ---- group ----
    p_group = subparsers.add_parser("group", help="群像追踪管理")
    p_group.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")
    p_group.add_argument("--action", "-a", required=True,
        choices=["add", "arc", "emotion", "line", "health"],
        help="操作类型")
    p_group.add_argument("--name", "-n", help="角色名")
    p_group.add_argument("--data", "-d", help="JSON数据")
    p_group.add_argument("--stage", help="弧线阶段")
    p_group.add_argument("--chapter", "-c", type=int, help="章节号")
    p_group.add_argument("--emotion", help="情绪状态")
    p_group.add_argument("--trend", help="情绪趋势")
    p_group.add_argument("--line", help="关键台词")

    # ---- report ----
    p_report = subparsers.add_parser("report", help="生成追踪报告")
    p_report.add_argument("--book", "-b", default=None, help="书名（缺省=活动书）")
    p_report.add_argument("--output", "-o", help="输出报告到文件")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    ts = TrackingSystem(args.book or bc.active_book())

    # ---- 执行命令 ----

    if args.command == "init":
        ts.init()

    elif args.command == "extract":
        logger.info(f"🔄 从第{args.chapter}章提取追踪信息...")
        result = ts.extract_from_chapter(args.chapter)
        if result.get("success"):
            stats = result.get("stats", {})
            logger.info("✅ 提取完成:")
            for k, v in stats.items():
                if v > 0:
                    logger.info(f"   {k}: {v}")
            if all(v == 0 for v in stats.values()):
                logger.info("   本章无新增追踪信息")
        else:
            logger.error(f"❌ 提取失败: {result.get('error')}")
            sys.exit(1)

    elif args.command == "list":
        output = ts.list_table(args.type)
        print(output)

    elif args.command == "add":
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError as e:
            logger.error(f"JSON解析失败: {e}")
            sys.exit(1)

        type_handlers = {
            "character": ts.add_character,
            "artifact": ts.add_artifact,
            "location": ts.add_location,
            "foreshadow": ts.add_foreshadow,
        }
        handler = type_handlers.get(args.type)
        if handler:
            handler(data)

    elif args.command == "link":
        ts.link_characters(args.from_name, args.to_name, args.relation, args.chapter)

    elif args.command == "foreshadow":
        ts.update_foreshadow_status(args.id, args.status, args.chapter)

    elif args.command == "group":
        if args.action == "add":
            if not args.name:
                logger.error("--name 参数不能为空")
                sys.exit(1)
            if args.data:
                try:
                    data = json.loads(args.data)
                except json.JSONDecodeError as e:
                    logger.error(f"JSON解析失败: {e}")
                    sys.exit(1)
            else:
                data = {}
            ts.add_group_image_character(args.name, data)
        elif args.action == "arc":
            if not args.name or not args.stage:
                logger.error("--name 和 --stage 参数不能为空")
                sys.exit(1)
            ts.update_arc_stage(args.name, args.stage, args.chapter or 0)
        elif args.action == "emotion":
            if not args.name or not args.emotion:
                logger.error("--name 和 --emotion 参数不能为空")
                sys.exit(1)
            ts.update_emotional_rhythm(args.name, args.emotion, args.trend or "稳定", args.chapter or 0)
        elif args.action == "line":
            if not args.name or not args.line:
                logger.error("--name 和 --line 参数不能为空")
                sys.exit(1)
            ts.add_key_line(args.name, args.line)
        elif args.action == "health":
            health = ts.get_ensemble_health()
            print(json.dumps(health, ensure_ascii=False, indent=2))

    elif args.command == "report":
        report = ts.generate_report()
        print(report)
        if args.output:
            output_path = Path(args.output)
            if not output_path.is_absolute():
                output_path = PROJECT_ROOT / args.output
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(report, encoding="utf-8")
            logger.info(f"📄 报告已保存: {output_path}")


if __name__ == "__main__":
    main()