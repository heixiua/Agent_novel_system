"""清理网页通道测试产生的任务记录。"""
import sqlite3
from pathlib import Path

DB = Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\storage\web_ai\web_tasks.db")
print("db exists:", DB.is_file())
if DB.is_file():
    c = sqlite3.connect(DB)
    before = c.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    c.execute("DELETE FROM tasks WHERE state='prepared'")
    c.commit()
    after = c.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    print(f"tasks: {before} -> {after} (cleared {before - after} prepared)")
    rows = c.execute("SELECT state, COUNT(*) FROM tasks GROUP BY state").fetchall()
    print("remaining by state:", rows)
    c.close()
