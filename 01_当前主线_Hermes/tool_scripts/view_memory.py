"""
向量记忆查看工具 — 查看SQLite和ChromaDB中存储的所有内容

用法：
    py view_memory.py              # 查看全部
    py view_memory.py --sqlite     # 只看SQLite
    py view_memory.py --chroma     # 只看ChromaDB
    py view_memory.py --detail     # 显示ChromaDB文档全文
"""

import sqlite3
import sys
import chromadb
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc  # 2026-11：路径走唯一入口，不再硬编码 memory_db
DB_PATH = bc.facts_db_path()
CHROMA_PATH = str(bc.chroma_path())


def view_sqlite(detail: bool = False):
    if not DB_PATH.exists():
        print("SQLite 数据库不存在，请先运行管线生成数据")
        return
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM facts ORDER BY entity_type, entity_name").fetchall()
    print(f"\n{'='*70}")
    print(f"  SQLite 结构化事实库 ({len(rows)} 条)")
    print(f"{'='*70}")
    if not rows:
        print("  (空)")
        return
    for r in rows:
        print(f"\n  [{r['entity_type']}] {r['entity_name']}")
        print(f"    属性: {r['attribute']}")
        print(f"    值: {r['value'][:100]}")
        ch = r['chapter'] if 'chapter' in r.keys() else '?'
        cur = r['is_current'] if 'is_current' in r.keys() else '?'
        fid = r['id'] if 'id' in r.keys() else '?'
        print(f"    章节: {ch} | 当前: {cur} | ID: {fid}")
        if detail:
            print(f"    全文: {r['value']}")
    conn.close()


def view_chroma(detail: bool = False):
    try:
        client = chromadb.PersistentClient(path=CHROMA_PATH)
    except Exception as e:
        print(f"ChromaDB 连接失败: {e}")
        return
    colls = client.list_collections()
    print(f"\n{'='*70}")
    print(f"  ChromaDB 向量存储 ({len(colls)} 个集合)")
    print(f"{'='*70}")
    if not colls:
        print("  (空)")
        return
    for coll in colls:
        count = coll.count()
        print(f"\n  集合: {coll.name} | 条目数: {count}")
        if count == 0:
            continue
        result = coll.get(limit=count)
        for i, (doc_id, doc, meta) in enumerate(zip(result["ids"], result["documents"], result["metadatas"])):
            print(f"\n  [{i+1}] {doc_id}")
            print(f"    文本: {doc[:150]}")
            if meta:
                name = meta.get("entity_name", "?")
                etype = meta.get("entity_type", "?")
                ch = meta.get("chapter", "?")
                cat = meta.get("fact_category", "?")
                print(f"    元数据: entity={name}, type={etype}, chapter={ch}, category={cat}")
            if detail:
                print(f"    全文: {doc}")


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    detail = "--detail" in args
    sqlite_only = "--sqlite" in args
    chroma_only = "--chroma" in args

    if not sqlite_only and not chroma_only:
        sqlite_only = chroma_only = True

    if sqlite_only:
        view_sqlite(detail)
    if chroma_only:
        view_chroma(detail)