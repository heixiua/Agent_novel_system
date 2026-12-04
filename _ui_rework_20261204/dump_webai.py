import sqlite3
from pathlib import Path
p = Path(r"D:/AI sandbox/dsh-sandbox/Replicate_anything/_ui_rework_20261204/localappdata/MoAn/web_ai/gateway/webai2api.db")
c = sqlite3.connect(p)
tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
print(tabs)
for t in tabs:
    if any(k in t.lower() for k in ("account", "channel", "credential", "user", "platform", "cookie")):
        try:
            rows = c.execute(f"select * from {t} limit 5").fetchall()
            cols = [d[0] for d in c.execute(f"select * from {t} limit 1").description]
            print(t, cols, len(rows))
            for r in rows[:3]:
                print("  ", str(r)[:300])
        except Exception as e:
            print(t, "ERR", e)
