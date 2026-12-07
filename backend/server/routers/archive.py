"""档案 API：章节档案 / 角色档案（装配 canon 真源，不新造数据）"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Book, User
from server.auth import get_current_user

router = APIRouter()


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


@router.get("/{book_id}/archive/chapter/{number}")
async def chapter_archive(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """章节档案（旧稿「第1章·档案」那种：梗概/变化/状态/关系/位置/时间/伏笔）。"""
    from server.services.archive_service import build_chapter_archive

    book = await _own_book(book_id, user, session)
    return build_chapter_archive(Path(book.content_root), number)


@router.post("/{book_id}/archive/rebuild")
async def rebuild_archive(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """整理全书档案：确定性提取正文 → 写 canon 五类档案（可重复刷新）。"""
    from server.services.archive_build_service import build_archive
    from server.services.canon_sync import sync_assets

    book = await _own_book(book_id, user, session)
    result = build_archive(Path(book.content_root))
    # 档案文件变了，DB 索引必须同步；否则用户点“整理全书档案”后
    # 设定视图的伏笔卡仍是旧状态（第五轮 A-3 的 UI 侧根因）。
    try:
        sync = await sync_assets(session, book)
        result["assets_synced"] = sync
    except Exception as e:
        result["assets_synced"] = {"ok": False, "error": str(e)[:200]}
    return result


@router.get("/{book_id}/archive/whole")
async def whole_archive(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """全书档案（旧稿目录工具行「全书档案」：现状/随章变化/数值 3 tab）。"""
    from server.services.archive_service import build_whole_archive

    book = await _own_book(book_id, user, session)
    return build_whole_archive(Path(book.content_root))


@router.get("/{book_id}/archive/character/{name}")
async def character_archive(
    book_id: str,
    name: str,
    upto_chapter: int | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """角色档案（旧稿「孙茂·档案」那种：状态/变化/关系）。"""
    from server.services.archive_service import build_character_archive

    book = await _own_book(book_id, user, session)
    r = build_character_archive(Path(book.content_root), name, upto_chapter)
    if r.get("empty"):
        raise HTTPException(status_code=404, detail=f"没有「{name}」的档案数据")
    return r
