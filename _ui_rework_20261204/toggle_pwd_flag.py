"""临时：切换隔离库 admin 的「未改密」标记，用于截 ChangePasswordGate 真图。

用法：python _ui_rework_20261204\toggle_pwd_flag.py 0|1
"""
import sqlite3
import sys
from pathlib import Path

db = Path(__file__).parent / "localappdata" / "MoAn" / "app.db"
value = sys.argv[1] if len(sys.argv) > 1 else "1"
conn = sqlite3.connect(db)
uid = conn.execute("select id from users where username='admin'").fetchone()[0]
row = conn.execute(
    "select id from settings where user_id=? and key='password_changed'", (uid,)
).fetchone()
if row:
    conn.execute(
        "update settings set value=? where user_id=? and key='password_changed'",
        (value, uid),
    )
else:
    conn.execute(
        "insert into settings (id,user_id,key,value) values (?,?,?,?)",
        (uid[:28] + "pwd", uid, "password_changed", value),
    )
conn.commit()
print("password_changed =", conn.execute(
    "select value from settings where user_id=? and key='password_changed'", (uid,)
).fetchone()[0])
conn.close()
