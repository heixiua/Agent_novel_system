"""
小说结构化记忆系统 — SQLite + Chroma 向量存储

替代 Neo4j 图数据库，提供：
  - SQLite 事实表：存储结构化事实（角色、地点、物品、事件、对话、关系）
  - Chroma 向量存储：语义搜索，支持中文嵌入模型 BAAI/bge-base-zh-v1.5（本机 ONNX 量化版）
  - 查询 API：角色查询、修为查询、关系查询、知识边界、语义搜索
  - 写入 API：事实插入/更新、批量写入、从章节提取

用法:
    from memory_api import MemoryAPI

    memory = MemoryAPI()
    memory.init_from_settings()  # 首次初始化
    memory.upsert_fact("character", "林渊", "cultivation", "第一阶·失语", 1)
    result = memory.query_cultivation("林渊")
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# —— 项目路径 ——
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHARED_SETTINGS = PROJECT_ROOT.parent / "共享_核心设定" / "00_核心设定"
SHARED_OUTLINE = PROJECT_ROOT.parent / "共享_大纲与规划" / "01_大纲与规划"

# 默认数据库路径
DEFAULT_DB_PATH = PROJECT_ROOT / "memory_db" / "facts.db"
DEFAULT_CHROMA_PATH = PROJECT_ROOT / "memory_db" / "chroma_store"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("memory_api")


# ============================================================================
# SQLite 事实表
# ============================================================================

CREATE_FACTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    attribute TEXT NOT NULL,
    value TEXT NOT NULL,
    chapter INTEGER,
    is_current INTEGER DEFAULT 1,
    embedding_id TEXT,
    created_at TEXT DEFAULT (datetime('now'))
)
"""

CREATE_INDEXES_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_facts_entity ON facts(entity_type, entity_name)",
    "CREATE INDEX IF NOT EXISTS idx_facts_current ON facts(is_current)",
    "CREATE INDEX IF NOT EXISTS idx_facts_attribute ON facts(entity_name, attribute, is_current)",
    "CREATE INDEX IF NOT EXISTS idx_facts_chapter ON facts(chapter)",
]

# 从 v2.0 升级：新增访问计数、最后访问时间、重要性权重
MIGRATE_V2_SQL = [
    "ALTER TABLE facts ADD COLUMN access_count INTEGER DEFAULT 0",
    "ALTER TABLE facts ADD COLUMN last_accessed_at TEXT DEFAULT ''",
    "ALTER TABLE facts ADD COLUMN importance REAL DEFAULT 0.5",
]

# v3.0 迁移：新增 fact_category 字段（主线豁免衰减分类）
MIGRATE_V3_SQL = [
    "ALTER TABLE facts ADD COLUMN fact_category TEXT DEFAULT 'subplot'",
]

# 记忆衰减系数：每差1章衰减 5%，0.05 为温和衰减，0.1 为激进衰减
DECAY_RATE = 0.05
# 主线/支线/日常分类的衰减豁免倍率（豆包建议：主线永不遗忘）
IMPORTANCE_MULTIPLIER = {
    "mainline": 2.5,    # 主线事实：衰减大幅减缓，等效于衰减系数 0.02
    "subplot": 1.0,     # 支线事实：正常衰减
    "daily": 0.4,       # 日常事实：加速衰减，不重要信息快速淘汰
    "permanent": 999.0, # 永久事实：卷设定、人物基础性格、核心能力规则，永不衰减
}
# 记忆上限：超过此数量自动淘汰最旧非当前事实
MAX_FACTS = 5000
# 各分类在 get_world_context 中的最大返回条数
MAX_CONTEXT_PER_CATEGORY = {
    "cultivation": 30,    # 修为状态
    "relationship": 15,   # 核心关系
    "event": 10,          # 最近事件
    "item": 10,           # 关键物品
    "permanent": 50,      # 永久事实（不衰减，强制置顶）
}


def _get_chroma_embedding_function():
    """获取 Chroma 使用的嵌入函数（BAAI/bge-base-zh-v1.5，本机 ONNX 量化版）。

    注意：base 版是 768 维，与旧 small 版（512 维）不兼容，
    chroma_store 必须删除重建，不能沿用旧库。

    2026-11-07 重写：chromadb 1.5.x 移除了 ONNXEmbeddingFunction，
    改为自带的 LocalBGEOnnxEf（onnxruntime + tokenizers 直接推理，
    mean-pooling + L2 归一化，与 bge 语义检索惯例一致）。
    """
    import numpy as np
    import onnxruntime as ort
    import tokenizers

    class LocalBGEOnnxEf:
        """本地 ONNX BGE 嵌入（Chroma EmbeddingFunction 协议：__call__(input)）。"""

        def __init__(self, model_path: str, tokenizer_dir: str, max_len: int = 64):
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            self.sess = ort.InferenceSession(
                model_path, sess_options=opts,
                providers=["CPUExecutionProvider"])
            self.tok = tokenizers.Tokenizer.from_file(
                os.path.join(tokenizer_dir, "tokenizer.json"))
            self.tok.enable_truncation(max_length=max_len)
            self.input_name = self.sess.get_inputs()[0].name

        def __call__(self, input):
            texts = list(input)
            enc = self.tok.encode_batch(texts)
            maxlen = max(len(e.ids) for e in enc)
            pad_id = self.tok.token_to_id("[PAD]")
            pad_id = 0 if pad_id is None else pad_id
            ids = np.full((len(enc), maxlen), pad_id, dtype=np.int64)
            mask = np.zeros((len(enc), maxlen), dtype=np.int64)
            ttype = np.zeros((len(enc), maxlen), dtype=np.int64)
            for i, e in enumerate(enc):
                ids[i, :len(e.ids)] = e.ids
                mask[i, :len(e.attention_mask)] = e.attention_mask
                ttype[i, :len(e.type_ids)] = e.type_ids
            feeds = {self.input_name: ids, "attention_mask": mask,
                     "token_type_ids": ttype}
            declared = {i.name for i in self.sess.get_inputs()}
            feeds = {k: v for k, v in feeds.items() if k in declared}
            hs = self.sess.run(None, feeds)[0]  # (B, T, H)
            m = mask[:, :, None].astype(np.float32)
            vecs = (hs * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
            vecs = vecs / np.clip(
                np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9, None)
            return vecs.tolist()

        def embed_query(self, input):
            # BGE 中文检索惯例：查询侧加指令前缀，文档侧不加
            return self.__call__([f"为这个句子生成表示以用于检索相关文章：{t}"
                                  for t in input])

        def name(self) -> str:
            return "local-bge-base-zh-v1.5-onnx"

    model_dir = r"D:/AI agent cache/dsh/models/bge-base-zh-v1.5"
    return LocalBGEOnnxEf(
        model_path=os.path.join(model_dir, "onnx/model_quantized.onnx"),
        tokenizer_dir=model_dir,
    )


# ============================================================================
# MemoryAPI 类
# ============================================================================

class MemoryAPI:
    """小说结构化记忆系统，提供事实查询、语义搜索和写入能力。"""

    def __init__(
        self,
        db_path: Optional[str] = None,
        chroma_path: Optional[str] = None,
    ):
        """
        初始化 SQLite 和 Chroma 连接。

        Args:
            db_path: SQLite 数据库路径，默认 memory_db/facts.db
            chroma_path: Chroma 持久化路径，默认 memory_db/chroma_store
        """
        # 数据库路径
        if db_path is None:
            db_path = str(DEFAULT_DB_PATH)
        if chroma_path is None:
            chroma_path = str(DEFAULT_CHROMA_PATH)

        self.db_path = Path(db_path)
        self.chroma_path = Path(chroma_path)

        # 确保目录存在
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.chroma_path.mkdir(parents=True, exist_ok=True)

        # 初始化 SQLite
        self._conn: Optional[sqlite3.Connection] = None
        try:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_sqlite_schema()
            logger.info("SQLite 数据库已连接: %s", self.db_path)
        except Exception as e:
            logger.error("SQLite 初始化失败: %s", e)
            raise

        # 初始化 Chroma
        self._chroma_client = None
        self._collection = None
        self._embedding_fn = None
        try:
            import chromadb
            self._chroma_client = chromadb.PersistentClient(path=str(self.chroma_path))
            self._embedding_fn = _get_chroma_embedding_function()
            self._collection = self._chroma_client.get_or_create_collection(
                name="novel_facts",
                embedding_function=self._embedding_fn,
                metadata={"hnsw:space": "cosine"},
            )
            logger.info("Chroma 向量存储已连接: %s", self.chroma_path)
        except ImportError:
            logger.warning("chromadb 未安装，向量搜索功能不可用。请运行: pip install chromadb")
        except Exception as e:
            logger.warning("Chroma 初始化失败，向量搜索功能不可用: %s", e)

    def _init_sqlite_schema(self) -> None:
        """创建事实表和索引，并执行版本迁移。"""
        if self._conn is None:
            return
        try:
            self._conn.execute(CREATE_FACTS_TABLE_SQL)
            for sql in CREATE_INDEXES_SQL:
                self._conn.execute(sql)
            self._conn.commit()
            # 执行版本迁移
            self._migrate_v2()
            self._migrate_v3()
            logger.debug("SQLite 表结构已就绪")
        except Exception as e:
            logger.error("创建 SQLite 表结构失败: %s", e)
            raise

    def _migrate_v2(self) -> None:
        """执行 v2.0 迁移：新增记忆衰减相关字段。"""
        if self._conn is None:
            return
        existing_cols = {row[1] for row in self._conn.execute("PRAGMA table_info(facts)").fetchall()}
        for sql in MIGRATE_V2_SQL:
            try:
                self._conn.execute(sql)
            except sqlite3.OperationalError:
                pass  # 列已存在，跳过
        self._conn.commit()
        if "access_count" not in existing_cols:
            logger.info("SQLite 表已升级到 v2.0（记忆衰减字段）")

    def _migrate_v3(self) -> None:
        """执行 v3.0 迁移：新增 fact_category 字段（主线豁免衰减分类）。"""
        if self._conn is None:
            return
        existing_cols = {row[1] for row in self._conn.execute("PRAGMA table_info(facts)").fetchall()}
        for sql in MIGRATE_V3_SQL:
            try:
                self._conn.execute(sql)
            except sqlite3.OperationalError:
                pass
        self._conn.commit()
        if "fact_category" not in existing_cols:
            logger.info("SQLite 表已升级到 v3.0（主线豁免衰减分类）")

    # ========================================================================
    # 辅助方法
    # ========================================================================

    def count_facts(self, current_only: bool = True) -> int:
        """返回事实总数。"""
        if self._conn is None:
            return 0
        try:
            if current_only:
                cursor = self._conn.execute("SELECT COUNT(*) FROM facts WHERE is_current = 1")
            else:
                cursor = self._conn.execute("SELECT COUNT(*) FROM facts")
            return cursor.fetchone()[0]
        except Exception as e:
            logger.error("统计事实数失败: %s", e)
            return 0

    def _chapter_decay(self, fact_chapter: Optional[int], current_chapter: int, fact_category: str = "subplot") -> float:
        """
        计算章节衰减权重，引入主线豁免倍率。

        衰减公式：weight = 1.0 / (1.0 + DECAY_RATE * |current - fact_chapter| / importance_multiplier)

        importance_multiplier 取值：
        - mainline: 2.5（主线事实，衰减减缓 2.5 倍）
        - subplot: 1.0（支线事实，正常衰减）
        - daily: 0.4（日常事实，加速衰减 2.5 倍）
        - permanent: 999.0（永久事实，几乎不衰减）
        """
        if fact_chapter is None or fact_chapter <= 0 or current_chapter <= 0:
            return 1.0
        gap = abs(current_chapter - fact_chapter)
        multiplier = IMPORTANCE_MULTIPLIER.get(fact_category, 1.0)
        effective_decay = DECAY_RATE / max(multiplier, 0.01)
        return 1.0 / (1.0 + effective_decay * gap)

    def _record_access(self, entity_name: str, attribute: str) -> None:
        """记录事实被访问，递增 access_count 并更新 last_accessed_at。"""
        if self._conn is None:
            return
        try:
            self._conn.execute(
                "UPDATE facts SET access_count = access_count + 1, "
                "last_accessed_at = ? "
                "WHERE entity_name = ? AND attribute = ? AND is_current = 1",
                (datetime.now().isoformat(), entity_name, attribute),
            )
            self._conn.commit()
        except Exception:
            pass  # 访问记录失败不影响主流程

    # ========================================================================
    # 查询 API
    # ========================================================================

    def query_characters(self, names: List[str]) -> List[Dict[str, Any]]:
        """
        查询指定角色的当前状态：修为、身份、位置、关系等。

        Args:
            names: 角色名称列表，如 ["沈清辞", "柳疏影"]

        Returns:
            [{"entity_name": "林渊", "attribute": "cultivation", "value": "第一阶·失语", "chapter": 1}, ...]
        """
        if not names or self._conn is None:
            return []
        try:
            placeholders = ",".join("?" for _ in names)
            cursor = self._conn.execute(
                f"SELECT entity_name, attribute, value, chapter, entity_type "
                f"FROM facts WHERE entity_name IN ({placeholders}) AND is_current = 1 "
                f"ORDER BY entity_name, attribute",
                names,
            )
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error("查询角色失败 (names=%s): %s", names, e)
            return []

    def query_cultivation(self, name: str) -> Optional[str]:
        """
        查询角色当前修为（单值查询，最常用）。

        Args:
            name: 角色名称

        Returns:
            "第一阶·失语" 或 None
        """
        if self._conn is None:
            return None
        try:
            cursor = self._conn.execute(
                "SELECT value FROM facts "
                "WHERE entity_name = ? AND attribute = 'cultivation' AND is_current = 1 "
                "LIMIT 1",
                (name,),
            )
            row = cursor.fetchone()
            return row["value"] if row else None
        except Exception as e:
            logger.error("查询修为失败 (name=%s): %s", name, e)
            return None

    def query_relationships(self, name: str) -> List[Dict[str, Any]]:
        """
        查询角色的所有关系。

        Args:
            name: 角色名称

        Returns:
            [{"entity_name": "沈清辞", "attribute": "friend", "value": "王胖子", "chapter": 1}, ...]
        """
        if self._conn is None:
            return []
        try:
            cursor = self._conn.execute(
                "SELECT entity_name, attribute, value, chapter "
                "FROM facts WHERE entity_name = ? AND entity_type = 'relationship' AND is_current = 1 "
                "ORDER BY attribute",
                (name,),
            )
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error("查询关系失败 (name=%s): %s", name, e)
            return []

    def query_dialogue_boundary(self, scene_characters: List[str]) -> Dict[str, Any]:
        """
        查询对话知识边界：给定场景角色，返回谁在场/谁不在场。

        从 dialogue 类型的事实中找出相关信息，返回角色在场/不在场的约束。

        Args:
            scene_characters: 场景中出现的角色名称列表

        Returns:
            {"present": [...], "absent": [...], "constraints": "..."}
        """
        result: Dict[str, Any] = {"present": [], "absent": [], "constraints": ""}
        if self._conn is None:
            return result

        try:
            # 查询所有 dialogue 类型的事实
            cursor = self._conn.execute(
                "SELECT entity_name, attribute, value, chapter "
                "FROM facts WHERE entity_type = 'dialogue' AND is_current = 1"
            )
            dialogue_facts = [dict(row) for row in cursor.fetchall()]

            if not dialogue_facts:
                return result

            scene_set = set(scene_characters)
            known_characters: Dict[str, List[str]] = {}

            for fact in dialogue_facts:
                name = fact["entity_name"]
                if name not in known_characters:
                    known_characters[name] = []
                known_characters[name].append(fact["value"])

            # 判断在场/不在场
            for name, knowledges in known_characters.items():
                if name in scene_set:
                    result["present"].append({"name": name, "knows": knowledges})
                else:
                    result["absent"].append({"name": name, "knows": knowledges})

            # 生成约束文本
            if result["absent"]:
                absent_names = [a["name"] for a in result["absent"]]
                result["constraints"] = (
                    f"以下角色不在当前场景中，不可让他们知晓场景内对话：{', '.join(absent_names)}"
                )
            elif result["present"]:
                present_names = [p["name"] for p in result["present"]]
                result["constraints"] = (
                    f"当前场景在场角色：{', '.join(present_names)}"
                )

            return result
        except Exception as e:
            logger.error("查询对话知识边界失败: %s", e)
            return result

    def search(self, query: str, top_k: int = 10, current_chapter: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        语义搜索：用自然语言查询相关事实，自动应用章节衰减。

        衰减公式：weight = 1.0 / (1.0 + DECAY_RATE * |current_chapter - fact_chapter|)
        同章事实权重为 1.0，差 10 章权重约 0.67，差 20 章约 0.5。

        Args:
            query: 自然语言查询，如 "沈清辞的修为是什么"
            top_k: 返回结果数量
            current_chapter: 当前章节号，用于衰减计算

        Returns:
            [{"entity_name": "林渊", "attribute": "cultivation", "value": "第一阶·失语", "score": 0.95}, ...]
        """
        if self._collection is None or self._conn is None:
            logger.warning("Chroma 不可用，降级为 SQLite 关键词搜索")
            return self._fallback_keyword_search(query, top_k)

        try:
            results = self._collection.query(
                query_texts=[query],
                n_results=top_k,
                include=["documents", "metadatas", "distances"],
            )

            if not results or not results.get("ids") or not results["ids"][0]:
                return []

            # 从 Chroma 结果中提取信息，并应用章节衰减（含主线豁免）
            facts = []
            for i, doc_id in enumerate(results["ids"][0]):
                metadata = results["metadatas"][0][i] if results.get("metadatas") else {}
                document = results["documents"][0][i] if results.get("documents") else ""
                distance = results["distances"][0][i] if results.get("distances") else 1.0

                raw_score = 1.0 - min(distance, 1.0)
                fact_chapter = metadata.get("chapter", 0) or 0
                fact_category = metadata.get("fact_category", "subplot")

                # 章节衰减（含主线豁免倍率）
                if current_chapter is not None and fact_chapter > 0:
                    decay = self._chapter_decay(fact_chapter, current_chapter, fact_category)
                    adjusted_score = raw_score * decay
                else:
                    adjusted_score = raw_score
                    decay = 1.0

                facts.append({
                    "entity_name": metadata.get("entity_name", ""),
                    "entity_type": metadata.get("entity_type", ""),
                    "attribute": metadata.get("attribute", ""),
                    "value": document,
                    "chapter": fact_chapter,
                    "score": round(adjusted_score, 4),
                    "raw_score": round(raw_score, 4),
                    "decay": round(decay if current_chapter else 1.0, 4),
                })

            # 按调整后分数重排
            facts.sort(key=lambda f: f["score"], reverse=True)
            facts = facts[:top_k]

            # 记录访问
            for f in facts:
                self._record_access(f["entity_name"], f["attribute"])

            return facts
        except Exception as e:
            logger.error("语义搜索失败: %s", e)
            return self._fallback_keyword_search(query, top_k)

    def _fallback_keyword_search(self, query: str, top_k: int) -> List[Dict[str, Any]]:
        """降级方案：SQLite LIKE 关键词搜索。"""
        if self._conn is None:
            return []
        try:
            keywords = [kw for kw in re.split(r'[\s，。！？、]+', query) if len(kw) >= 1]
            if not keywords:
                return []

            conditions = " OR ".join("value LIKE ?" for _ in keywords)
            params = [f"%{kw}%" for kw in keywords]

            cursor = self._conn.execute(
                f"SELECT entity_name, entity_type, attribute, value, chapter "
                f"FROM facts WHERE is_current = 1 AND ({conditions}) "
                f"ORDER BY chapter DESC LIMIT ?",
                params + [top_k],
            )
            results = [dict(row) for row in cursor.fetchall()]
            for r in results:
                r["score"] = 0.0
            return results
        except Exception as e:
            logger.error("关键词降级搜索失败: %s", e)
            return []

    def get_world_context(self, chapter_num: int) -> str:
        """
        获取当前章节的世界状态上下文，自动应用衰减和上限控制。

        类比豆包全局记忆：按章节距离衰减，近期事实优先，各分类有上限防止 token 膨胀。

        Args:
            chapter_num: 目标章节号

        Returns:
            紧凑的文本上下文，可注入 prompt
        """
        lines = []
        lines.append(f"【世界状态记忆 — 写第{chapter_num}章前必读】\n")

        try:
            # 0. 永久事实池（卷设定、人物基础性格、核心能力规则，不衰减，强制置顶）
            if self._conn:
                cursor = self._conn.execute(
                    "SELECT entity_name, attribute, value, chapter FROM facts "
                    "WHERE fact_category = 'permanent' AND is_current = 1 "
                    "ORDER BY entity_name, attribute"
                )
                perm_rows = cursor.fetchall()
                if perm_rows:
                    limit = MAX_CONTEXT_PER_CATEGORY["permanent"]
                    lines.append("## 【最高权重·永久设定（永不衰减，强制遵守）】")
                    for row in perm_rows[:limit]:
                        lines.append(f"- {row['entity_name']}：{row['attribute']} → {row['value']}")
                    lines.append("")

            # 1. 人物修为状态（按章节衰减排序，主线事实衰减更慢）
            if self._conn:
                cursor = self._conn.execute(
                    "SELECT entity_name, value, chapter, fact_category FROM facts "
                    "WHERE entity_type = 'character' AND attribute = 'cultivation' AND is_current = 1 "
                    "ORDER BY entity_name"
                )
                rows = cursor.fetchall()
                if rows:
                    # 按章节衰减排序（含主线豁免倍率）
                    scored_rows = []
                    for row in rows:
                        ch = row["chapter"] or 1
                        cat = row["fact_category"] or "subplot"
                        decay = self._chapter_decay(ch, chapter_num, cat)
                        scored_rows.append((decay, row))
                    scored_rows.sort(key=lambda x: x[0], reverse=True)
                    # 取上限
                    limit = MAX_CONTEXT_PER_CATEGORY["cultivation"]
                    lines.append(f"## 当前人物境界（必须严格遵守，最多显示{limit}人）")
                    for decay, row in scored_rows[:limit]:
                        lines.append(f"- {row['entity_name']}：{row['value']}（第{row['chapter']}章确认）")
                        self._record_access(row["entity_name"], "cultivation")
                    lines.append("")

            # 2. 核心关系（按章节衰减排序，取 top N）
            if self._conn:
                cursor = self._conn.execute(
                    "SELECT entity_name, attribute, value, chapter, fact_category FROM facts "
                    "WHERE entity_type = 'relationship' AND is_current = 1 "
                    "ORDER BY chapter DESC"
                )
                rel_rows = cursor.fetchall()
                if rel_rows:
                    scored_rows = []
                    for row in rel_rows:
                        ch = row["chapter"] or 1
                        cat = row["fact_category"] or "subplot"
                        decay = self._chapter_decay(ch, chapter_num, cat)
                        scored_rows.append((decay, row))
                    scored_rows.sort(key=lambda x: x[0], reverse=True)
                    limit = MAX_CONTEXT_PER_CATEGORY["relationship"]
                    lines.append(f"## 核心关系（最多显示{limit}条）")
                    for decay, row in scored_rows[:limit]:
                        lines.append(f"- {row['entity_name']} —[{row['attribute']}]→ {row['value']}")
                    lines.append("")

            # 3. 最近事件（优先近期章节，取 top N）
            if self._conn:
                cursor = self._conn.execute(
                    "SELECT entity_name, attribute, value, chapter, fact_category FROM facts "
                    "WHERE entity_type = 'event' AND is_current = 1 "
                    "ORDER BY chapter DESC"
                )
                evt_rows = cursor.fetchall()
                if evt_rows:
                    scored_rows = []
                    for row in evt_rows:
                        ch = row["chapter"] or chapter_num
                        cat = row["fact_category"] or "subplot"
                        decay = self._chapter_decay(ch, chapter_num, cat)
                        scored_rows.append((decay, row))
                    scored_rows.sort(key=lambda x: x[0], reverse=True)
                    limit = MAX_CONTEXT_PER_CATEGORY["event"]
                    lines.append(f"## 最近事件（最多显示{limit}条）")
                    for decay, row in scored_rows[:limit]:
                        lines.append(f"- 第{row['chapter']}章：{row['entity_name']} — {row['attribute']}：{row['value']}")
                    lines.append("")

            # 4. 关键物品（按章节衰减排序，取 top N）
            if self._conn:
                cursor = self._conn.execute(
                    "SELECT entity_name, attribute, value, chapter, fact_category FROM facts "
                    "WHERE entity_type = 'item' AND is_current = 1 "
                    "ORDER BY chapter DESC"
                )
                item_rows = cursor.fetchall()
                if item_rows:
                    scored_rows = []
                    for row in item_rows:
                        ch = row["chapter"] or 1
                        cat = row["fact_category"] or "subplot"
                        decay = self._chapter_decay(ch, chapter_num, cat)
                        scored_rows.append((decay, row))
                    scored_rows.sort(key=lambda x: x[0], reverse=True)
                    limit = MAX_CONTEXT_PER_CATEGORY["item"]
                    lines.append(f"## 关键物品（最多显示{limit}件）")
                    for decay, row in scored_rows[:limit]:
                        lines.append(f"- {row['entity_name']}：{row['attribute']} → {row['value']}")
                    lines.append("")

            # 5. 研究所职位→七阶对应规律（P0铁律，不受衰减影响）
            lines.append("## 研究所职位→七阶对应规律（P0铁律，严禁违反）")
            lines.append("青冢研究所为九曲锈河核心势力，阶位必须符合以下规律：")
            lines.append("| 职位 | 合理阶位 |")
            lines.append("|------|----------|")
            lines.append("| 实习学员 | 第一阶·失语 |")
            lines.append("| 正式成员 | 第一阶·失语→第二阶·模仿 |")
            lines.append("| 首席 | 第二阶·模仿 |")
            lines.append("| 研究员 | 第二阶·模仿→第三阶·遗忘 |")
            lines.append("| 部门主管 | 第三阶·遗忘→第四阶·锈化 |")
            lines.append("| 副所长 | 第四阶·锈化→第五阶·归零 |")
            lines.append("| 所长 | 第六阶·归墟及以上 |")
            lines.append("**严禁出现**：第二阶当主管、第三阶研究员压着第四阶副所长打、实习学员比正式成员阶位高。")
            lines.append("")

        except Exception as e:
            logger.error("构建世界上下文失败: %s", e)
            lines.append(f"（世界状态查询异常: {e}）")
            lines.append("")

        lines.append("---")
        lines.append(f"以上为记忆系统注入的上下文。请在写第{chapter_num}章时严格遵守上述设定。")

        return "\n".join(lines)

    # ========================================================================
    # 写入 API
    # ========================================================================

    def upsert_fact(
        self,
        entity_type: str,
        entity_name: str,
        attribute: str,
        value: str,
        chapter: Optional[int] = None,
        fact_category: str = "subplot",
    ) -> Optional[int]:
        """
        插入或更新事实。如果 attribute 相同的旧事实存在，标记 is_current=0，插入新事实。

        Args:
            entity_type: 实体类型（character/location/item/event/dialogue/relationship）
            entity_name: 实体名称
            attribute: 属性名
            value: 属性值
            chapter: 最后确认的章节
            fact_category: 事实分类（mainline/subplot/daily/permanent），影响衰减速度

        Returns:
            新插入事实的 id，失败返回 None
        """
        if self._conn is None:
            return None

        try:
            # 1. 将旧事实标记为非当前
            self._conn.execute(
                "UPDATE facts SET is_current = 0 "
                "WHERE entity_type = ? AND entity_name = ? AND attribute = ? AND is_current = 1",
                (entity_type, entity_name, attribute),
            )

            # 2. 生成 Chroma 嵌入 ID
            embedding_id = f"fact_{uuid.uuid4().hex[:16]}"

            # 3. 插入新事实（含 fact_category）
            cursor = self._conn.execute(
                "INSERT INTO facts (entity_type, entity_name, attribute, value, chapter, embedding_id, fact_category) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (entity_type, entity_name, attribute, value, chapter, embedding_id, fact_category),
            )
            self._conn.commit()
            fact_id = cursor.lastrowid

            # 4. 同步写入 Chroma
            if self._collection is not None:
                try:
                    self._collection.add(
                        ids=[embedding_id],
                        documents=[value],
                        metadatas=[{
                            "entity_type": entity_type,
                            "entity_name": entity_name,
                            "attribute": attribute,
                            "chapter": chapter or 0,
                            "fact_id": fact_id,
                            "fact_category": fact_category,
                        }],
                    )
                except Exception as e:
                    logger.warning("Chroma 写入失败（事实 %s 已写入 SQLite）: %s", embedding_id, e)

            # 5. 记忆上限淘汰：总数超过 MAX_FACTS 时，删除最旧的非当前事实
            self._evict_if_needed()

            logger.debug("事实已写入: %s/%s/%s = %s", entity_type, entity_name, attribute, value)
            return fact_id
        except Exception as e:
            logger.error("写入事实失败: %s", e)
            return None

    def upsert_facts_batch(self, facts: List[Dict[str, Any]]) -> int:
        """
        批量写入事实。

        Args:
            facts: 事实列表，每个元素为 dict:
                   {"entity_type": ..., "entity_name": ..., "attribute": ..., "value": ..., "chapter": ...}

        Returns:
            成功写入的数量
        """
        count = 0
        for fact in facts:
            fid = self.upsert_fact(
                entity_type=fact.get("entity_type", ""),
                entity_name=fact.get("entity_name", ""),
                attribute=fact.get("attribute", ""),
                value=fact.get("value", ""),
                chapter=fact.get("chapter"),
                fact_category=fact.get("fact_category", "subplot"),
            )
            if fid is not None:
                count += 1
        logger.info("批量写入完成: %d/%d 条成功", count, len(facts))
        return count

    def _evict_if_needed(self) -> int:
        """
        记忆上限淘汰：当总事实数超过 MAX_FACTS 时，删除最旧的非当前事实。

        淘汰策略：
        1. 优先删除 is_current=0 的历史版本
        2. 按 created_at 升序（最旧的先删）
        3. 每次淘汰 10% 的超出部分，避免频繁操作

        Returns:
            删除的事实数量
        """
        if self._conn is None:
            return 0
        try:
            total = self.count_facts(current_only=False)
            if total <= MAX_FACTS:
                return 0

            # 计算需要删除的数量（超出部分的 1.5 倍，一次性多清理一些）
            excess = total - MAX_FACTS
            delete_count = min(excess * 2, total // 10)  # 最多删 10%
            delete_count = max(delete_count, excess)

            # 优先删除非当前事实，按创建时间升序
            cursor = self._conn.execute(
                "DELETE FROM facts WHERE id IN ("
                "  SELECT id FROM facts WHERE is_current = 0 "
                "  ORDER BY created_at ASC LIMIT ?"
                ")",
                (delete_count,),
            )
            deleted = cursor.rowcount
            self._conn.commit()

            if deleted > 0:
                logger.info("记忆淘汰: 删除 %d 条旧事实（总数 %d → %d）",
                           deleted, total, total - deleted)
            return deleted
        except Exception as e:
            logger.error("记忆淘汰失败: %s", e)
            return 0

    def update_from_chapter(self, chapter_num: int, chapter_text: str) -> int:
        """
        从章节文本中提取并更新事实。

        使用规则提取（正则匹配）从章节中提取：
        - 修为变化（炼气X层/筑基X期等）
        - 地点变化
        - 关系变化
        - 物品出现

        Args:
            chapter_num: 章节号
            chapter_text: 章节正文文本

        Returns:
            提取并写入的事实数量
        """
        extracted_facts: List[Dict[str, Any]] = []

        try:
            # 提取修为（七阶体系：第一阶·失语 → 第七阶·重启）
            # 使用硬编码角色名列表，避免从文本中误抓
            KNOWN_CHARACTERS = ["林渊", "秦烈", "顾轻舟", "沈孤鸿", "小桃", "江寒衣", "宋知意", "周明瑞", "陈默", "赵铁", "镜中人"]
            cultivation_patterns = [
                # 完整匹配 "第一阶·失语" 这类完整阶位
                r'(第一阶|第二阶|第三阶|第四阶|第五阶|第六阶|第七阶)[·\u30fb]\s*(失语|模仿|遗忘|锈化|归零|归墟|重启)',
            ]
            for pattern in cultivation_patterns:
                for match in re.finditer(pattern, chapter_text):
                    full_realm = match.group(0)  # 完整匹配，如 "第一阶·失语"
                    # 查找就近的已知角色名（前后各取20字范围）
                    start = max(0, match.start() - 20)
                    end = min(len(chapter_text), match.end() + 20)
                    context = chapter_text[start:end]
                    # 从硬编码角色列表中匹配
                    for char_name in KNOWN_CHARACTERS:
                        if char_name in context:
                            extracted_facts.append({
                                "entity_type": "character",
                                "entity_name": char_name,
                                "attribute": "cultivation",
                                "value": full_realm,
                                "chapter": chapter_num,
                                "fact_category": "mainline",
                            })
                            break

            # 提取地点（固定地标白名单：青冢研究所、锈河市、宿舍、训练场、豆浆摊等）
            location_patterns = [
                r'(青冢研究所|锈河市|白雾区|九曲区|旧神遗址|地下实验室|训练场|档案室|食堂|宿舍|宿舍区|豆浆摊|医疗部|实战训练部|研究部|行政部|走廊|死巷|浴室|镜子前|铁门|隔离区|观察室|禁闭室|实验室|仓库|配电室|通风口|哨站|关卡)',
                r'(?:来到|前往|到达|进入|回到|抵达)\s*([\u4e00-\u9fff]{2,8}(?:区|楼|室|部|厅|堂|馆|街|路|巷|桥|站|场|园|院|处|所|摊))',
            ]
            seen_locations = set()
            for pattern in location_patterns:
                for match in re.finditer(pattern, chapter_text):
                    loc = match.group(1)
                    if loc not in seen_locations and len(loc) >= 2:
                        seen_locations.add(loc)
                        extracted_facts.append({
                            "entity_type": "location",
                            "entity_name": loc,
                            "attribute": "appears_in",
                            "value": f"第{chapter_num}章",
                            "chapter": chapter_num,
                        })

            # 提取关系（都市超能力世界）
            relationship_patterns = [
                r'(林渊|秦烈|顾轻舟|沈孤鸿|小桃|江寒衣|宋知意|周明瑞|陈默|赵铁|镜中人)\s*(?:与|和|跟)\s*(林渊|秦烈|顾轻舟|沈孤鸿|小桃|江寒衣|宋知意|周明瑞|陈默|赵铁|镜中人)',
                r'(林渊|秦烈|顾轻舟|沈孤鸿|小桃|江寒衣|宋知意|周明瑞|陈默|赵铁|镜中人)\s*(?:是|为|乃)\s*(林渊|秦烈|顾轻舟|沈孤鸿|小桃|江寒衣|宋知意|周明瑞|陈默|赵铁|镜中人)\s*(?:的|之)\s*(兄弟|朋友|搭档|上司|下属|敌人|对手|同事|同学|室友|兄弟|朋友|搭档|上司|下属|敌人|对手|同事|同学|室友)',
            ]
            known_names = self._get_known_names()
            for pattern in relationship_patterns:
                for match in re.finditer(pattern, chapter_text):
                    groups = match.groups()
                    name1 = groups[0]
                    name2 = groups[1]
                    rel = groups[2] if len(groups) > 2 else "关联"
                    if name1 != name2:
                        extracted_facts.append({
                            "entity_type": "relationship",
                            "entity_name": name1,
                            "attribute": rel,
                            "value": name2,
                            "chapter": chapter_num,
                            "fact_category": "mainline",
                        })

            # 提取物品（本书专属道具：大白兔糖纸、稳定剂、母亲字条、神骨碎片等）
            item_patterns = [
                r'(大白兔糖纸|糖纸|稳定剂|归字玉佩|神骨碎片|神骨|神骨辐射|锈块|白雾|母亲字条|纸条|通行证|档案袋|注射器|收音机|日记本|旧照片|怀表|打火机|护身符|手链|戒指|钥匙|地图|徽章|证件|药剂|试管|培养皿|扫描仪|探测器|豆浆|虎口伤疤|伤疤)',
            ]
            seen_items = set()
            for pattern in item_patterns:
                for match in re.finditer(pattern, chapter_text):
                    item = match.group(1)
                    if item not in seen_items:
                        seen_items.add(item)
                        extracted_facts.append({
                            "entity_type": "item",
                            "entity_name": item,
                            "attribute": "appears_in",
                            "value": f"第{chapter_num}章",
                            "chapter": chapter_num,
                        })

            # 提取事件（七阶体系：突破/钝化/觉醒）
            event_patterns = [
                r'(林渊|秦烈|顾轻舟|沈孤鸿|小桃|江寒衣|宋知意|周明瑞|陈默|赵铁)\s*(?:觉醒|突破|钝化|触发|失控|发现|察觉|意识到|听见|看见|感知)[^。，]{0,20}',
                r'(镜中人|锈)\s*(?:出现|显现|开口|交易|吞噬|抹除|消失)',
            ]
            for pattern in event_patterns:
                for match in re.finditer(pattern, chapter_text):
                    detail = match.group(0).strip()
                    if len(detail) > 5 and len(detail) < 50:
                        extracted_facts.append({
                            "entity_type": "event",
                            "entity_name": match.group(1) if match.lastindex and match.lastindex >= 1 else "未知",
                            "attribute": "event",
                            "value": detail,
                            "chapter": chapter_num,
                            "fact_category": "mainline",
                        })

        except Exception as e:
            logger.error("从章节提取事实失败 (第%d章): %s", chapter_num, e)

        # 入库前置过滤：实体名/值不足2字符直接丢弃，截断脏数据
        valid_facts = []
        for fact in extracted_facts:
            entity_name = fact.get("entity_name", "")
            value = fact.get("value", "")
            # 过滤规则：实体名必须≥2字符，值必须≥2字符，不能是纯标点
            if len(entity_name) < 2 or len(value) < 2:
                logger.debug(f"  丢弃脏数据: entity={entity_name}, value={value}")
                continue
            if re.match(r'^[\s\W_]+$', entity_name) or re.match(r'^[\s\W_]+$', value):
                continue
            valid_facts.append(fact)

        # 批量写入（仅写入有效事实）
        count = self.upsert_facts_batch(valid_facts)
        logger.info("第%d章提取事实: %d 条（过滤丢弃 %d 条）", chapter_num, count, len(extracted_facts) - len(valid_facts))
        return count

    def _get_known_names(self) -> set:
        """获取所有已知实体名称。"""
        if self._conn is None:
            return set()
        try:
            cursor = self._conn.execute("SELECT DISTINCT entity_name FROM facts")
            return {row["entity_name"] for row in cursor.fetchall()}
        except Exception:
            return set()

    # ========================================================================
    # 初始化
    # ========================================================================

    def init_from_settings(self) -> int:
        """
        从人物档案和设定文件初始化记忆库。

        读取：
        - 共享_核心设定/00_核心设定/01_人物档案.md
        - 共享_核心设定/00_核心设定/97_修为状态表.md
        - 共享_核心设定/00_核心设定/03_伏笔清单.md
        - 共享_核心设定/00_核心设定/95_临时角色登记.md

        Returns:
            写入的事实数量
        """
        facts: List[Dict[str, Any]] = []

        try:
            # 1. 从人物档案提取
            char_bible_path = SHARED_SETTINGS / "01_人物档案.md"
            if char_bible_path.exists():
                facts.extend(self._parse_character_bible(char_bible_path))
                logger.info("已解析人物档案: %d 条事实", len(facts))

            # 2. 从修为状态表提取（跳过初始写入，避免覆盖第1章凡人状态）
            cult_state_path = SHARED_SETTINGS / "97_修为状态表.md"
            if cult_state_path.exists():
                # 只提取"当前章节"的修为，避免覆盖早期章节的凡人状态
                current_facts = self._parse_cultivation_state(cult_state_path)
                # 过滤掉"当前章节"之前已发生的修为变化
                facts.extend([f for f in current_facts if f.get("chapter") == self.current_chapter])
                logger.info("已解析修为状态表（仅当前章节）")

            # 3. 从伏笔清单提取
            hook_path = SHARED_SETTINGS / "03_伏笔清单.md"
            if hook_path.exists():
                facts.extend(self._parse_hook_ledger(hook_path))
                logger.info("已解析伏笔清单")

            # 4. 从临时角色登记提取
            temp_char_path = SHARED_SETTINGS / "95_临时角色登记.md"
            if temp_char_path.exists():
                facts.extend(self._parse_temp_characters(temp_char_path))
                logger.info("已解析临时角色登记")

            # 5. 从世界构建文档提取
            world_path = SHARED_SETTINGS / "10_世界构建待解决.md"
            if world_path.exists():
                facts.extend(self._parse_world_building(world_path))
                logger.info("已解析世界构建文档")

        except Exception as e:
            logger.error("初始化记忆库失败: %s", e)
            return 0

        # 批量写入
        count = self.upsert_facts_batch(facts)
        logger.info("记忆库初始化完成: 共写入 %d 条事实", count)
        return count

    def _parse_character_bible(self, path: Path) -> List[Dict[str, Any]]:
        """从人物档案中提取角色事实。"""
        facts: List[Dict[str, Any]] = []
        text = path.read_text(encoding="utf-8")

        # 按 ### 分割人物条目
        sections = re.split(r'\n###\s+', text)
        for sec in sections:
            if not sec.strip():
                continue
            lines = sec.strip().split("\n")
            name = lines[0].strip() if lines else ""
            if not name or len(name) > 10:
                continue

            # 提取属性
            for line in lines[1:]:
                line = line.strip()
                # 性别
                if re.match(r'[-*]\s*\*{0,2}性别\*{0,2}', line):
                    val = self._extract_field_value(line)
                    if val:
                        facts.append({
                            "entity_type": "character",
                            "entity_name": name,
                            "attribute": "gender",
                            "value": val,
                            "chapter": None,
                        })
                # 身份
                elif re.match(r'[-*]\s*\*{0,2}身份\*{0,2}', line):
                    val = self._extract_field_value(line)
                    if val:
                        facts.append({
                            "entity_type": "character",
                            "entity_name": name,
                            "attribute": "identity",
                            "value": val,
                            "chapter": None,
                        })
                # 修为
                elif re.match(r'[-*]\s*\*{0,2}(修为|境界线|修为线)\*{0,2}', line):
                    val = self._extract_field_value(line)
                    if val:
                        facts.append({
                            "entity_type": "character",
                            "entity_name": name,
                            "attribute": "cultivation",
                            "value": val,
                            "chapter": None,
                        })
                # 武器
                elif re.match(r'[-*]\s*\*{0,2}(武器|法宝)\*{0,2}', line):
                    val = self._extract_field_value(line)
                    if val:
                        facts.append({
                            "entity_type": "character",
                            "entity_name": name,
                            "attribute": "weapon",
                            "value": val,
                            "chapter": None,
                        })
                # 灵根
                elif re.match(r'[-*]\s*\*{0,2}灵根\*{0,2}', line):
                    val = self._extract_field_value(line)
                    if val:
                        facts.append({
                            "entity_type": "character",
                            "entity_name": name,
                            "attribute": "spiritual_root",
                            "value": val,
                            "chapter": None,
                        })

        return facts

    def _parse_cultivation_state(self, path: Path) -> List[Dict[str, Any]]:
        """从修为状态表中提取修为事实。"""
        facts: List[Dict[str, Any]] = []
        text = path.read_text(encoding="utf-8")

        in_table = False
        for line in text.split("\n"):
            line = line.strip()
            if not line.startswith("|") or "---" in line:
                continue
            cols = [c.strip() for c in line.split("|") if c.strip()]
            # 跳过表头
            if cols and cols[0] in ("角色", "姓名"):
                continue
            if len(cols) >= 3 and cols[0] and len(cols[0]) >= 2:
                name = cols[0]
                # 修为在第二列或第三列（取决于表格格式）
                cult = ""
                chapter = None
                for col in cols[1:]:
                    if re.match(r'^(第一阶|第二阶|第三阶|第四阶|第五阶|第六阶|第七阶)', col):
                        cult = col
                    elif re.match(r'^第\d+章', col):
                        ch_match = re.search(r'(\d+)', col)
                        if ch_match:
                            chapter = int(ch_match.group(1))
                if cult:
                    facts.append({
                        "entity_type": "character",
                        "entity_name": name,
                        "attribute": "cultivation",
                        "value": cult,
                        "chapter": chapter,
                    })

        return facts

    def _parse_hook_ledger(self, path: Path) -> List[Dict[str, Any]]:
        """从伏笔清单中提取伏笔事实。"""
        facts: List[Dict[str, Any]] = []
        text = path.read_text(encoding="utf-8")

        for line in text.split("\n"):
            line = line.strip()
            if not line.startswith("|") or "---" in line:
                continue
            cols = [c.strip() for c in line.split("|") if c.strip()]
            if len(cols) >= 3 and cols[0] and (cols[0].startswith("H") or "伏笔" in cols[0]):
                hook_id = cols[0]
                hook_content = cols[2] if len(cols) > 2 else cols[1] if len(cols) > 1 else ""
                hook_status = cols[3] if len(cols) > 3 else "待回收"
                if hook_id and hook_id != "编号":
                    facts.append({
                        "entity_type": "event",
                        "entity_name": hook_id,
                        "attribute": "foreshadowing",
                        "value": hook_content,
                        "chapter": None,
                    })
                    facts.append({
                        "entity_type": "event",
                        "entity_name": hook_id,
                        "attribute": "status",
                        "value": hook_status,
                        "chapter": None,
                    })

        return facts

    def _parse_temp_characters(self, path: Path) -> List[Dict[str, Any]]:
        """从临时角色登记中提取角色事实。"""
        facts: List[Dict[str, Any]] = []
        text = path.read_text(encoding="utf-8")

        for line in text.split("\n"):
            line = line.strip()
            if not line.startswith("|") or "---" in line:
                continue
            cols = [c.strip() for c in line.split("|") if c.strip()]
            if len(cols) >= 3 and cols[0] and len(cols[0]) >= 2 and cols[0] not in ("姓名", "角色"):
                name = cols[0]
                gender = cols[1] if len(cols) > 1 else ""
                identity = cols[2] if len(cols) > 2 else ""
                if gender:
                    facts.append({
                        "entity_type": "character",
                        "entity_name": name,
                        "attribute": "gender",
                        "value": gender,
                        "chapter": None,
                    })
                if identity:
                    facts.append({
                        "entity_type": "character",
                        "entity_name": name,
                        "attribute": "identity",
                        "value": identity,
                        "chapter": None,
                    })

        return facts

    def _parse_world_building(self, path: Path) -> List[Dict[str, Any]]:
        """从世界构建文档中提取设定事实。"""
        facts: List[Dict[str, Any]] = []
        text = path.read_text(encoding="utf-8")

        for line in text.split("\n"):
            line = line.strip()
            if line.startswith("- ") or line.startswith("* "):
                content = line[2:].strip()
                if content and len(content) > 5:
                    facts.append({
                        "entity_type": "event",
                        "entity_name": "world_building",
                        "attribute": "pending",
                        "value": content,
                        "chapter": None,
                    })

        return facts

    @staticmethod
    def _extract_field_value(line: str) -> str:
        """从人物档案行中提取字段值。"""
        # 处理 "**字段名**：值" 或 "- 字段名：值" 格式
        line = re.sub(r'[-*#\s]+', '', line, count=1)
        line = line.strip()
        for sep in ("：", ":"):
            if sep in line:
                parts = line.split(sep, 1)
                if len(parts) == 2:
                    val = parts[1].strip()
                    # 清理残余的 markdown 格式
                    val = re.sub(r'\*{1,2}', '', val)
                    return val
        return ""

    # ========================================================================
    # 管理 API
    # ========================================================================

    def get_stats(self) -> Dict[str, Any]:
        """获取记忆库统计信息。"""
        if self._conn is None:
            return {}
        try:
            total = self._conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            current = self._conn.execute("SELECT COUNT(*) FROM facts WHERE is_current = 1").fetchone()[0]
            historical = total - current

            # 按类型统计
            type_stats = {}
            for row in self._conn.execute(
                "SELECT entity_type, COUNT(*) as cnt FROM facts WHERE is_current = 1 "
                "GROUP BY entity_type ORDER BY cnt DESC"
            ).fetchall():
                type_stats[row["entity_type"]] = row["cnt"]

            # 章节范围
            ch_range = self._conn.execute(
                "SELECT MIN(chapter) as min_ch, MAX(chapter) as max_ch FROM facts WHERE chapter IS NOT NULL"
            ).fetchone()

            # 最近访问
            recent = self._conn.execute(
                "SELECT entity_name, attribute, access_count, last_accessed_at "
                "FROM facts WHERE is_current = 1 AND access_count > 0 "
                "ORDER BY last_accessed_at DESC LIMIT 5"
            ).fetchall()

            return {
                "total_facts": total,
                "current_facts": current,
                "historical_facts": historical,
                "max_limit": MAX_FACTS,
                "usage_pct": round(current / MAX_FACTS * 100, 1) if MAX_FACTS else 0,
                "by_type": type_stats,
                "chapter_range": f"第{ch_range['min_ch']}章 ~ 第{ch_range['max_ch']}章" if ch_range and ch_range["min_ch"] else "无",
                "recent_accessed": [dict(r) for r in recent],
            }
        except Exception as e:
            logger.error("获取统计信息失败: %s", e)
            return {}

    def delete_fact(self, fact_id: int) -> bool:
        """删除指定 ID 的事实（同时从 Chroma 中删除）。"""
        if self._conn is None:
            return False
        try:
            # 先查 embedding_id 用于 Chroma 删除
            row = self._conn.execute(
                "SELECT embedding_id FROM facts WHERE id = ?", (fact_id,)
            ).fetchone()
            if not row:
                logger.warning("事实 ID=%d 不存在", fact_id)
                return False

            self._conn.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
            self._conn.commit()

            # 同步删除 Chroma
            if self._collection is not None and row["embedding_id"]:
                try:
                    self._collection.delete(ids=[row["embedding_id"]])
                except Exception as e:
                    logger.warning("Chroma 删除失败: %s", e)

            logger.info("已删除事实 ID=%d", fact_id)
            return True
        except Exception as e:
            logger.error("删除事实失败: %s", e)
            return False

    def cleanup_old_facts(self) -> int:
        """清理所有 is_current=0 的历史版本事实。"""
        if self._conn is None:
            return 0
        try:
            old_ids = self._conn.execute(
                "SELECT id, embedding_id FROM facts WHERE is_current = 0"
            ).fetchall()

            count = len(old_ids)
            self._conn.execute("DELETE FROM facts WHERE is_current = 0")
            self._conn.commit()

            # 同步清理 Chroma
            if self._collection is not None and old_ids:
                try:
                    chroma_ids = [r["embedding_id"] for r in old_ids if r["embedding_id"]]
                    if chroma_ids:
                        self._collection.delete(ids=chroma_ids)
                except Exception as e:
                    logger.warning("Chroma 清理失败: %s", e)

            logger.info("清理完成: 删除 %d 条历史事实", count)
            return count
        except Exception as e:
            logger.error("清理历史事实失败: %s", e)
            return 0

    def list_facts(
        self,
        current_only: bool = True,
        entity_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """列出事实，支持筛选和分页。"""
        if self._conn is None:
            return []
        try:
            conditions = []
            params: List[Any] = []
            if current_only:
                conditions.append("is_current = 1")
            if entity_type:
                conditions.append("entity_type = ?")
                params.append(entity_type)

            where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            cursor = self._conn.execute(
                f"SELECT id, entity_type, entity_name, attribute, value, chapter, "
                f"is_current, access_count, last_accessed_at, created_at "
                f"FROM facts {where} "
                f"ORDER BY chapter DESC, id DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            )
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error("列出事实失败: %s", e)
            return []

    # ========================================================================
    # 资源管理
    # ========================================================================

    def close(self) -> None:
        """关闭数据库连接。"""
        if self._conn is not None:
            try:
                self._conn.close()
                logger.info("SQLite 连接已关闭")
            except Exception as e:
                logger.error("关闭 SQLite 连接失败: %s", e)
            self._conn = None

    def __enter__(self) -> "MemoryAPI":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
        return None


# ============================================================================
# 便捷函数
# ============================================================================

def create_memory() -> MemoryAPI:
    """创建默认配置的 MemoryAPI 实例。"""
    return MemoryAPI()


def init_memory() -> MemoryAPI:
    """创建并初始化 MemoryAPI 实例（从设定文件加载）。"""
    memory = MemoryAPI()
    memory.init_from_settings()
    return memory


# ============================================================================
# CLI
# ============================================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="小说结构化记忆系统 — SQLite + Chroma (v2.0)")
    sub = parser.add_subparsers(dest="command", help="可用命令")

    # init
    sub.add_parser("init", help="从设定文件初始化记忆库")

    # query
    p_query = sub.add_parser("query", help="查询角色")
    p_query.add_argument("name", type=str, help="角色名称")

    # cultivation
    p_cult = sub.add_parser("cultivation", help="查询角色修为")
    p_cult.add_argument("name", type=str, help="角色名称")

    # search
    p_search = sub.add_parser("search", help="语义搜索")
    p_search.add_argument("text", type=str, help="搜索文本")
    p_search.add_argument("--chapter", type=int, default=None, help="当前章节号（用于衰减）")
    p_search.add_argument("--top-k", type=int, default=10, help="返回数量")

    # context
    p_ctx = sub.add_parser("context", help="获取世界上下文")
    p_ctx.add_argument("chapter", type=int, help="目标章节号")

    # stats
    sub.add_parser("stats", help="显示记忆库统计信息")

    # list
    p_list = sub.add_parser("list", help="列出事实")
    p_list.add_argument("--type", type=str, default=None, dest="entity_type", help="按类型筛选")
    p_list.add_argument("--all", action="store_true", dest="show_all", help="显示历史版本")
    p_list.add_argument("--limit", type=int, default=50, help="返回数量")
    p_list.add_argument("--offset", type=int, default=0, help="偏移量")

    # delete
    p_delete = sub.add_parser("delete", help="删除事实")
    p_delete.add_argument("id", type=int, help="事实 ID")

    # cleanup
    sub.add_parser("cleanup", help="清理所有历史版本事实")

    args = parser.parse_args()

    memory = MemoryAPI()

    try:
        if args.command == "init":
            count = memory.init_from_settings()
            print(f"记忆库初始化完成: {count} 条事实")

        elif args.command == "query":
            results = memory.query_characters([args.name])
            for r in results:
                print(f"  {r['entity_name']} | {r['attribute']} | {r['value']} | 第{r['chapter']}章")

        elif args.command == "cultivation":
            result = memory.query_cultivation(args.name)
            if result:
                print(f"{args.name} 当前修为: {result}")
            else:
                print(f"未找到 {args.name} 的修为信息")

        elif args.command == "search":
            results = memory.search(args.text, top_k=args.top_k, current_chapter=args.chapter)
            for r in results:
                decay_info = f" 衰减:{r.get('decay', 1.0):.3f}" if args.chapter else ""
                print(f"  [{r.get('score', 0):.3f}] {r['entity_name']} | {r['attribute']} | {r['value']}{decay_info}")

        elif args.command == "context":
            context = memory.get_world_context(args.chapter)
            print(context)

        elif args.command == "stats":
            stats = memory.get_stats()
            print(f"\n=== 记忆库统计 ===")
            print(f"  当前事实: {stats['current_facts']} / {stats['max_limit']} ({stats['usage_pct']}%)")
            print(f"  历史版本: {stats['historical_facts']}")
            print(f"  章节范围: {stats['chapter_range']}")
            print(f"  按类型分布:")
            for t, c in stats.get("by_type", {}).items():
                print(f"    {t}: {c}")
            if stats.get("recent_accessed"):
                print(f"  最近访问:")
                for r in stats["recent_accessed"]:
                    print(f"    {r['entity_name']}.{r['attribute']} (访问{r['access_count']}次)")

        elif args.command == "list":
            facts = memory.list_facts(
                current_only=not args.show_all,
                entity_type=args.entity_type,
                limit=args.limit,
                offset=args.offset,
            )
            for f in facts:
                current_mark = "" if f["is_current"] else " [历史]"
                print(f"  [{f['id']}]{current_mark} {f['entity_type']}/{f['entity_name']} | {f['attribute']} = {f['value']} | 第{f['chapter']}章")

        elif args.command == "delete":
            ok = memory.delete_fact(args.id)
            print(f"{'已删除' if ok else '删除失败'} ID={args.id}")

        elif args.command == "cleanup":
            count = memory.cleanup_old_facts()
            print(f"清理完成: 删除 {count} 条历史事实")

        else:
            print("记忆系统 v2.0 可用命令：")
            print("  py memory_api.py init                    初始化记忆库")
            print("  py memory_api.py query <角色名>           查询角色")
            print("  py memory_api.py cultivation <角色名>     查询修为")
            print("  py memory_api.py search <文本> --chapter N 语义搜索")
            print("  py memory_api.py context <章节号>         获取世界上下文")
            print("  py memory_api.py stats                   统计信息")
            print("  py memory_api.py list [--type TYPE]      列出事实")
            print("  py memory_api.py delete <ID>             删除事实")
            print("  py memory_api.py cleanup                 清理历史版本")

    finally:
        memory.close()