import sqlite3, sys
p = r"C:\temp\chat_migration_test.db"
c = sqlite3.connect(p)
ts = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print("TABLES=" + repr(ts))
print("CHAT_TABLES=" + repr([t for t in ts if t.startswith("chat_")]))
