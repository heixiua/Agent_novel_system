"""启动时把老库的绝对 content_root 迁成 data_dir 相对路径。

第七轮 O1：
- 旧版把 <DATA_DIR>/<owner>/<slug> 绝对路径写进 books.content_root；
- DATA_DIR 一搬（解压到新目录/清洁机复制 fixture），DB 仍指着旧绝对路径；
- 本服务把数据目录内的绝对路径改存 ``<owner>/<slug>``，复制/搬迁后自然指向新目录。

安全：
- 只改内部书；数据目录外的绝对路径标 external=True，原值保留。
- 任何修改前先复制一份 SQLite 备份到 ``data_dir/_migrations/``；备份失败则不迁移。
- 报告只写相对 book id/slug 与计数，不打印用户真实绝对路径。
"""
from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.book_paths import normalize_book_root
from lib.config import settings
from lib.models import Book

log = logging.getLogger("novel.path_migration")


def _migration_dir() -> Path:
    d = settings.data_path / "_migrations"
    d.mkdir(parents=True, exist_ok=True)
    return d


def backup_database() -> Path | None:
    """复制当前 SQLite 数据库（不存在则返回 None）。"""
    db = settings.data_path / "app.db"
    if not db.is_file():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = _migration_dir() / f"app.db.{stamp}.bak"
    shutil.copy2(db, dst)
    # 有 -wal 时一并备份，回滚才是完整快照
    for suffix in ("-wal", "-shm"):
        side = Path(str(db) + suffix)
        if side.is_file():
            shutil.copy2(side, Path(str(dst) + suffix))
    return dst


def _report(rows: list[dict], backup: Path | None, changed: int) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = _migration_dir() / f"book_paths_{stamp}.json"
    payload = {
        "ok": True,
        "at": datetime.now(timezone.utc).isoformat(),
        "changed": changed,
        "books": rows,
        "backup": backup.name if backup else "",
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


async def migrate_book_paths(session: AsyncSession) -> dict:
    """返回 {ok, changed, report, backup}；失败不阻断启动。"""
    books = (await session.execute(select(Book))).scalars().all()
    if not books:
        return {"ok": True, "changed": 0, "report": "", "backup": ""}

    plans: list[tuple[Book, str, bool, str]] = []
    external = 0
    for b in books:
        old = str(b.content_root_rel or "")
        new, ext = normalize_book_root(old, b.owner_id, b.slug)
        if ext:
            external += 1
        if new != old or bool(b.content_root_external) != ext:
            plans.append((b, new, ext, old))

    if not plans:
        return {"ok": True, "changed": 0, "report": "", "backup": "", "external": external}

    try:
        backup = backup_database()
    except OSError as exc:
        log.warning("书路径迁移跳过：数据库备份失败（%s）", type(exc).__name__)
        return {"ok": False, "changed": 0, "error": "backup_failed"}

    rows: list[dict] = []
    data_root = settings.data_path.resolve()
    for b, new, ext, old in plans:
        kind = "external" if ext else "relative"
        if not ext and old and Path(old).is_absolute():
            try:
                inside = Path(old).resolve().is_relative_to(data_root)
            except OSError:
                inside = False
            kind = "absolute_inside_data" if inside else "absolute_copy"
        rows.append({"id": b.id, "slug": b.slug, "kind": kind, "to": new if not ext else Path(new).name})
        b.content_root_rel = new
        b.content_root_external = ext

    try:
        await session.commit()
        report = _report(rows, backup, len(plans))
    except Exception:
        await session.rollback()
        raise
    log.info("书路径迁移：%d 本（外部 %d），备份 %s，报告 %s",
             len(plans), external, backup.name if backup else "-", report.name)
    return {
        "ok": True,
        "changed": len(plans),
        "external": external,
        "report": report.name,
        "backup": backup.name if backup else "",
    }
