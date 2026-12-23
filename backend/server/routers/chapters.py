"""章节：列表 / 读 / 写 / 存（文件真源 + 索引）。

要点：
- 正文写文件（md），DB 只维护索引（number/rel_path/md5/word_count）
- 写入必须读回校验（AGENTS.md T3 落盘读回）
- 路径走 safe_join（防穿越）
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.exports import download_dir, write_text_file
from lib.models import Book, Chapter, User
from lib.path_safety import safe_join
from lib.timefmt import iso_utc
from server.auth import get_current_user

router = APIRouter()


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _count_words(text: str) -> int:
    # 汉字口径与 QUANT/机检一致（2026-12-13 统一，不再把标点算成字）
    from server.prompting.style_library import hanzi_count

    return hanzi_count(text)


class ChapterIn(BaseModel):
    number: int = Field(ge=1)
    title: str = Field(default="", max_length=200)
    text: str = Field(default="")


class ChapterPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    text: str | None = None
    # 乐观锁（审查 P2 #7）：客户端加载时拿到的 md5。传了且与库内不一致 → 409，
    # 避免两个窗口同开一章时后保存的静默覆盖先保存的。
    base_md5: str | None = Field(default=None, max_length=64)


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


def _chapter_dict(c: Chapter) -> dict:
    return {
        "id": c.id,
        "number": c.number,
        "title": c.title,
        "rel_path": c.rel_path,
        "md5": c.md5,
        "word_count": c.word_count,
        "status": c.status,
        "updated_at": iso_utc(c.updated_at),
    }


def _title_from_outline(root: Path, number: int) -> str:
    """从 canonical 章纲卡标题回填章名；找不到返回空，不编“未命名”。"""
    p = root / "outlines" / "02_章纲卡" / f"第{number:02d}章.md"
    if not p.is_file():
        return ""
    try:
        from server.routers.outlines import parse_card

        big = str(parse_card(p.read_text(encoding="utf-8", errors="replace")).get("big_title") or "")
    except Exception:
        return ""
    big = re.sub(r"^章纲卡\s*[·・]\s*", "", big).strip()
    m = re.search(r"第\s*0*\d+\s*章\s*[《<·・]?\s*([^》>\n]+)", big)
    if not m:
        return ""
    title = re.sub(r"[（(][^）)]*[）)]$", "", m.group(1)).strip(" ·-—")
    return title[:200]


async def _fill_missing_titles(session: AsyncSession, book: Book, rows: list[Chapter]) -> bool:
    """列表读取时回填老数据的空标题（文件是章纲卡真源）。返回是否改了 DB。"""
    changed = False
    for c in rows:
        if (c.title or "").strip():
            continue
        t = _title_from_outline(Path(book.content_root), c.number)
        if t:
            c.title = t
            changed = True
    if changed:
        await session.commit()
    return changed


@router.get("/{book_id}/chapters")
async def list_chapters(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出书内章节索引（补全缺失标题，按章号升序）。"""
    book = await _own_book(book_id, user, session)
    rows = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.number))
    ).scalars().all()
    await _fill_missing_titles(session, book, list(rows))
    return {"ok": True, "chapters": [_chapter_dict(c) for c in rows]}


@router.get("/{book_id}/chapters/trash")
async def list_chapter_trash(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """章节回收站：列出删掉的章节（P2-13）。放在 {number} 路由之前，避免被当成章号。"""
    book = await _own_book(book_id, user, session)
    from server.services import chapter_trash

    try:
        items = chapter_trash.list_trash(Path(book.content_root))
    except OSError as e:
        raise HTTPException(500, f"回收站读取失败：{e}")
    return {"ok": True, "items": items, "count": len(items)}


class RestoreChapterIn(BaseModel):
    file: str = Field(..., max_length=200, description="回收站里的文件名")


@router.post("/{book_id}/chapters/trash/restore")
async def restore_chapter_from_trash(
    book_id: str,
    body: RestoreChapterIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从章节回收站一键恢复：正文、标题、章号都按删除前还原（P2-13 / P2-09）。"""
    book = await _own_book(book_id, user, session)
    from server.services import chapter_trash

    root = Path(book.content_root)
    try:
        r = chapter_trash.restore(root, body.file)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except FileNotFoundError:
        raise HTTPException(404, "回收站里没有这个文件（可能已被恢复）") from None
    except FileExistsError as e:
        raise HTTPException(409, str(e)) from e
    except OSError as e:
        raise HTTPException(500, f"恢复失败：{e}") from e

    text = r["text"]
    dup = (
        await session.execute(
            select(Chapter).where(Chapter.book_id == book_id, Chapter.number == r["number"])
        )
    ).scalar_one_or_none()
    if dup is not None:  # 索引里还有同号章（极少见）→ 回滚文件，明确报错
        dst = root / r["rel_path"]
        try:
            dst.rename(root / "chapters" / "_trash" / body.file)
        except OSError:
            pass
        raise HTTPException(409, f"索引里已有第 {r['number']} 章，不能恢复（请先重建索引）")
    ch = Chapter(
        book_id=book_id,
        number=r["number"],
        title=r["title"],
        rel_path=r["rel_path"],
        md5=_md5(text),
        word_count=_count_words(text),
    )
    session.add(ch)
    await session.commit()
    await session.refresh(ch)
    return {"ok": True, "chapter": _chapter_dict(ch), "restored_from": body.file}


@router.get("/{book_id}/chapters/{number}")
async def read_chapter(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读取指定章正文与元信息，正文文件缺失抛 409。"""
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    path = safe_join(Path(book.content_root), ch.rel_path)
    if not path.is_file():
        # 文件是真源：索引在但文件没了 → 明确 409，绝不静默返回空
        # （豆包审查 D-P1：原来返回 ""，用户会看到空白正文并保存，覆盖掉真实内容）
        raise HTTPException(
            status_code=409,
            detail=f"第 {number} 章正文文件缺失（{ch.rel_path}）。"
                   f"可能被移动/删除，或索引与磁盘不一致。请到「版本历史」或备份恢复，"
                   f"或调用 POST /api/books/{book_id}/reindex 检查。",
        )
    text = path.read_text(encoding="utf-8", errors="replace")
    return {"ok": True, "chapter": _chapter_dict(ch), "text": text,
            "text_md5": _md5(text), "text_matches_index": _md5(text) == ch.md5}


@router.post("/{book_id}/chapters")
async def create_chapter(
    book_id: str,
    body: ChapterIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """新建章节并写正文文件与索引，重复或磁盘已存在则报错。"""
    book = await _own_book(book_id, user, session)
    dup = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == body.number))
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"第 {body.number} 章已存在")

    rel = f"chapters/第{body.number:02d}章.md"
    path = safe_join(Path(book.content_root), rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    # 文件是真源：索引缺但这章文件已经有内容 → 绝不覆盖（会直接吞掉正文）。
    # 用户实测过「索引说没有、点新建说已存在、列表又看不见」，这里给出可操作的出路。
    if path.exists() and path.stat().st_size > 0:
        raise HTTPException(
            status_code=409,
            detail=f"磁盘上已有第 {body.number} 章正文（{rel}），但索引里没有它。"
                   f"请先点「目录 → 重建索引」（POST /api/books/{book_id}/reindex）把它收进列表，不要新建覆盖。",
        )
    path.write_text(body.text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != body.text:  # T3 读回
        raise HTTPException(status_code=500, detail="写入后读回不一致")

    ch = Chapter(
        book_id=book_id,
        number=body.number,
        title=(body.title or "").strip() or _title_from_outline(Path(book.content_root), body.number),
        rel_path=rel,
        md5=_md5(body.text),
        word_count=_count_words(body.text),
    )
    session.add(ch)
    await session.commit()
    await session.refresh(ch)
    return {"ok": True, "chapter": _chapter_dict(ch)}


@router.patch("/{book_id}/chapters/{number}")
async def update_chapter(
    book_id: str,
    number: int,
    body: ChapterPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """更新章节标题或正文（乐观锁+备份+原子写），返回章节。"""
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    if body.title is not None:
        ch.title = body.title
    if body.text is not None:
        # 乐观锁：客户端带着旧 md5 来保存，而服务端已不是那个版本 → 拒绝，别静默覆盖
        if body.base_md5 is not None and ch.md5 and body.base_md5 != ch.md5:
            raise HTTPException(
                status_code=409,
                detail="这一章已被其它窗口修改过（版本不一致）。请刷新后再改，"
                       "否则你的修改会覆盖掉别人的内容。",
            )
        path = safe_join(Path(book.content_root), ch.rel_path)
        # 写前备份（保留可恢复）。内测 P3-04：空文件不备份，0 字节 .bak 没有信息量。
        if path.is_file() and path.stat().st_size > 0:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            bak = path.with_name(f"{path.stem}.{ts}{path.suffix}.bak")
            bak.write_bytes(path.read_bytes())
        # 原子写：temp → fsync → os.replace（豆包审查 D-P1：
        # 原来直接 write_text，进程崩溃会留下半截文件）
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            with tmp.open("w", encoding="utf-8", newline="\n") as f:
                f.write(body.text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)  # 原子替换
        except Exception as e:
            try: tmp.unlink()
            except Exception: pass
            raise HTTPException(status_code=500, detail=f"原子写入失败：{e}")
        back = path.read_text(encoding="utf-8")
        if back != body.text:  # T3
            raise HTTPException(status_code=500, detail="写入后读回不一致")
        ch.md5 = _md5(body.text)
        ch.word_count = _count_words(body.text)

    await session.commit()
    await session.refresh(ch)
    return {"ok": True, "chapter": _chapter_dict(ch)}


@router.delete("/{book_id}/chapters/{number}")
async def delete_chapter(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除章节：正文移进章节回收站 `chapters/_trash/` + sidecar 元数据，DB 索引移除。

    内测 P2-13 / P2-09：原来只在原目录改名 `.deleted`，回收站看不到、恢复后标题丢失。
    现在删除即可在产品内「章节回收站」一键恢复，标题/章号按删除前还原。
    """
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    from server.services import chapter_trash

    path = safe_join(Path(book.content_root), ch.rel_path)
    moved: dict | None = None
    if path.is_file():
        try:
            moved = chapter_trash.move_to_trash(
                Path(book.content_root), path, number=ch.number, title=ch.title, rel_path=ch.rel_path
            )
        except OSError as e:
            raise HTTPException(500, f"移入回收站失败，章节未删除：{e}")
    deletes_title = ch.title
    await session.delete(ch)
    await session.commit()
    return {
        "ok": True,
        "deleted": number,
        "backup": (moved or {}).get("file", ""),
        "title": deletes_title,
        "trash_rel": (moved or {}).get("rel_path", ""),
        "note": "已移入章节回收站，可在「章节 → 回收站」一键恢复" if moved else "索引已删除（正文文件原本就不存在）",
    }


class InsertChapterIn(BaseModel):
    anchor: int = Field(ge=1)
    where: str = Field(default="below", pattern="^(above|below)$")


@router.post("/{book_id}/chapters/insert")
async def insert_chapter_atomic(
    book_id: str,
    body: InsertChapterIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """在锚点上方/下方插入空章，后续章号整体+1——**服务端单接口原子操作**。

    安全性（豆包审查 D-P0）：
    - 先在内存读齐所有要移动的章节正文，任何读取失败即中止，不动任何文件
    - 所有新内容先写 `.tmp` 临时文件并读回校验，全部成功才 os.replace 落位
    - 文件全部落位后再单事务更新 DB；DB 失败则用备份回滚文件
    - 书级锁（进程内）防并发插入撞号
    """
    from server.services import book_locks

    book = await _own_book(book_id, user, session)
    target = body.anchor if body.where == "above" else body.anchor + 1
    root = Path(book.content_root)

    async with book_locks.lock(book_id):
        rows = (
            await session.execute(
                select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.number)
            )
        ).scalars().all()
        by_num = {c.number: c for c in rows}
        if body.anchor not in by_num:
            raise HTTPException(status_code=404, detail="锚点章节不存在")

        # 1) 从大到小读齐要移动的章节正文（含标题/状态），内存快照
        to_shift = [n for n in sorted(by_num) if n >= target]
        snapshot: dict[int, dict] = {}
        for n in to_shift:
            c = by_num[n]
            p = safe_join(root, c.rel_path)
            if not p.is_file():
                raise HTTPException(status_code=409, detail=f"第 {n} 章正文文件缺失，插入中止（不丢稿）")
            snapshot[n] = {
                "text": p.read_text(encoding="utf-8"),
                "title": c.title, "status": c.status, "id": c.id,
            }

        # 2) 写临时文件（目标编号 = 原+1），全部读回校验
        tmp_files: list[tuple[Path, Path, str]] = []  # (tmp, final_path, text)
        try:
            for n in to_shift:
                new_rel = f"chapters/第{n + 1:02d}章.md"
                final = safe_join(root, new_rel)
                final.parent.mkdir(parents=True, exist_ok=True)
                tmp = final.with_name(f".{final.name}.{os.getpid()}.tmp")
                text = snapshot[n]["text"]
                tmp.write_text(text, encoding="utf-8", newline="\n")
                if tmp.read_text(encoding="utf-8") != text:
                    raise RuntimeError(f"第 {n} 章临时文件读回不一致")
                tmp_files.append((tmp, final, text))
            # 新插入的空章
            new_rel = f"chapters/第{target:02d}章.md"
            new_final = safe_join(root, new_rel)
            new_tmp = new_final.with_name(f".{new_final.name}.{os.getpid()}.tmp")
            new_tmp.write_text("", encoding="utf-8", newline="\n")
            if new_tmp.read_text(encoding="utf-8") != "":
                raise RuntimeError("新章临时文件读回不一致")
            tmp_files.append((new_tmp, new_final, ""))
        except Exception as e:
            for t, _, _ in tmp_files:
                try: t.unlink()
                except Exception: pass
            raise HTTPException(status_code=500, detail=f"写临时文件失败，未改动任何章节：{e}")

        # 3) 备份原文件（回滚用），然后 os.replace 落位
        # placed 只记录**实际 os.replace 成功**的 final：回滚时只删这些文件。
        # 绝不能遍历 tmp_files 全删——备份改名阶段失败时，尚未改名的原章还在
        # 正常文件名上，会被当成"已落位的新文件"删掉（2026-12-02 失败注入复现：
        # 第 2 次 rename 失败 → 第03章.md 永久丢失）。
        backups: list[tuple[Path, Path]] = []
        placed: list[Path] = []
        try:
            for n in to_shift:
                old = safe_join(root, by_num[n].rel_path)
                if old.is_file():
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
                    bak = old.with_name(f".{old.stem}.{ts}{old.suffix}.ibak")
                    old.rename(bak)
                    backups.append((bak, old))
            for tmp, final, _ in tmp_files:
                os.replace(tmp, final)
                placed.append(final)
        except Exception as e:
            # 回滚顺序：①只删实际落位的新文件 ②删未落位的 tmp ③把 .ibak 还回原名
            for final in placed:
                try:
                    final.unlink()
                except Exception:
                    pass
            for tmp, _, _ in tmp_files:
                try: tmp.unlink()
                except Exception: pass
            for bak, old in backups:
                try: os.replace(bak, old)
                except Exception: pass
            raise HTTPException(status_code=500, detail=f"文件落位失败，已回滚：{e}")

        # 4) DB 单事务更新
        # 关键：直接 n→n+1 会在 UPDATE 过程中与"尚未搬走的 n+1"撞唯一键
        # （SQLAlchemy 不保证 UPDATE 顺序）。分两段：先全部搬到负数占位，再搬到目标值。
        try:
            for n in to_shift:
                by_num[n].number = -(n + 1)          # 负数区间不可能与现有章号冲突
            await session.flush()

            for n in to_shift:
                c = by_num[n]
                c.number = n + 1
                c.rel_path = f"chapters/第{n + 1:02d}章.md"
                c.md5 = _md5(snapshot[n]["text"])
                c.word_count = _count_words(snapshot[n]["text"])
            fresh = Chapter(book_id=book_id, number=target,
                            rel_path=f"chapters/第{target:02d}章.md",
                            title="", md5=_md5(""), word_count=0)
            session.add(fresh)
            await session.commit()
        except Exception as e:
            await session.rollback()
            # 回滚文件：DB 失败时所有 final 都已真正落位，只删 placed 里的
            for final in placed:
                try:
                    if final.is_file(): final.unlink()
                except Exception: pass
            for bak, old in backups:
                try: os.replace(bak, old)
                except Exception: pass
            raise HTTPException(status_code=500, detail=f"DB 更新失败，已回滚文件：{e}")

        # 5) 清理备份（都成功了）
        for bak, _ in backups:
            try: bak.unlink()
            except Exception: pass

        return {"ok": True, "inserted": target, "shifted": len(to_shift),
                "note": "服务端原子插入，原正文全部保留，状态不变"}


@router.get("/{book_id}/chapters/{number}/versions")
async def list_chapter_versions(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出某章的所有历史版本（.bak 自动备份），供用户查看/恢复。"""
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    path = safe_join(Path(book.content_root), ch.rel_path)
    versions = []
    for bak in sorted(path.parent.glob(f"{path.stem}.*{path.suffix}.bak"), reverse=True):
        versions.append({
            "name": bak.name,
            "size": bak.stat().st_size,
            "mtime": datetime.fromtimestamp(bak.stat().st_mtime).isoformat(),
        })
    return {"ok": True, "versions": versions, "current": path.name}


class RestoreVersionIn(BaseModel):
    backup_name: str = Field(..., max_length=200)


@router.post("/{book_id}/chapters/{number}/restore")
async def restore_chapter_version(
    book_id: str,
    number: int,
    body: RestoreVersionIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从某个 .bak 恢复章节正文（恢复前先把当前版本也存成 .bak，不丢当前稿）。"""
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    path = safe_join(Path(book.content_root), ch.rel_path)
    # 防穿越：备份名必须是纯文件名，且匹配本章
    name = body.backup_name
    if "/" in name or "\\" in name or ".." in name or not name.startswith(path.stem + "."):
        raise HTTPException(status_code=400, detail="非法的备份文件名")
    bak = path.parent / name
    if not bak.is_file():
        raise HTTPException(status_code=404, detail="备份不存在")
    # P2-06：空备份直接拒绝，绝不把空正文写进章节
    if bak.stat().st_size == 0:
        raise HTTPException(status_code=400, detail="备份为空，无法恢复")

    text = bak.read_text(encoding="utf-8")
    # 恢复前把当前版本也备份（与 adopt / 保存路径同口径：空文件不备份，
    # 0 字节 .bak 没有信息量）。
    if path.is_file() and path.stat().st_size > 0:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        path.with_name(f"{path.stem}.{ts}{path.suffix}.bak").write_bytes(path.read_bytes())
    # 原子替换
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception as e:
        try: tmp.unlink()
        except Exception: pass
        raise HTTPException(status_code=500, detail=f"恢复失败：{e}")
    ch.md5 = _md5(text)
    ch.word_count = _count_words(text)
    await session.commit()
    return {"ok": True, "restored_from": name, "text": text}


@router.get("/{book_id}/chapters/{number}/export")
async def export_chapter_txt(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """导出本章 txt（只返回纯文本，兼容旧调用）。产品界面走 POST 落盘版本。"""
    text, title = await _chapter_export_text(book_id, number, user, session)
    return {
        "ok": True,
        "filename": f"{title}.txt",
        "text": text,
        "word_count": _count_words(text),
    }


@router.post("/{book_id}/chapters/{number}/export")
async def export_chapter_txt_to_disk(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """导出本章 txt **落盘**：写进系统下载目录，返回绝对路径（内测 P1-01）。"""
    text, title = await _chapter_export_text(book_id, number, user, session)
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root) if book.content_root else None
    try:
        target = write_text_file(download_dir(root), f"{title}.txt", text)
    except OSError as e:
        raise HTTPException(500, f"导出失败：{e}")
    return {
        "ok": True,
        "path": str(target),
        "filename": target.name,
        "words": _count_words(text),
        "bytes": len(text.encode("utf-8")),
    }


async def _chapter_export_text(book_id: str, number: int, user: User, session: AsyncSession) -> tuple[str, str]:
    """读章节正文与标题；文件缺失时报 409（不导出空文件冒充成功）。"""
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    path = safe_join(Path(book.content_root), ch.rel_path)
    if not path.is_file():
        raise HTTPException(status_code=409, detail=f"第 {number} 章正文文件缺失，无法导出")
    text = path.read_text(encoding="utf-8", errors="replace")
    from lib.textfmt import titled_chapter_label

    title = titled_chapter_label(number, ch.title)  # 标题已带同号前缀时不重复（P3-05）
    return text, title


@router.get("/{book_id}/chapters/{number}/gate-status")
async def chapter_gate_status(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """章节 AI 检测完成度（口径复用 workbench-legacy /api/gate_status）。

    - 扫 evidence/*第NN章*.json，取每章最新（按 mtime），读 effective_p1 / p2_gate / tot.p0 / verdict / ts
    - percent：有 evidence 记录即视为"已检测"=100，否则 0（章节行显示 ⟳0% / ⟳100%）
    - 查不到不编造：p0/p1/p2=0, verdict="", checked_at=null
    """
    import json

    book = await _own_book(book_id, user, session)
    evd = Path(book.content_root) / "evidence"
    best: dict | None = None
    best_mtime = -1.0
    if evd.is_dir():
        for f in evd.glob(f"*第{number:02d}章*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except (json.JSONDecodeError, UnicodeDecodeError, OSError):
                continue
            mt = f.stat().st_mtime
            if mt > best_mtime:
                best_mtime = mt
                best = d
    if best is None:
        return {
            "ok": True, "chapter": number, "p0": 0, "p1": 0, "p2": 0,
            "verdict": "", "checked_at": None, "percent": 0,
        }
    tot = best.get("tot") or {}
    return {
        "ok": True,
        "chapter": number,
        "p0": int(tot.get("p0") or 0),
        "p1": int(best.get("effective_p1", tot.get("p1") or 0)),
        "p2": int(best.get("p2_gate", tot.get("p2") or 0)),
        "verdict": str(best.get("verdict") or ""),
        "checked_at": best.get("ts"),
        "duration_ms": best.get("duration_ms"),
        "chars": best.get("chars"),
        "low_confidence": bool(best.get("low_confidence")),
        "percent": 100,
    }


class StyleCheckIn(BaseModel):
    """可选传入编辑区未保存的正文；不给则读磁盘文件。"""

    text: str | None = Field(default=None, description="编辑区当前内容（未保存也能查）")


class GateRunIn(BaseModel):
    """体检可带编辑区未保存正文；不给则读磁盘。"""

    text: str | None = Field(default=None, description="编辑区当前内容（未保存也能体检）")


def _read_text_if_file(p: Path) -> str:
    """容错读文本：不存在/读不了都返回空，不抛。"""
    try:
        return p.read_text(encoding="utf-8-sig") if p.is_file() else ""
    except OSError:
        return ""


def _find_task_card(root: Path, number: int) -> tuple[str, str]:
    """找本章任务卡/章纲卡（体检的「爽点落地」判据要用它）。
    返回 (文本, 来源)；找不到返回 ("", "")，正判据会跳过那一条并注明。"""
    cands = [
        root / "outlines" / "02_章纲卡" / f"第{number:02d}章.md",
        root / "outlines" / "02_章纲卡" / f"第{number}章.md",
        root / "chapters" / f"第{number:02d}章" / "任务卡.md",
        root / "chapters" / f"第{number}章" / "任务卡.md",
    ]
    for p in cands:
        t = _read_text_if_file(p).strip()
        if t:
            return t, str(p.relative_to(root)).replace("\\", "/")
    return "", ""


def _style_baseline_text(root: Path) -> tuple[str, str]:
    """文风基准：必须是**真实散文样本**，不能拿指纹 JSON 当文本算指纹。

    实测坑：原实现把 materials/style_fingerprint.json 的 JSON 字符串当 before，
    算出来的基准句长/文白度全是 JSON 结构的统计值，比出来的漂移毫无意义。
    """
    for rel in ("materials/正面样本.md", "bible/style_samples.md", "materials/风格样本.md"):
        p = root / rel
        t = _read_text_if_file(p).strip()
        if len(re.sub(r"\s+", "", t)) >= 200:
            return t, rel
    return "", ""


def _evidence_dir(root: Path) -> Path:
    d = root / "evidence"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_gate_evidence(root: Path, number: int, payload: dict) -> Path:
    """写 evidence（gate-status / gate-history 读的就是这里），读回校验（T3）。

    校验口径：读回来必须是合法 JSON，且 chapter/tot/verdict 与写入一致。
    不做 `读回 == 原 dict` 的全等比较——results 里可能有 tuple，JSON 往返会变 list。
    """
    import json

    d = _evidence_dir(root)
    f = d / f"gate_第{number:02d}章_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    text = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    f.write_text(text, encoding="utf-8", newline="\n")
    back = json.loads(f.read_text(encoding="utf-8-sig"))
    if (back.get("chapter") != payload.get("chapter")
            or back.get("tot") != payload.get("tot")
            or back.get("verdict") != payload.get("verdict")):
        raise HTTPException(500, "体检证据写入后读回不一致")
    return f


@router.post("/{book_id}/chapters/{number}/gate-run")
async def chapter_gate_run(
    book_id: str,
    number: int,
    body: GateRunIn | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """**真跑机检**并落 evidence/*.json（内测 P1-02）。

    原来「体检」只读 evidence 状态，从不执行检查，于是永远「尚未机检」。
    现在调用 gate_service.run_all（正判据 + 文风 + 数字区间），
    把结果按 gate-status 认得的字段（tot/effective_p1/p2_gate/verdict/ts）落盘。
    """
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    root = Path(book.content_root)
    if body is not None and body.text is not None and body.text.strip():
        text, source = body.text, "editor"
    else:
        path = safe_join(root, ch.rel_path)
        if not path.is_file():
            raise HTTPException(409, f"第 {number} 章正文文件缺失（{ch.rel_path}）")
        text, source = path.read_text(encoding="utf-8", errors="replace"), "file"

    if not text.strip():
        return {"ok": False, "available": False, "reason": "本章还没有正文，没什么可检的", "source": source}

    from server.services import gate_service

    cfg = gate_service.gate_config()
    min_chars = int(cfg.get("min_check_chars") or 0)
    low_conf_chars = int(cfg.get("low_confidence_chars") or 0)
    chars = _count_words(text)
    # 内测 P2-12：26 字的章原来也照样出 P2 结论，等于给假结论。
    if min_chars and chars < min_chars:
        return {
            "ok": True,
            "available": False,
            "reason": (
                f"正文只有 {chars} 字，低于体检下限 {min_chars} 字，检不出有效结论。"
                "先把这一章写完整（或换一章有正文的）再体检。"
            ),
            "min_chars": min_chars,
            "chars": chars,
            "source": source,
            "note": "机检不是越短越准：样本不足时段落节奏/章末钩子/文风指纹都没有统计意义。",
        }
    low_confidence = bool(low_conf_chars and chars < low_conf_chars)

    task_card, task_src = _find_task_card(root, number)
    baseline, baseline_src = _style_baseline_text(root)

    r = gate_service.run_all(text=text, task=task_card, book_dir=root, book_slug=book.slug,
                             baseline=baseline, chapter=number)
    # 2026-12-11（bug2）：字数超上限并进体检，标 P1 而不是只记 P2 建议。
    r = gate_service.apply_word_window(r, text)

    # 2026-12-08：统一汇总，不再只读正判据/文风/区间三份输出。
    # 原来番茄必查跑完被丢掉，ai_tone 等新项更是无处分发。
    issues = gate_service.collect_issues(r)
    p0 = sum(1 for i in issues if i["level"] == "P0")
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    sg = r["results"].get("style_guard") or {}
    wr = r["results"].get("word_range") or {}

    if p0:
        verdict, verdict_cn = "p0", "不通过（P0）"
    elif p1:
        verdict, verdict_cn = "p1", "需修（P1）"
    elif p2:
        verdict, verdict_cn = "p2", "有提示（P2）"
    else:
        verdict, verdict_cn = "pass", "通过"

    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    payload = {
        "book": book.slug,
        "chapter": number,
        "ts": ts,
        "verdict": verdict,          # 机器码：pass / p2 / p1 / p0（GateBadge 认这个）
        "verdict_cn": verdict_cn,    # 给人看的
        "tot": {"p0": p0, "p1": p1, "p2": p2},
        "effective_p1": p1,
        "p2_gate": p2,
        "chars": chars,
        "duration_ms": r.get("duration_ms"),   # P2-11：体检耗时，可审计
        "checks": r.get("checks") or {},       # 每项：ok / unavailable / failed / skipped
        "passed": r.get("passed") or [],
        "failed": r.get("failed") or [],
        "low_confidence": low_confidence,      # P2-12：短章结论仅供参考
        "min_chars": min_chars,
        "source": source,
        "task_card": task_src,
        "style_baseline": baseline_src,
        "problems": r.get("problems") or [],
        "results": r.get("results") or {},
        "issues": issues[:60],
        "model": "本机机检（不调模型）",
    }
    try:
        ev = _save_gate_evidence(root, number, payload)
    except OSError as e:
        raise HTTPException(500, f"体检结果写盘失败：{e}")

    return {
        "ok": True,
        "available": True,
        "source": source,
        "verdict": verdict_cn,
        "verdict_code": verdict,
        "p0": p0, "p1": p1, "p2": p2,
        "checked_at": ts,
        "percent": 100,
        "chars": chars,
        "duration_ms": r.get("duration_ms"),
        "checks": r.get("checks") or {},
        "passed": r.get("passed") or [],
        "failed": r.get("failed") or [],
        "low_confidence": low_confidence,
        "min_chars": min_chars,
        "issues": issues[:30],
        "problems": r.get("problems") or [],
        "unavailable": {
            "style": not sg.get("ok"),
            "word_range": (wr.get("status") == "unavailable") if wr.get("ok") else True,
            "task_card": not bool(task_card),
        },
        "style_baseline": baseline_src,
        "task_card": task_src,
        "evidence": str(ev.relative_to(root)).replace("\\", "/"),
        "note": "机器只查硬伤；剧情合理性、人物动机仍需人读。",
    }


@router.post("/{book_id}/chapters/{number}/style-check")
async def chapter_style_check(
    book_id: str,
    number: int,
    body: StyleCheckIn | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """文风检查：本章正文 vs 文风基准样本（engine/gates/style_guard.py 的判据）。

    - 基准来自 materials/style_fingerprint.json + canon/style_bind.json
    - 比四项：中位句长 / 短句占比 / 文白度 / 对白占比，外加视角与 AI 味词
    - 「返稿灌水（字数增加）」不报：基准样本和整章长度本来就不同，那条只在返稿场景有意义
    - 基准缺失 / 闸门不可用 → available=False + 原因，绝不当成「通过」
    """
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    root = Path(book.content_root)
    if body is not None and body.text is not None and body.text.strip():
        text, source = body.text, "editor"
    else:
        path = safe_join(root, ch.rel_path)
        if not path.is_file():
            raise HTTPException(status_code=409, detail=f"第 {number} 章正文文件缺失（{ch.rel_path}）")
        text, source = path.read_text(encoding="utf-8", errors="replace"), "file"

    if not text.strip():
        return {"ok": True, "available": False, "reason": "本章还没有正文", "source": source}

    baseline, baseline_src = _style_baseline_text(root)
    baseline = baseline.strip()
    if not baseline:
        return {
            "ok": True,
            "available": False,
            "reason": (
                "这本书还没有文风基准样本（materials/正面样本.md 或 bible/style_samples.md）。"
                "可以把本章当作你的手感样本建一份基准，之后各章都跟它比。"
            ),
            "can_seed_from_chapter": True,
            "source": source,
            "chars": _count_words(text),
        }

    from server.services import gate_service

    sg = gate_service.run_style_guard(baseline, text)
    if not sg.get("ok"):
        return {"ok": True, "available": False, "reason": str(sg.get("error") or "文风闸门不可用"), "source": source}

    issues_raw, before_fp, after_fp = sg["result"]
    # 和基准样本比长度没意义，只留文风四项 + 视角 + AI 味
    issues = [i for i in issues_raw if "灌水" not in str(i.get("kind", ""))]

    def pick(fp: dict) -> dict:
        """从指纹字典中摘出写作指标字段子集。"""
        return {k: fp.get(k) for k in ("sent_mean", "short_ratio", "wenbai", "dialogue_ratio", "first_person", "ai_words", "cjk", "lines")}

    return {
        "ok": True,
        "available": True,
        "source": source,
        "chars": _count_words(text),
        "pass": not issues,
        "issues": issues,
        "before": pick(before_fp),
        "after": pick(after_fp),
        "thresholds": {"sent_mean": 4.0, "short_ratio": 0.15, "wenbai": 0.06, "dialogue_ratio": 0.18},
        "note": "机器只比文风指纹；剧情合理性、人物动机仍需人读。",
        "baseline": baseline_src,
    }


@router.post("/{book_id}/chapters/{number}/manuscript-debug")
async def chapter_manuscript_debug(
    book_id: str,
    number: int,
    body: StyleCheckIn | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """一致性捉虫（阶段AK · C3）：编辑时给人看的 P2 提示，不阻断、不写盘、不改正文。

    四类：数字自洽 / 钱流权责对齐 / 专名归属 / 整句重复。
    可带编辑区未保存正文（body.text）；不给则读磁盘。零 token、本地纯函数。
    """
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    root = Path(book.content_root)
    if body is not None and body.text is not None and body.text.strip():
        text, source = body.text, "editor"
    else:
        path = safe_join(root, ch.rel_path)
        if not path.is_file():
            raise HTTPException(409, f"第 {number} 章正文文件缺失（{ch.rel_path}）")
        text, source = path.read_text(encoding="utf-8", errors="replace"), "file"

    if not text.strip():
        return {"ok": True, "available": False, "reason": "本章还没有正文", "source": source,
                "result": [], "issues": [], "counts": {}, "checks": {}}

    from server.services import manuscript_debug_service as md_svc

    out = md_svc.run_manuscript_debug(text)
    out.update({"chapter": number, "source": source})
    return out


@router.post("/{book_id}/chapters/{number}/manuscript-annotations")
async def chapter_manuscript_annotations(
    book_id: str,
    number: int,
    body: StyleCheckIn | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """P2 旁注定位（阶段AU · C3）：AK 六类 + AO 跨场账本 → 正文区间旁注。

    只读纯函数：不写盘、不改正文、不阻断采纳。可带编辑区未保存正文（body.text）。
    """
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    root = Path(book.content_root)
    if body is not None and body.text is not None and body.text.strip():
        text, source = body.text, "editor"
    else:
        path = safe_join(root, ch.rel_path)
        if not path.is_file():
            raise HTTPException(409, f"第 {number} 章正文文件缺失（{ch.rel_path}）")
        text, source = path.read_text(encoding="utf-8", errors="replace"), "file"

    from server.services.manuscript_annotations import run_annotations

    card_text = ""
    try:
        card_text = _find_task_card(root, number)[0] or ""
    except Exception:  # noqa: BLE001 — 没有章纲卡不影响旁注
        card_text = ""

    prev_text = ""
    try:
        if number > 1:
            from server.services.cross_chapter_repeat import load_prev_chapter_text

            prev_text = load_prev_chapter_text(root, number)
    except Exception:  # noqa: BLE001 — 上一章读不到不影响 AK/AO 旁注
        prev_text = ""

    out = run_annotations(text, card_text=card_text, chapter_number=number, prev_text=prev_text)
    out.update({"chapter": number, "source": source, "chars": len(text)})
    return out


@router.post("/{book_id}/chapters/{number}/style-baseline")
async def create_style_baseline(
    book_id: str,
    number: int,
    body: StyleCheckIn | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """**用本章建文风基准**（内测 P2-01：原来只报「检不了」却没有下一步）。

    - 把本章正文写成 materials/正面样本.md（先备份旧文件）
    - 同时用 engine/gates/style_guard.py 的 fingerprint() 生成
      materials/style_fingerprint.json（与真源同结构的核心指标）
    - 读回校验；返回指纹，用户能立刻看到「基准是什么手感」
    """
    import json

    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    root = Path(book.content_root)
    if body is not None and body.text is not None and body.text.strip():
        text, source = body.text, "editor"
    else:
        path = safe_join(root, ch.rel_path)
        if not path.is_file():
            raise HTTPException(409, f"第 {number} 章正文文件缺失（{ch.rel_path}）")
        text, source = path.read_text(encoding="utf-8", errors="replace"), "file"

    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    if cjk < 300:
        raise HTTPException(
            400,
            f"本章只有 {cjk} 个汉字。文风基准至少要 300 字才比得准，"
            "先多写一点（或挑一章写足的）再建。",
        )

    from server.services import gate_service

    m = gate_service._load("gates.style_guard")  # noqa: SLF001 - 同模块内复用判据
    if isinstance(m, dict):
        raise HTTPException(500, f"文风闸门不可用：{m['__error__']}")
    fp = m.fingerprint(text)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    sample = root / "materials" / "正面样本.md"
    sample.parent.mkdir(parents=True, exist_ok=True)
    if sample.is_file() and sample.stat().st_size > 0:
        sample.with_name(f"{sample.stem}.{ts}{sample.suffix}.bak").write_bytes(sample.read_bytes())
    body_md = (
        f"# 正面样本（文风基准）\n\n"
        f"> 来源：第 {number} 章（{'编辑区' if source == 'editor' else '磁盘正文'}），{cjk} 汉字。\n"
        f"> 由「文风检查 → 用本章建基准」生成，可人工删改；改完下次检查即按新样本比。\n\n"
        f"---\n\n{text.strip()}\n"
    )
    sample.write_text(body_md, encoding="utf-8", newline="\n")
    if sample.read_text(encoding="utf-8") != body_md:
        raise HTTPException(500, "正面样本写入后读回不一致")

    fp_path = root / "materials" / "style_fingerprint.json"
    fp_payload = {
        "source_chapter": number,
        "total_chars": cjk,
        "sentence": {"mean": fp["sent_mean"], "short_ratio_under12": fp["short_ratio"]},
        "dialogue": {"ratio": fp["dialogue_ratio"]},
        "wenbai": {"ratio": fp["wenbai"]},
        "first_person": fp["first_person"],
        "ai_words": fp["ai_words"],
        "note": "由「用本章建基准」生成；本文件即权威，可人工覆写数值。",
        "ts": ts,
    }
    fp_path.write_text(json.dumps(fp_payload, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    if json.loads(fp_path.read_text(encoding="utf-8-sig")) != fp_payload:
        raise HTTPException(500, "指纹写入后读回不一致")

    return {
        "ok": True,
        "source": source,
        "chars": cjk,
        "sample": str(sample.relative_to(root)).replace("\\", "/"),
        "fingerprint": fp,
        "note": "基准已建。以后点「文风检查」就按这份手感比；不满意可以再挑一章重建。",
    }


@router.get("/{book_id}/chapters/{number}/gate-history")
async def chapter_gate_history(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """AI 检测历史：把 evidence/*第NN章*.json 全列出来（gate-status 只取最新，这里要全量）。

    只读磁盘上真实存在的记录，没有就返回空列表 —— 不编造"上次检测通过"。
    """
    import json

    book = await _own_book(book_id, user, session)
    evd = Path(book.content_root) / "evidence"
    rows: list[dict] = []
    if evd.is_dir():
        for f in evd.glob(f"*第{number:02d}章*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except (json.JSONDecodeError, UnicodeDecodeError, OSError):
                rows.append({"file": f.name, "error": "文件读不了或不是合法 JSON"})
                continue
            tot = d.get("tot") or {}
            rows.append(
                {
                    "file": f.name,
                    "mtime": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
                    "ts": d.get("ts"),
                    "verdict": d.get("verdict") or "",
                    "p0": int(tot.get("p0") or 0),
                    "p1": int(d.get("effective_p1", tot.get("p1") or 0)),
                    "p2": int(d.get("p2_gate", tot.get("p2") or 0)),
                    "chars": d.get("chars"),
                    "duration_ms": d.get("duration_ms"),
                    "low_confidence": bool(d.get("low_confidence")),
                    "checks": d.get("checks") or {},
                    "model": d.get("model") or "",
                }
            )
    rows.sort(key=lambda r: r.get("mtime") or "", reverse=True)
    return {"ok": True, "chapter": number, "count": len(rows), "records": rows}
