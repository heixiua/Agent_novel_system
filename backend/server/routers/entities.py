"""实体图谱 / 待确认实体人审提升路由（阶段D，2026-12-20）。

新增端点：
- ``POST /api/entities/{id}/promote``        人审后把待确认实体补进正式设定卡（带写前备份+读回）
- ``POST /api/books/{book_id}/entities/{id}/promote`` 同上的显式书作用域版本
- ``GET  /api/books/{book_id}/entity-graph`` 只读图谱数据（meta 五态/nodes/edges/conflicts，不做视图）
- ``GET  /api/books/{book_id}/entities/pending`` 列待确认实体（带稳定 id，供人审选 id）

边界：不自动提升；正式卡只能是用户调 promote 才写；不支持越权（只查当前用户自己的书）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Book, User
from server.auth import get_current_user
from server.services.entity_graph_service import graph_payload
from server.services.entity_promotion import PENDING_REL, promote_entity

entities_router = APIRouter()
book_graph_router = APIRouter()


class PromoteBody(BaseModel):
    """可选请求体：只带 as_name 也行；兼容旧调用传 kind/name/book_id。"""
    as_name: str = Field(default="", max_length=24)
    kind: str = Field(default="", max_length=8)
    name: str = Field(default="", max_length=24)
    book_id: str = Field(default="", max_length=64)


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


def _load_pending(root: Path) -> list[dict[str, Any]]:
    p = root / "canon" / "待确认实体.json"
    if not p.is_file():
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"待确认实体.json 解析失败：{e}") from e
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="待确认实体.json 缺少 items 列表")
    out = []
    for x in items:
        if not isinstance(x, dict):
            continue
        rec = dict(x)
        if not str(rec.get("id") or "").strip():
            rec["id"] = f"{rec.get('kind', '').strip()}:{rec.get('name', '').strip()}"
        out.append(rec)
    return out


def _match_item(items: list[dict[str, Any]], entity_id: str,
                kind_hint: str = "", name_hint: str = "") -> dict[str, Any] | None:
    """按 id / ``类型:名字`` / 裸名字 匹配待确认条目；kind/name hint 优先。"""
    raw = unquote(str(entity_id or "")).strip()
    kh = str(kind_hint or "").strip()
    nh = str(name_hint or "").strip()
    if kh and nh:
        for it in items:
            if str(it.get("kind") or "") == kh and str(it.get("name") or "") == nh:
                return it
    if not raw:
        return None
    for it in items:
        iid = str(it.get("id") or f"{it.get('kind', '')}:{it.get('name', '')}")
        if raw in (iid, f"{it.get('kind', '')}:{it.get('name', '')}", str(it.get("name") or "")):
            return it
    if ":" in raw:
        k, _, n = raw.partition(":")
        for it in items:
            if str(it.get("kind") or "") == k and str(it.get("name") or "") == n:
                return it
    return None


async def _resolve_global(entity_id: str, body: PromoteBody, query_book_id: str,
                          user: User, session: AsyncSession) -> tuple[Book, dict[str, Any]]:
    raw = unquote(str(entity_id or "")).strip()
    if not raw:
        raise HTTPException(status_code=400, detail="实体 id 不能为空")
    book_id = str(body.book_id or query_book_id or "").strip()

    # 兼容「book_id:类型:名字」复合 id
    if not book_id and raw.count(":") >= 2:
        parts = raw.split(":", 2)
        maybe = (await session.execute(
            select(Book).where(Book.id == parts[0])
        )).scalar_one_or_none()
        if maybe is not None and maybe.owner_id == user.id:
            book_id = maybe.id
            raw = f"{parts[1]}:{parts[2]}"

    if book_id:
        book = await _own_book(book_id, user, session)
        items = _load_pending(Path(book.content_root))
        item = _match_item(items, raw, body.kind, body.name)
        if item is None:
            raise HTTPException(status_code=404, detail=f"待确认实体不存在：{raw}")
        return book, item

    # 未指定书：只在当前用户名下书里查；唯一命中才允许（避免跨书误写）
    books = (await session.execute(select(Book).where(Book.owner_id == user.id))).scalars().all()
    hits: list[tuple[Book, dict[str, Any]]] = []
    for b in books:
        try:
            items = _load_pending(Path(b.content_root))
        except HTTPException:
            continue
        item = _match_item(items, raw, body.kind, body.name)
        if item is not None:
            hits.append((b, item))
    if not hits:
        raise HTTPException(status_code=404, detail=f"待确认实体不存在：{raw}")
    if len(hits) > 1:
        raise HTTPException(
            status_code=400,
            detail="多本书存在同名待确认实体，请传 book_id 或走 /api/books/{book_id}/entities/{id}/promote",
        )
    return hits[0]


async def _promote_and_sync(book: Book, item: dict[str, Any], as_name: str,
                            session: AsyncSession) -> dict[str, Any]:
    from server.services.canon_sync import sync_assets

    root = Path(book.content_root)
    res = promote_entity(root, str(item.get("kind") or ""), str(item.get("name") or ""),
                         as_name=(str(as_name or "").strip() or None))
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "提升失败")
    try:
        assets_sync: dict = await sync_assets(session, book)
    except Exception as e:  # noqa: BLE001
        assets_sync = {"ok": False, "error": str(e)[:160]}
    return {
        "ok": True,
        "id": str(item.get("id") or f"{item.get('kind', '')}:{item.get('name', '')}"),
        "kind": res["kind"],
        "name": res["name"],
        "source_name": res.get("source_name"),
        "saved_to": res["saved_to"],
        "pending_to": res["pending_to"],
        "card": res.get("card"),
        "backups": res.get("backups") or [],
        "backup_paths": res.get("backup_paths") or [],
        "assets_sync": assets_sync,
    }


@entities_router.post("/{entity_id}/promote")
async def promote_entity_global(
    entity_id: str,
    body: PromoteBody | None = Body(default=None),
    book_id: str = Query(default="", max_length=64),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """人审后一键补进正式设定（全局 id 入口）。

    id 支持：待确认条目的 ``id``（``类型:名字``）/ URL 编码的 ``类型:名字`` / 裸名字；
    未指定 book_id 时只在当前用户名下书里找唯一命中，多本同名要求显式 book_id。
    """
    b = body or PromoteBody()
    book, item = await _resolve_global(entity_id, b, book_id, user, session)
    return await _promote_and_sync(book, item, b.as_name, session)


@book_graph_router.post("/{book_id}/entities/{entity_id}/promote")
async def promote_entity_in_book(
    book_id: str,
    entity_id: str,
    body: PromoteBody | None = Body(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """显式书作用域的人审提升（路径带 book_id，避免多书同名歧义）。"""
    b = body or PromoteBody()
    book = await _own_book(book_id, user, session)
    items = _load_pending(Path(book.content_root))
    item = _match_item(items, entity_id, b.kind, b.name)
    if item is None:
        raise HTTPException(status_code=404, detail=f"待确认实体不存在：{entity_id}")
    return await _promote_and_sync(book, item, b.as_name, session)


@book_graph_router.get("/{book_id}/entity-graph")
async def get_entity_graph(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """只读实体图谱数据（nodes/edges/conflicts + meta 五态）；不做图谱视图。"""
    book = await _own_book(book_id, user, session)
    res = graph_payload(Path(book.content_root))
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "读取实体图谱失败")
    return res


@book_graph_router.get("/{book_id}/entities/pending")
async def list_pending_entities(
    book_id: str,
    status: str = Query(default="", max_length=16),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列待确认实体（带 id，供人审选定后调 promote）。只读，不建卡。"""
    book = await _own_book(book_id, user, session)
    items = _load_pending(Path(book.content_root))
    if status:
        items = [x for x in items if str(x.get("status") or "待确认") == status]
    return {"ok": True, "total": len(items), "items": items, "rel_path": PENDING_REL,
            "note": "提升接口：POST /api/entities/{id}/promote（写前备份+读回）"}