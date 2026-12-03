"""自动备份服务：每日把每本书打包成 zip，保留最近 N 份。

设计（豆包审查 G-P0「没有这个不能收钱」）：
- 单机版：后台线程，启动时跑一次 + 每 24h 跑一次
- 只备 content_root（正文/大纲/设定真源），不备 DB（DB 是索引，可由文件 reindex）
- 保留最近 KEEP 份，超出的按时间删最旧
- 失败只记日志，不影响主服务
- 用户可在 data/_backups/<user>/ 里直接拷走
"""
from __future__ import annotations

import logging
import re
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from lib.config import settings

log = logging.getLogger("novel.backup")

KEEP = 7                 # 每本书保留最近 7 份
INTERVAL = 24 * 3600     # 每 24 小时一次
_THREAD: threading.Thread | None = None

# 备份文件名格式（两代都要认）：
#   旧：<slug>_<YYYYMMDD>_<HHMMSS>[_序号].zip
#   新：<slug>_<YYYYMMDD>_<HHMMSS>_<mmm>[_序号].zip
# 2026-12-02 复审：只认毫秒格式会把升级前的旧备份挡在门外（文件在、列表空、恢复报"不属于"）。
# 必须精确到时间戳段，不能只 startswith("<slug>_")：
# 同前缀书名 A / A_B 时，A 会误匹配/误删 A_B 的备份。
_BACKUP_SUFFIX_RE = re.compile(r"^\d{8}_\d{6}(?:_\d{3})?(?:_\d+)?\.zip$")


def backup_belongs_to(book_slug: str, name: str) -> bool:
    """判断备份文件名是否属于某本书（精确匹配时间戳后缀）。"""
    prefix = f"{book_slug}_"
    if not name.startswith(prefix):
        return False
    return bool(_BACKUP_SUFFIX_RE.match(name[len(prefix):]))


def list_backup_paths(bdir: Path, book_slug: str) -> list[Path]:
    """列出属于某本书的备份（排除同前缀书名 / 非法文件名）。"""
    if not bdir.is_dir():
        return []
    return [p for p in bdir.glob(f"{book_slug}_*.zip")
            if p.is_file() and backup_belongs_to(book_slug, p.name)]


def _backup_root() -> Path:
    return settings.data_path / "_backups"


def backup_one(book_slug: str, content_root: Path, user_id: str) -> Path | None:
    """打一本书的 zip，返回路径；失败返回 None。"""
    if not content_root or not content_root.is_dir():
        return None
    bdir = _backup_root() / user_id
    bdir.mkdir(parents=True, exist_ok=True)
    # 毫秒级时间戳 + 同名序号兜底（豆包审查 ⑦：自动备份原来用秒级，同秒会静默覆盖）
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    zpath = bdir / f"{book_slug}_{ts}.zip"
    if zpath.exists():
        i = 2
        while True:
            cand = bdir / f"{book_slug}_{ts}_{i}.zip"
            if not cand.exists():
                zpath = cand
                break
            i += 1
    try:
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(content_root.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(content_root))
        _prune(bdir, book_slug)
        return zpath
    except Exception as e:  # noqa: BLE001
        log.warning("备份 %s 失败：%s", book_slug, e)
        try:
            zpath.unlink(missing_ok=True)
        except Exception:
            pass
        return None


def _prune(bdir: Path, book_slug: str, keep: int = KEEP) -> int:
    """删除同书名超出 keep 份的旧备份。返回删除数。

    只处理严格属于本书的备份（A / A_B 同前缀不会互相误删）。
    """
    items = sorted(list_backup_paths(bdir, book_slug),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for old in items[keep:]:
        try:
            old.unlink()
            removed += 1
        except Exception:
            pass
    return removed


def run_once() -> dict:
    """跑一次全量备份。同步调用（也可被线程调）。"""
    from lib.db import get_session_factory
    from lib.models import Book
    from sqlalchemy import select

    import asyncio

    async def _load():
        factory = get_session_factory()
        async with factory() as s:
            rows = (await s.execute(select(Book))).scalars().all()
            return [(b.slug, Path(b.content_root) if b.content_root else None, b.owner_id) for b in rows]

    try:
        books = asyncio.run(_load())
    except Exception as e:  # noqa: BLE001
        # 已有事件循环时（被 async 上下文调）退回线程内新建
        try:
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                books = ex.submit(lambda: asyncio.run(_load())).result(timeout=30)
        except Exception as e2:  # noqa: BLE001
            log.warning("读取书列表失败，跳过备份：%s / %s", e, e2)
            return {"ok": False, "error": str(e2)[:200]}

    done, failed = 0, 0
    for slug, root, uid in books:
        p = backup_one(slug, root, uid)
        if p:
            done += 1
        else:
            failed += 1
    log.info("自动备份完成：成功 %d，跳过/失败 %d", done, failed)
    return {"ok": True, "backed_up": done, "failed": failed, "total": len(books)}


def _loop() -> None:
    while True:
        try:
            run_once()
        except Exception as e:  # noqa: BLE001
            log.warning("自动备份线程异常：%s", e)
        time.sleep(INTERVAL)


def start_daily_backup() -> None:
    """启动后台每日备份线程（幂等）。"""
    global _THREAD
    if _THREAD is not None and _THREAD.is_alive():
        return
    _THREAD = threading.Thread(target=_loop, name="daily-backup", daemon=True)
    _THREAD.start()
    log.info("每日自动备份已启动（间隔 %d 小时，保留 %d 份）", INTERVAL // 3600, KEEP)
