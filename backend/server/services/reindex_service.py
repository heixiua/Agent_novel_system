"""文件↔DB 对账（reindex）：文件是真源，DB 只是索引。

豆包审查 D-P1：`update_chapter` 先写文件再 commit，commit 失败后文件已变、md5 仍旧；
`create_chapter` 先写文件再 commit，唯一键冲突会留孤儿文件；`read_chapter` 文件丢失时静默返回空。

本模块提供：
- `scan_book(root)`：扫描磁盘上的章节文件，解析章号
- `reconcile_book(session, book)`：对比 DB 索引与磁盘，修正/报告差异
    · 文件在、DB 无 → 补建索引（从文件读回算 md5/字数）
    · DB 在、文件无 → 标记（返回 missing，不静默当空）
    · 两边都在但 md5 不一致 → 用文件内容重算（文件是真源）
    · 文件名与 DB rel_path 不符 → 以磁盘为准修正 rel_path
- `reconcile_all()`：启动时对全库跑一次

所有修正都写成**明确的报告**返回，不静默。
"""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

log = logging.getLogger("novel.reindex")

# chapters/第01章.md  →  1
_CH_RE = re.compile(r"第\s*(\d+)\s*章")


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _count_words(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def recover_ibak(root: Path) -> list[str]:
    """崩溃恢复：插入章节时原文件被改名成 `.<章名>.<ts>.<ext>.ibak`，
    若进程在 os.replace 完成前崩溃，磁盘上就只剩 .ibak。

    规则：正常章文件不存在、但存在对应 .ibak → 把 .ibak 改回正常名。
    返回恢复的文件名列表（供启动日志）。
    """
    recovered: list[str] = []
    chdir = root / "chapters"
    if not chdir.is_dir():
        return recovered
    for bak in chdir.glob("*.ibak"):
        # .第02章.20261202_123456.md.ibak  →  第02章.md
        nm = bak.name
        if not nm.startswith(".") or not nm.endswith(".ibak"):
            continue
        inner = nm[1:-5]  # 去掉前导点与 .ibak
        parts = inner.split(".")
        if len(parts) < 3:
            continue
        # 末段是扩展名，中间那段是时间戳
        ext = parts[-1]
        target = chdir / f"{parts[0]}.{ext}"
        if not target.exists():
            try:
                bak.rename(target)
                recovered.append(target.name)
            except Exception:
                pass
    return recovered


def scan_book(root: Path) -> dict[int, dict]:
    """扫描 books 的 chapters/ 目录，返回 {章号: {rel_path, text, md5, words}}。

    跳过备份/临时文件（.bak/.deleted/.tmp/.ibak）。
    """
    out: dict[int, dict] = {}
    chdir = root / "chapters"
    if not chdir.is_dir():
        return out
    for f in sorted(chdir.glob("*.md")):
        name = f.name
        if any(x in name for x in (".bak", ".deleted", ".tmp", ".ibak")):
            continue
        m = _CH_RE.search(name)
        if not m:
            continue
        n = int(m.group(1))
        try:
            text = f.read_text(encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            log.warning("读章节文件失败 %s: %s", f, e)
            continue
        out[n] = {
            "rel_path": str(f.relative_to(root)).replace("\\", "/"),
            "text": text,
            "md5": _md5(text),
            "words": _count_words(text),
        }
    return out


async def reconcile_book(session, book) -> dict:
    """对一本书做对账，返回报告（不改正文文件，只修 DB 索引）。"""
    from lib.models import Chapter
    from lib.textfmt import title_from_path, title_from_text
    from sqlalchemy import select

    root = Path(book.content_root) if book.content_root else None
    report = {"book": book.slug, "added": [], "missing": [], "fixed_md5": [],
              "fixed_path": [], "fixed_title": [], "recovered_ibak": [], "ok": True}
    if not root or not root.is_dir():
        report["ok"] = False
        report["error"] = "书籍目录不存在"
        return report

    # 0) 先尝试从 .ibak 崩溃残留恢复（豆包审查 ①：原文件已改名但没落位就崩了）
    try:
        report["recovered_ibak"] = recover_ibak(root)
    except Exception as e:  # noqa: BLE001
        log.warning("恢复 .ibak 失败 %s: %s", book.slug, e)

    disk = scan_book(root)
    rows = (await session.execute(
        select(Chapter).where(Chapter.book_id == book.id)
    )).scalars().all()
    by_num = {c.number: c for c in rows}

    # 1) 磁盘有、DB 无 → 补索引（标题从正文首行/文件名回填，绝不写空导致「未命名」）
    for n, info in disk.items():
        if n not in by_num:
            session.add(Chapter(
                book_id=book.id, number=n,
                title=title_from_text(info["text"], n) or title_from_path(info["rel_path"], n),
                rel_path=info["rel_path"], md5=info["md5"], word_count=info["words"],
            ))
            report["added"].append(n)
            continue
        c = by_num[n]
        # 2) md5 不一致 → 文件是真源，重算（豆包 D-P1：commit 失败会导致 md5 陈旧）
        if c.md5 != info["md5"]:
            c.md5 = info["md5"]
            c.word_count = info["words"]
            report["fixed_md5"].append(n)
        # 3) rel_path 不符（文件名变了）→ 以磁盘为准
        if c.rel_path.replace("\\", "/") != info["rel_path"]:
            c.rel_path = info["rel_path"]
            report["fixed_path"].append(n)
        # 3b) 标题丢了（历史删章恢复留下的空标题）→ 回填，避免永远显示「未命名」
        if not (c.title or "").strip() and info["words"] > 0:
            back = title_from_text(info["text"], n) or title_from_path(info["rel_path"], n)
            if back:
                c.title = back
                report["fixed_title"].append(n)

    # 4) DB 有、磁盘无 → 报告（不删索引，让人决定；也不静默当空）
    for n, c in by_num.items():
        if n not in disk:
            report["missing"].append(n)

    if report["added"] or report["fixed_md5"] or report["fixed_path"] or report["fixed_title"]:
        await session.commit()
    # 清理报告噪音
    report["changed"] = bool(report["added"] or report["fixed_md5"] or report["fixed_path"]
                             or report["fixed_title"])
    return report


async def reconcile_all() -> dict:
    """对全库跑一次对账。返回汇总。"""
    from lib.db import get_session_factory
    from lib.models import Book
    from sqlalchemy import select

    factory = get_session_factory()
    total = {"books": 0, "added": 0, "missing": 0, "fixed_md5": 0, "fixed_path": 0,
             "fixed_title": 0, "details": []}
    async with factory() as s:
        books = (await s.execute(select(Book))).scalars().all()
        for b in books:
            try:
                r = await reconcile_book(s, b)
            except Exception as e:  # noqa: BLE001
                log.warning("对账 %s 失败：%s", b.slug, e)
                continue
            total["books"] += 1
            total["added"] += len(r["added"])
            total["missing"] += len(r["missing"])
            total["fixed_md5"] += len(r["fixed_md5"])
            total["fixed_path"] += len(r["fixed_path"])
            total["fixed_title"] += len(r.get("fixed_title") or [])
            if r["changed"] or r["missing"]:
                total["details"].append(r)
    return total
