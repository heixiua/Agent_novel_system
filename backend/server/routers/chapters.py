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
from lib.models import Book, Chapter, User
from lib.path_safety import safe_join
from server.auth import get_current_user

router = APIRouter()


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _count_words(text: str) -> int:
    # 中文按字符计（去掉空白），接近现有口径
    return len(re.sub(r"\s+", "", text))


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
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


@router.get("/{book_id}/chapters")
async def list_chapters(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _own_book(book_id, user, session)
    rows = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.number))
    ).scalars().all()
    return {"ok": True, "chapters": [_chapter_dict(c) for c in rows]}


@router.get("/{book_id}/chapters/{number}")
async def read_chapter(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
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
        title=body.title,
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
        # 写前备份（保留可恢复）
        if path.is_file():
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
    """删除章节：正文文件移到 .trash 备份（不直接删），DB 索引移除。

    按 E3 先备份再动：文件改名为 {name}.{ts}.deleted 保留可恢复。
    """
    from datetime import datetime

    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    path = safe_join(Path(book.content_root), ch.rel_path)
    moved = ""
    if path.is_file():
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        trash = path.with_name(f"{path.stem}.{ts}.deleted{path.suffix}")
        path.rename(trash)
        moved = trash.name

    await session.delete(ch)
    await session.commit()
    return {"ok": True, "deleted": number, "backup": moved,
            "note": "正文已改名为 .deleted 保留，可人工恢复"}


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

    text = bak.read_text(encoding="utf-8")
    # 恢复前把当前版本也备份
    if path.is_file():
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
    """导出本章 txt（返回纯文本，由前端触发浏览器下载）。"""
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
    title = ch.title or f"第{number}章"
    return {
        "ok": True,
        "filename": f"{title}.txt",
        "text": text,
        "word_count": _count_words(text),
    }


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
        "percent": 100,
    }


class StyleCheckIn(BaseModel):
    """可选传入编辑区未保存的正文；不给则读磁盘文件。"""

    text: str | None = Field(default=None, description="编辑区当前内容（未保存也能查）")


def _read_text_if_file(p: Path) -> str:
    """容错读文本：不存在/读不了都返回空，不抛。"""
    try:
        return p.read_text(encoding="utf-8-sig") if p.is_file() else ""
    except OSError:
        return ""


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

    baseline = "\n".join(
        x
        for x in (
            _read_text_if_file(root / "materials" / "style_fingerprint.json"),
            _read_text_if_file(root / "canon" / "style_bind.json"),
        )
        if x
    ).strip()
    if not baseline:
        return {
            "ok": True,
            "available": False,
            "reason": "这本书没有文风基准（materials/style_fingerprint.json 与 canon/style_bind.json 都为空），无法对比",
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
                    "model": d.get("model") or "",
                }
            )
    rows.sort(key=lambda r: r.get("mtime") or "", reverse=True)
    return {"ok": True, "chapter": number, "count": len(rows), "records": rows}
