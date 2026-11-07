"""临时核对：迁移结果与伏笔风险分级。"""
import io
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

DB = Path(__file__).resolve().parents[2] / "tracking_db" / "九曲锈河.db"
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row

print("=== characters ===")
for r in conn.execute("SELECT code,name,type,first_chapter,last_chapter,source "
                      "FROM entities WHERE kind='character' ORDER BY code"):
    print(f"  {r['code']:9} {r['name']:8} {r['type']:4} "
          f"首{r['first_chapter']} 末{r['last_chapter']}  [{r['source']}]")

print("=== locations ===")
for r in conn.execute("SELECT code,name,first_chapter,last_chapter FROM entities "
                      "WHERE kind='location' ORDER BY code"):
    print(f"  {r['code']:9} {r['name']:28} 首{r['first_chapter']} 末{r['last_chapter']}")

print("=== artifacts ===")
for r in conn.execute("SELECT code,name,first_chapter,last_chapter FROM entities "
                      "WHERE kind='artifact' ORDER BY code"):
    print(f"  {r['code']:9} {r['name']:12} 首{r['first_chapter']} 末{r['last_chapter']}")

print("=== relationships ===")
for r in conn.execute("SELECT code,from_name,to_name,relation,updated_chapter "
                      "FROM relationships ORDER BY code"):
    print(f"  {r['code']:8} {r['from_name']} -{r['relation']}-> {r['to_name']} "
          f"(至第{r['updated_chapter']}章)")

print("=== foreshadows（按风险排序，截至第5章）===")
for r in conn.execute("SELECT code,gap_chapters,risk,planted_chapter,substr(content,1,34) s "
                      "FROM foreshadows ORDER BY "
                      "CASE risk WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, "
                      "gap_chapters DESC"):
    print(f"  [{(r['risk'] or '-'):7}] 隔{(r['gap_chapters'] if r['gap_chapters'] is not None else -1):>3}章 "
          f"{(r['code'] or '—'):6} {r['s']}")

bad = conn.execute("SELECT COUNT(*) FROM foreshadows WHERE code IS NULL OR code=''").fetchone()[0]
print(f"\n无编号伏笔: {bad}")
for prefix, table, col, extra in [("CHAR_", "entities", "code", "AND kind='character'"),
                                  ("LOC_", "entities", "code", "AND kind='location'"),
                                  ("ART_", "entities", "code", "AND kind='artifact'"),
                                  ("REL_", "relationships", "code", "")]:
    dup = conn.execute(f"SELECT {col}, COUNT(*) c FROM {table} WHERE book='九曲锈河' "
                       f"AND COALESCE({col},'')<>'' {extra} GROUP BY 1 HAVING c>1").fetchall()
    print(f"{prefix} 编号重复: {[tuple(d) for d in dup] or '无'}")
conn.close()
