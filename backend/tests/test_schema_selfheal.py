"""打包版自愈：老库缺新列时，启动必须自动 ALTER TABLE 补上。

血案：dist53 装了新代码（assets 多了 aliases/tags/attributes），但用户机器上的
老 app.db 没有这三列，而打包版不会跑 alembic → 所有资产接口 500，
前端 Promise.all 一起挂 → 「0 章 · 0 字」，用户看到的就是"服务器内部错误"。
"""
from __future__ import annotations

import sqlite3

from sqlalchemy import create_engine

# 注意：lib.db / lib.config 必须在 conftest 的 isolated_data_dir 设完环境变量后再 import。
# 顶层 import 会让 settings 在收集阶段就固化到真实 data_dir（= 连上用户真实库，
# 全量跑时 token fixture 直接 401"密码不正确"）。所以这里不在模块级导入。


def _load():
    from lib.db import Base, _add_missing_columns

    return Base, _add_missing_columns


def test_missing_columns_are_added(tmp_path):
    Base, _add_missing_columns = _load()
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    # 模拟 dist52 时期的 assets 表（没有 aliases / tags / attributes）
    con.execute(
        """
        CREATE TABLE assets (
            id VARCHAR(32) PRIMARY KEY,
            book_id VARCHAR(32) NOT NULL,
            kind VARCHAR(32) NOT NULL,
            name VARCHAR(200) NOT NULL,
            rel_path VARCHAR(500) NOT NULL,
            summary TEXT NOT NULL,
            hidden_from_ai BOOLEAN NOT NULL,
            reveal_volume INTEGER NOT NULL,
            updated_at DATETIME NOT NULL
        )
        """
    )
    con.execute(
        "INSERT INTO assets VALUES ('a1','b1','setting','雨夜城','canon/setting/雨夜城.md','',0,0,'2026-12-04')"
    )
    con.commit()
    con.close()

    eng = create_engine(f"sqlite:///{db}")
    with eng.begin() as conn:
        Base.metadata.create_all(conn)          # 不存在的表会被建出来，已存在的表不动
        _add_missing_columns(conn)
    eng.dispose()

    con = sqlite3.connect(db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(assets)")]
    assert {"aliases", "tags", "attributes"} <= set(cols)
    # 老数据还在，且新列有默认值可读
    row = con.execute("SELECT name, aliases, tags, attributes FROM assets").fetchone()
    assert row[0] == "雨夜城"
    assert row[1] == "[]" and row[2] == "[]" and row[3] == "[]"
    con.close()


def test_add_missing_columns_is_idempotent(tmp_path):
    Base, _add_missing_columns = _load()
    db = tmp_path / "fresh.db"
    eng = create_engine(f"sqlite:///{db}")
    with eng.begin() as conn:
        Base.metadata.create_all(conn)
        _add_missing_columns(conn)
        _add_missing_columns(conn)  # 第二次不能炸
    eng.dispose()
    con = sqlite3.connect(db)
    n = len([r for r in con.execute("PRAGMA table_info(assets)") if r[1] == "aliases"])
    assert n == 1
    con.close()
