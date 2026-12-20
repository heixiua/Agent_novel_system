"""资产路由子模块：跨章检索（从 assets.py 绞杀榕拆出）。

纯文件扫描，不依赖 DB，也不调用模型；原路径/响应不变，assets.py 门面 re-export。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import User
from server.auth import get_current_user
from server.routers.assets import _own_book

router = APIRouter()

# ============ 跨章检索（2026-12-09 新增，缺口 #16）============
# 对标官方：点开人物能看出现在哪些章节；问「那块玉佩最早在哪一章出现」并给出处。
# 纯文件扫描，不依赖 DB，也不调用模型。

@router.get("/{book_id}/search/entity")
async def search_entity(
    book_id: str,
    q: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """查某个实体（人物/地点/物品/故事线节点）出现在哪些章，带原文摘句。"""
    book = await _own_book(book_id, user, session)
    from server.services.entity_search import find_entity_in_chapters
    return find_entity_in_chapters(Path(book.content_root), q)


@router.get("/{book_id}/search/text")
async def search_text(
    book_id: str,
    q: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """自由文本检索：任意词/句在哪些章哪一段，返回原文摘句（可回溯出处）。"""
    book = await _own_book(book_id, user, session)
    from server.services.entity_search import search_chapters
    return search_chapters(Path(book.content_root), q)