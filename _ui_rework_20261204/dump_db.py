import sqlite3, json, sys
from pathlib import Path
db = Path(r"D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/localappdata/MoAn/app.db")
c = sqlite3.connect(db)
print("settings:")
for k, v in c.execute("select key,value from settings where key not like '%password%'"):
    print(" ", k, "=", str(v)[:160])
print("tasks:", c.execute("select count(*) from tasks").fetchone()[0])
for row in c.execute("select id,kind,status,step,progress,created_at from tasks order by created_at desc limit 5"):
    print("  task", row)
print("books:", c.execute("select id,name from books").fetchall())
