# -*- coding: utf-8 -*-
"""重建 chroma_store：把 facts.db 现有事实全量灌入本地 BGE-ONNX 向量库。幂等。"""
import sys, io, os, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
# 2026-11 扁平化：01_当前主线_Hermes 已取消，01_代码/tool_scripts 直接挂在 repo 下
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(H, '01_代码/tool_scripts'))
sys.path.insert(0, os.path.join(H, '01_代码/tool_scripts'))

import shutil
chroma_dir = os.path.join(H, 'memory_db', 'chroma_store')
if os.path.isdir(chroma_dir):
    shutil.rmtree(chroma_dir)
    print("removed old chroma_store")

from memory_api import MemoryAPI
api = MemoryAPI()
assert api._collection is not None, "chroma collection 仍为 None"

import sqlite3
conn = sqlite3.connect(os.path.join(H, 'memory_db', 'facts.db'))
conn.row_factory = sqlite3.Row
rows = conn.execute(
    "SELECT id, entity_type, entity_name, attribute, value, chapter, embedding_id, fact_category "
    "FROM facts WHERE is_current = 1 AND value IS NOT NULL AND value != ''").fetchall()
print("current facts to index:", len(rows))

t0 = time.time()
ids, docs, metas = [], [], []
for r in rows:
    ids.append(r['embedding_id'] or f"fact_reb_{r['id']}")
    docs.append(f"{r['entity_name']} {r['attribute']}：{r['value']}")
    metas.append({
        "entity_type": r['entity_type'], "entity_name": r['entity_name'],
        "attribute": r['attribute'], "chapter": r['chapter'] or 0,
        "fact_id": r['id'], "fact_category": r['fact_category'] or 'subplot',
    })
api._collection.upsert(ids=ids, documents=docs, metadatas=metas)
print(f"upserted in {time.time()-t0:.1f}s, collection count = {api._collection.count()}")

print()
print("== 语义检索实测 ==")
for q in ["林渊的糖纸", "顾轻舟为什么帮林渊改数据", "江寒衣是谁"]:
    res = api.search(q, top_k=3, current_chapter=6)
    print(f"Q: {q}")
    for r in res:
        print(f"   {r['score']:.3f} [{r['entity_name']}/{r['attribute']}] {r['value'][:50]}")
