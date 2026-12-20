"""数据库层：async SQLAlchemy + SQLite(dev)/PostgreSQL(prod)。

设计原则（R1 一个事实只放一处）：
- 内容真源在文件（md/json），DB 只存**索引、状态、用户、任务**。
- 不在 DB 里存正文。
"""
from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from lib.config import settings


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """返回全局异步数据库引擎（懒创建单例）。"""
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.debug and settings.env == "dev",
            future=True,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """返回全局异步会话工厂（懒创建单例）。"""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def init_db() -> None:
    """建表 + 补齐缺失列（开发期 create_all；打包版没有 alembic 也要能自愈）。

    为什么必须自愈：打包版的 DATA_DIR 是用户机器上的老库，模型加了新列
    （比如 assets.aliases）而库里没有 → 每个相关接口 500。
    用户装的是 exe，不可能让他去跑 alembic，启动时必须自动 ALTER TABLE 补列。
    """
    # 导入模型以注册到 Base.metadata
    from lib import models  # noqa: F401

    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_missing_columns)


def _add_missing_columns(sync_conn) -> None:
    """幂等补列：只 ADD，不删不改，失败不影响启动（记日志）。"""
    from sqlalchemy import inspect, text

    # 必须自己把模型注册进 metadata，不能依赖调用方先 import（T1：不靠自觉）
    from lib import models  # noqa: F401

    insp = inspect(sync_conn)
    existing = set(insp.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            try:
                ddl = (
                    f'ALTER TABLE "{table.name}" ADD COLUMN '
                    f'"{col.name}" {col.type.compile(sync_conn.dialect)}'
                )
                # SQLite 加 NOT NULL 列必须带默认值
                default = getattr(col.default, "arg", None)
                if default is not None and not callable(default):
                    if isinstance(default, str):
                        ddl += " DEFAULT '" + default.replace("'", "''") + "'"
                    elif isinstance(default, bool):
                        ddl += f" DEFAULT {1 if default else 0}"
                    else:
                        ddl += f" DEFAULT {default}"
                elif not col.nullable:
                    t = str(col.type).upper()
                    ddl += " DEFAULT 0" if ("BOOL" in t or "INT" in t) else " DEFAULT ''"
                sync_conn.execute(text(ddl))
                print(f"[db] 自动补列 {table.name}.{col.name}")
            except Exception as exc:  # noqa: BLE001 - 补列失败不该让应用起不来
                print(f"[db] 补列失败 {table.name}.{col.name}: {exc}")


async def close_db() -> None:
    """释放数据库引擎并重置全局单例。"""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：每个请求一个 session。"""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
