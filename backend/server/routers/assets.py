"""资产：设定 / 角色 / 悬念（文件真源 + 索引）。

对应旧稿的设定体系（9大类 + 子类），kind 存大类，extra 可存子类。
C89 的 hidden_from_ai / reveal_volume 直接进模型。
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Asset, AssetRelation, Book, User
from lib.timefmt import iso_utc
from lib.path_safety import safe_join
from server.auth import get_current_user

router = APIRouter()

KINDS = {"setting", "character", "suspense", "outline", "item", "place", "org", "event", "concept"}

# 悬念卡命名 `伏笔：F<数字>`（兼容半角冒号/空格）。只对这类条目按编号自然升序，
# 其它 kind 与非 F 条目排序不变（P2-05）。
_FORESHADOW_NAME_RE = re.compile(r"^伏笔[：:]\s*F(\d+)\b")


def _suspense_f_key(name: str) -> int | None:
    m = _FORESHADOW_NAME_RE.match(name or "")
    return int(m.group(1)) if m else None


class AssetIn(BaseModel):
    kind: str = Field(max_length=32)
    name: str = Field(min_length=1, max_length=200)
    summary: str = ""
    text: str = ""
    hidden_from_ai: bool = False
    reveal_volume: int = 0
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    attributes: list[dict] = Field(default_factory=list)


class AssetPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    summary: str | None = None
    text: str | None = None
    hidden_from_ai: bool | None = None
    reveal_volume: int | None = None
    aliases: list[str] | None = None
    tags: list[str] | None = None
    attributes: list[dict] | None = None


class RelationIn(BaseModel):
    from_id: str = Field(min_length=1, max_length=32)
    to_id: str = Field(min_length=1, max_length=32)
    label: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=500)
    symmetric: bool = False


def _loads_list(raw: str | None) -> list:
    """JSON 列容错解析：老数据/手改坏了都退化成空列表，不让列表接口 500。"""
    if not raw:
        return []
    try:
        v = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return v if isinstance(v, list) else []


def _asset_dict(a: Asset) -> dict:
    return {
        "id": a.id,
        "kind": a.kind,
        "name": a.name,
        "rel_path": a.rel_path,
        "summary": a.summary,
        "hidden_from_ai": a.hidden_from_ai,
        "reveal_volume": a.reveal_volume,
        "aliases": _loads_list(getattr(a, "aliases", "[]")),
        "tags": _loads_list(getattr(a, "tags", "[]")),
        "attributes": _loads_list(getattr(a, "attributes", "[]")),
        "updated_at": iso_utc(a.updated_at),
    }


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


@router.get("/{book_id}/assets")
async def list_assets(
    book_id: str,
    kind: str | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    book = await _own_book(book_id, user, session)
    total = (
        await session.execute(select(func.count()).select_from(Asset).where(Asset.book_id == book_id))
    ).scalar_one()
    # 兼容旧书/一键开书漏同步：DB 索引为空但 canon 有真源时，首次读列表自动补索引。
    # 只补空库，不覆盖已有资产；sync_assets 本身幂等且只读 canon。
    if total == 0:
        try:
            from server.services.canon_sync import collect_from_canon, sync_assets

            if collect_from_canon(Path(book.content_root)):
                await sync_assets(session, book)
        except Exception:
            pass
    stmt = select(Asset).where(Asset.book_id == book_id)
    if kind:
        stmt = stmt.where(Asset.kind == kind)
    rows = list((await session.execute(stmt.order_by(Asset.updated_at.desc()))).scalars().all())
    # P2-05：悬念卡按 F 编号自然升序（F1→Fn）；非 F 条目保持原相对顺序排后；
    # 其它 kind 完全不动。DB 层仍按 updated_at.desc，这里只做稳定重排。
    f_rows = [a for a in rows if a.kind == "suspense" and _suspense_f_key(a.name) is not None]
    other_rows = [a for a in rows if not (a.kind == "suspense" and _suspense_f_key(a.name) is not None)]
    f_rows.sort(key=lambda a: _suspense_f_key(a.name))
    rows = f_rows + other_rows
    # 分类计数（对齐旧稿"设定 N · 角色 N · 悬念 N"）
    counts: dict[str, int] = {}
    for a in rows:
        counts[a.kind] = counts.get(a.kind, 0) + 1
    return {"ok": True, "assets": [_asset_dict(a) for a in rows], "counts": counts}


@router.post("/{book_id}/assets")
async def create_asset(
    book_id: str,
    body: AssetIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    book = await _own_book(book_id, user, session)
    if body.kind not in KINDS:
        raise HTTPException(status_code=400, detail=f"未知资产类型：{body.kind}")
    # 审查 P3（#15）：纯空格能建成功，但列表里看不见名字，等于脏数据
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="名称不能为空（也不能只输入空格）")

    safe_name = "".join(c for c in body.name.strip() if c.isalnum() or c in "-_\u4e00-\u9fff")[:60] or "asset"
    rel = f"canon/{body.kind}/{safe_name}.md"
    path = safe_join(Path(book.content_root), rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = body.text or f"# {body.name}\n\n{body.summary}\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")

    asset = Asset(
        book_id=book_id,
        kind=body.kind,
        name=body.name,
        rel_path=rel,
        summary=body.summary,
        hidden_from_ai=body.hidden_from_ai,
        reveal_volume=body.reveal_volume,
        aliases=json.dumps([s for s in body.aliases if s.strip()], ensure_ascii=False),
        tags=json.dumps([s for s in body.tags if s.strip()], ensure_ascii=False),
        attributes=json.dumps(
            [{"k": str(x.get("k", "")), "v": str(x.get("v", ""))} for x in body.attributes if str(x.get("k", "")).strip()],
            ensure_ascii=False,
        ),
    )
    session.add(asset)
    await session.commit()
    await session.refresh(asset)
    return {"ok": True, "asset": _asset_dict(asset)}


# ============ canon 同步（把 canon/*.json 真源索引进 DB） ============


@router.post("/{book_id}/assets/sync-canon")
async def sync_from_canon(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """扫描 canon/*.json 把资产索引进库（幂等）。

    只读 canon 真源、只写 DB 索引，绝不反向改写 canon 文件。
    """
    from server.services.canon_sync import sync_assets

    book = await _own_book(book_id, user, session)
    return await sync_assets(session, book)


@router.get("/{book_id}/assets/canon-preview")
async def preview_canon(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """预览 canon 里有什么可导入的（不写库），用于同步前确认。"""
    from server.services.canon_sync import collect_from_canon

    book = await _own_book(book_id, user, session)
    rows = collect_from_canon(Path(book.content_root))
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    sample = [{"kind": r["kind"], "name": r["name"], "summary": r["summary"][:120]} for r in rows[:8]]
    return {"ok": True, "total": len(rows), "counts": counts, "sample": sample}


@router.get("/{book_id}/assets/{asset_id}")
async def read_asset(
    book_id: str,
    asset_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读资产正文。

    **只对「专属文件」返回全文**（canon/<kind>/<name>.md 这类每资产一文件）。
    共享的 canon 数据文件（characters.json / foreshadow.json …）一个文件装几十条，
    当正文返回会把整份 JSON 塞进编辑器，一旦保存就毁掉整份 canon —— 必须拦住。
    """
    book = await _own_book(book_id, user, session)
    a = (await session.execute(select(Asset).where(Asset.id == asset_id, Asset.book_id == book_id))).scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="资产不存在")

    text = ""
    full_text = ""
    focus_label = ""
    own_file = _is_own_file(a.rel_path)
    if own_file and a.rel_path:
        p = safe_join(Path(book.content_root), a.rel_path)
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
    # 0→1 会话写出的三本分类 md：一张卡对应共享文件里的一段。
    # 默认只返回该卡对应的 `##` 段 / `- F` 行（P2-2），同时保留全文供“查看全文”切换。
    show_full_text = (a.rel_path or "").replace("\\", "/") in SHARED_CANON_MD
    if show_full_text:
        p = safe_join(Path(book.content_root), a.rel_path)
        if p.is_file():
            full_text = p.read_text(encoding="utf-8", errors="replace")
            text, focus_label = _shared_md_excerpt(full_text, a.rel_path or "", a.name)
            if not text:
                text = full_text
    return {
        "ok": True,
        "asset": _asset_dict(a),
        "text": text,
        "full_text": full_text,
        "focus": focus_label,
        "is_own_file": own_file,
        "show_full_text": show_full_text,
        "readonly": not own_file,
        "note": "" if own_file else (
            (f"来源：{a.rel_path}（共享文件，正文只读）"
             + (f" · 已定位到 {focus_label}" if focus_label else ""))
            if show_full_text
            else "该资产来自共享 canon 数据文件，正文只读（改简述即可）"
        ),
    }


# 每资产一个文件的目录前缀（只有这些才允许当正文读写）
OWN_FILE_PREFIXES = ("canon/setting/", "canon/character/", "canon/suspense/", "canon/place/",
                     "canon/item/", "canon/concept/", "canon/knowledge/")

# 分类级共享 md：索引卡可点开看全文，但正文只读，避免一张卡改坏整份分类文件
SHARED_CANON_MD = {"canon/设定.md", "canon/角色.md", "canon/伏笔.md"}

_SHARED_PREFIX = {"canon/设定.md": "设定：", "canon/角色.md": "角色：", "canon/伏笔.md": "伏笔："}


def _shared_md_excerpt(text: str, rel: str, asset_name: str) -> tuple[str, str]:
    """从共享 md 里取当前卡片对应的段/行，避免点“世界观”也从头读整份文件。

    返回 (excerpt, focus_label)。找不到结构时返回 ("", "")，调用方回退全文。
    设定/角色按 `## 标题` 段；伏笔按 `- F3 ...` 行（到下一条 F 行为止）。
    """
    rel = (rel or "").replace("\\", "/")
    prefix = _SHARED_PREFIX.get(rel)
    if not prefix:
        return "", ""
    key = (asset_name or "").strip()
    if key.startswith(prefix):
        key = key[len(prefix):].strip()
    if not key:
        return "", ""
    lines = text.splitlines()
    if rel == "canon/伏笔.md":
        fid = key.upper()
        start = -1
        for i, line in enumerate(lines):
            if re.match(rf"^\s*[-*]\s*{re.escape(fid)}\b", line, flags=re.I):
                start = i
                break
        if start < 0:
            return "", ""
        end = len(lines)
        for j in range(start + 1, len(lines)):
            if re.match(r"^\s*[-*]\s*F\d+\b", lines[j], flags=re.I) or re.match(r"^##\s+", lines[j]):
                end = j
                break
        return "\n".join(lines[start:end]).strip(), f"{fid} 行"

    start = -1
    for i, line in enumerate(lines):
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if not m:
            continue
        title = re.sub(r"（[^）]*）$", "", m.group(1).strip())
        if title == key:
            start = i
            break
    if start < 0:
        return "", ""
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(r"^##\s+", lines[j]):
            end = j
            break
    return "\n".join(lines[start:end]).strip(), f"## {key}"


def _is_own_file(rel: str | None) -> bool:
    """rel_path 是否指向「每资产一个文件」（可安全读写正文）。"""
    if not rel:
        return False
    r = rel.replace("\\", "/")
    return any(r.startswith(p) for p in OWN_FILE_PREFIXES)


@router.patch("/{book_id}/assets/{asset_id}")
async def update_asset(
    book_id: str,
    asset_id: str,
    body: AssetPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    book = await _own_book(book_id, user, session)
    a = (await session.execute(select(Asset).where(Asset.id == asset_id, Asset.book_id == book_id))).scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="资产不存在")

    if body.name is not None:
        a.name = body.name
    if body.summary is not None:
        a.summary = body.summary
    if body.hidden_from_ai is not None:
        a.hidden_from_ai = body.hidden_from_ai
    if body.reveal_volume is not None:
        a.reveal_volume = body.reveal_volume
    if body.aliases is not None:
        a.aliases = json.dumps([s for s in body.aliases if s.strip()], ensure_ascii=False)
    if body.tags is not None:
        a.tags = json.dumps([s for s in body.tags if s.strip()], ensure_ascii=False)
    if body.attributes is not None:
        a.attributes = json.dumps(
            [{"k": str(x.get("k", "")), "v": str(x.get("v", ""))} for x in body.attributes if str(x.get("k", "")).strip()],
            ensure_ascii=False,
        )
    # 只有「专属文件」才允许写正文；共享 canon 文件绝不覆写（否则毁整份数据）
    if body.text is not None and _is_own_file(a.rel_path):
        p = safe_join(Path(book.content_root), a.rel_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body.text, encoding="utf-8", newline="\n")
        if p.read_text(encoding="utf-8") != body.text:  # T3
            raise HTTPException(status_code=500, detail="写入后读回不一致")

    await session.commit()
    await session.refresh(a)
    return {"ok": True, "asset": _asset_dict(a)}

# ============ 关系（对应旧稿设定卡的「关系」tab） ============


@router.get("/{book_id}/assets/{asset_id}/relations")
async def list_relations(
    book_id: str,
    asset_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """某资产的出入关系边（双向都返回）。"""
    await _own_book(book_id, user, session)
    a = (
        await session.execute(select(Asset).where(Asset.id == asset_id, Asset.book_id == book_id))
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="资产不存在")

    edges = (
        await session.execute(
            select(AssetRelation).where(
                AssetRelation.book_id == book_id,
                (AssetRelation.from_id == asset_id) | (AssetRelation.to_id == asset_id),
            )
        )
    ).scalars().all()

    # 补上对端名字，前端好显示
    other_ids = {e.to_id if e.from_id == asset_id else e.from_id for e in edges}
    names: dict[str, str] = {}
    if other_ids:
        rows = (
            await session.execute(select(Asset.id, Asset.name).where(Asset.id.in_(other_ids)))
        ).all()
        names = {r[0]: r[1] for r in rows}

    out = []
    for e in edges:
        outbound = e.from_id == asset_id
        other = e.to_id if outbound else e.from_id
        out.append(
            {
                "id": e.id,
                "direction": "out" if outbound else "in",
                "label": e.label,
                "note": e.note,
                "symmetric": e.symmetric,
                "other_id": other,
                "other_name": names.get(other, "(已删除)"),
            }
        )
    return {"ok": True, "relations": out}


@router.post("/{book_id}/assets/{asset_id}/relations")
async def create_relation(
    book_id: str,
    asset_id: str,
    body: RelationIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _own_book(book_id, user, session)
    # 两端都必须属于本书
    ids = [asset_id, body.to_id]
    found = (
        await session.execute(select(Asset.id).where(Asset.id.in_(ids), Asset.book_id == book_id))
    ).scalars().all()
    if set(found) != set(ids):
        raise HTTPException(status_code=400, detail="关系端点不存在或不属于本书")
    if body.from_id and body.from_id != asset_id:
        raise HTTPException(status_code=400, detail="from_id 必须与路径一致")

    exists = (
        await session.execute(
            select(AssetRelation).where(
                AssetRelation.book_id == book_id,
                AssetRelation.from_id == asset_id,
                AssetRelation.to_id == body.to_id,
                AssetRelation.label == body.label,
            )
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=400, detail="该关系已存在")

    edge = AssetRelation(
        book_id=book_id,
        from_id=asset_id,
        to_id=body.to_id,
        label=body.label,
        note=body.note,
        symmetric=body.symmetric,
    )
    session.add(edge)
    await session.commit()
    await session.refresh(edge)
    return {"ok": True, "relation": {"id": edge.id, "label": edge.label, "to_id": edge.to_id}}


@router.delete("/{book_id}/assets/{asset_id}/relations/{relation_id}")
async def delete_relation(
    book_id: str,
    asset_id: str,
    relation_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _own_book(book_id, user, session)
    e = (
        await session.execute(
            select(AssetRelation).where(AssetRelation.id == relation_id, AssetRelation.book_id == book_id)
        )
    ).scalar_one_or_none()
    if e is None:
        raise HTTPException(status_code=404, detail="关系不存在")
    if asset_id not in (e.from_id, e.to_id):
        raise HTTPException(status_code=400, detail="该关系不属于此资产")
    await session.delete(e)
    await session.commit()
    return {"ok": True}


@router.delete("/{book_id}/assets/{asset_id}")
async def delete_asset(
    book_id: str,
    asset_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除资产：DB 记录删除，文件移到 _trash（可恢复）。"""
    book = await _own_book(book_id, user, session)
    a = (
        await session.execute(select(Asset).where(Asset.id == asset_id, Asset.book_id == book_id))
    ).scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="资产不存在")

    # 连带清理关系边
    await session.execute(
        AssetRelation.__table__.delete().where(
            AssetRelation.book_id == book_id,
            (AssetRelation.from_id == asset_id) | (AssetRelation.to_id == asset_id),
        )
    )

    trashed = ""
    if a.rel_path:
        from datetime import datetime
        import shutil

        src = safe_join(Path(book.content_root), a.rel_path)
        if src.is_file():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            dst = Path(book.content_root) / "_trash" / f"{src.name}.{ts}.bak"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            trashed = dst.relative_to(Path(book.content_root)).as_posix()

    await session.delete(a)
    await session.commit()
    return {"ok": True, "trashed_to": trashed}

# ============ 关系自动识别（LLM 抽取 + 机器校验） ============


class ExtractIn(BaseModel):
    chapter_limit: int = Field(default=6, ge=1, le=30)
    dry_run: bool = True  # 默认只预览，不落库（LLM 抽取不稳定，需人工确认）
    max_chars: int = Field(default=6000, ge=1000, le=20000)
    accept: list[dict] | None = Field(
        default=None,
        description="人工确认要落库的条目（dry_run 返回的 relations 子集）；给了它就忽略重新抽取",
    )


class AssetExtractIn(BaseModel):
    """本章设定候选：默认只预览，accept 才写文件/DB。"""

    chapter: int | None = Field(default=None, ge=1, le=9999)
    max_chars: int = Field(default=12000, ge=1000, le=30000)
    dry_run: bool = True
    accept: list[dict] | None = Field(
        default=None,
        description="人工勾选要入库的候选（dry_run 返回的 candidates 子集）",
    )


@router.post("/{book_id}/relations/extract")
async def extract_relations(
    book_id: str,
    body: ExtractIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从正文自动抽取人物关系（LLM 抽 + 机器归一/验证据/去重）。

    dry_run=true 只返回候选，不写库（供人工复核后再落库）。
    """
    from server.services import llm_service, relation_extract as R

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    canon = root / "canon"

    alias = R.build_alias_map(canon)
    if not alias:
        raise HTTPException(status_code=400, detail="canon 里没有人物别名表，先同步 canon 资产")

    # 人工确认路径：直接落库 body.accept，不再重新抽取（LLM 抽取不稳定，需人眼把关）
    if body.accept:
        texts = R.collect_chapter_texts(root / "chapters", limit=body.chapter_limit, max_chars=body.max_chars)
        src_map = {t["chapter"]: t["text"] for t in texts}
        valid, rejected = R.validate_and_normalize(body.accept, alias, src_map)
        rows = (
            await session.execute(select(Asset.id, Asset.name).where(Asset.book_id == book_id))
        ).all()
        name2id = {nm: aid for aid, nm in rows}
        id2name = {aid: nm for aid, nm in rows}
        from server.services.relation_extract import label_group

        existing_rows = (
            await session.execute(select(AssetRelation).where(AssetRelation.book_id == book_id))
        ).scalars().all()
        existing_keys: set[tuple[str, str, str]] = set()
        for e in existing_rows:
            na, nb = id2name.get(e.from_id, ""), id2name.get(e.to_id, "")
            if na and nb:
                lo, hi = (na, nb) if na <= nb else (nb, na)
                existing_keys.add((lo, hi, label_group(e.label)))

        created = skipped = 0
        for rel in valid:
            fid = name2id.get(rel["from"])
            tid_ = name2id.get(rel["to"])
            if not fid or not tid_:
                skipped += 1
                continue
            na, nb = rel["from"], rel["to"]
            lo, hi = (na, nb) if na <= nb else (nb, na)
            gkey = (lo, hi, label_group(rel["label"]))
            if gkey in existing_keys:
                skipped += 1
                continue
            session.add(
                AssetRelation(
                    book_id=book_id,
                    from_id=fid,
                    to_id=tid_,
                    label=rel["label"],
                    note=f"[confirmed] 第{rel['chapter']}章：{rel['evidence']}"[:480],
                    symmetric=rel["symmetric"],
                )
            )
            existing_keys.add(gkey)
            created += 1
        await session.commit()
        return {
            "ok": True,
            "mode": "accept",
            "valid_count": len(valid),
            "rejected_count": len(rejected),
            "rejected": rejected,
            "created": created,
            "skipped": skipped,
        }

    texts = R.collect_chapter_texts(root / "chapters", limit=body.chapter_limit, max_chars=body.max_chars)
    if not texts:
        raise HTTPException(status_code=400, detail="没有正文可抽")

    names = sorted(set(alias.values()))
    char_list = "\n".join(f"- {n}" + (f"（别名：{'、'.join(a for a, v in alias.items() if v == n and a != n)}）" if any(a != n and v == n for a, v in alias.items()) else "") for n in names)
    chapter_block = "\n\n".join(f"【第{t['chapter']}章】\n{t['text']}" for t in texts)

    from server.prompting.registry import get_prompt

    prompt = get_prompt("relation_extract").render(characters=char_list, chapter_texts=chapter_block)
    # 豆包审查 ④：这里原来没 set_user_context / 没解析用户模型与温度
    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book.id)
    r_model = await llm_service.resolve_model_for_role(user.id, "researcher")
    # researcher 没单独配模型时，复用 assistant 的可用通道；否则会掉进
    # Agnes/AMD 的默认 API 链，交付机上经常既没网也没 AMD 模型，功能直接不可用。
    if not r_model:
        r_model = await llm_service.resolve_model_for_role(user.id, "assistant")
    r_temp = await llm_service.resolve_temperature_for_role(user.id, "researcher")
    # _chat 是同步 requests，直接放在 async 路由里会卡住整个事件循环（连 /api/health 都超时）。
    r = await asyncio.to_thread(
        llm_service._chat,
        "researcher",
        [{"role": "user", "content": prompt}],
        max_tokens=4000,
        timeout=240,
        model=r_model,
        temperature=r_temp,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=f"LLM 抽取失败：{r.get('error')}")

    raw_parsed = llm_service.parse_json_loose(r.get("text") or "")
    src_map = {t["chapter"]: t["text"] for t in texts}
    valid, rejected = R.validate_and_normalize(raw_parsed, alias, src_map)

    created = skipped = 0
    if not body.dry_run and valid:
        # 资产名 -> id
        rows = (
            await session.execute(select(Asset.id, Asset.name).where(Asset.book_id == book_id))
        ).all()
        name2id = {nm: aid for aid, nm in rows}

        # 先取库里已有关系，按 (无向人物对, 关系组) 建索引，防 LLM 换说法重复入库
        from server.services.relation_extract import label_group

        id2name = {aid: nm for aid, nm in rows}
        existing_rows = (
            await session.execute(
                select(AssetRelation).where(AssetRelation.book_id == book_id)
            )
        ).scalars().all()
        existing_keys: set[tuple[str, str, str]] = set()
        for e in existing_rows:
            na, nb = id2name.get(e.from_id, ""), id2name.get(e.to_id, "")
            if not na or not nb:
                continue
            lo, hi = (na, nb) if na <= nb else (nb, na)
            existing_keys.add((lo, hi, label_group(e.label)))

        for rel in valid:
            fid = name2id.get(rel["from"])
            tid_ = name2id.get(rel["to"])
            if not fid or not tid_:
                skipped += 1
                continue
            na, nb = rel["from"], rel["to"]
            lo, hi = (na, nb) if na <= nb else (nb, na)
            gkey = (lo, hi, label_group(rel["label"]))
            if gkey in existing_keys:
                skipped += 1
                continue
            session.add(
                AssetRelation(
                    book_id=book_id,
                    from_id=fid,
                    to_id=tid_,
                    label=rel["label"],
                    note=f"[{rel['source']}] 第{rel['chapter']}章：{rel['evidence']}"[:480],
                    symmetric=rel["symmetric"],
                )
            )
            existing_keys.add(gkey)
            created += 1
        await session.commit()

    return {
        "ok": True,
        "dry_run": body.dry_run,
        "model": r.get("model"),
        "degraded": r.get("degraded"),
        "chapters_scanned": [t["chapter"] for t in texts],
        "raw_count": len(raw_parsed) if isinstance(raw_parsed, list) else 0,
        "valid_count": len(valid),
        "rejected_count": len(rejected),
        "rejected": rejected[:20],
        "relations": valid,
        "created": created,
        "skipped": skipped,
    }


# ============ 本章设定候选（7 类；dry-run + 原文证据 + 人勾选入库） ============


@router.post("/{book_id}/assets/extract")
async def extract_assets(
    book_id: str,
    body: AssetExtractIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从本章正文提炼设定候选（角色/地点/物品/组织/事件/概念/悬念）。

    默认 dry_run=true：只返回候选，不写文件、不写 DB。
    传 accept 才入库；每一条都会重新验“证据是本章原文子串”、类型白名单、同名去重。
    """
    from server.services import asset_extract_service as A
    from server.services import llm_service

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    # 统一取章号：确认入库优先用 accept 自带的章号，避免前端漏传
    chapter = int(body.chapter or 0)
    if not chapter and body.accept:
        for it in body.accept:
            try:
                chapter = int(it.get("chapter") or 0)
            except (TypeError, ValueError):
                chapter = 0
            if chapter:
                break
    if not chapter:
        chapter = A.latest_chapter(root)
    if not chapter:
        raise HTTPException(status_code=400, detail="没有正文可提炼：先写至少一章")

    text = A.read_chapter_text(root, chapter)[: body.max_chars]
    if not text.strip():
        raise HTTPException(status_code=404, detail=f"第 {chapter} 章还没有正文")

    rows = (
        await session.execute(select(Asset.kind, Asset.name).where(Asset.book_id == book_id))
    ).all()
    existing = A.existing_keys([(k, n) for k, n in rows])

    # 人工确认路径：不重新调模型，只校验 + 落盘 + 建索引
    if body.accept:
        valid, rejected = A.validate_candidates(body.accept, text, chapter, existing)
        created = 0
        skipped = sum(1 for x in rejected if "已存在" in x)
        created_items: list[dict] = []
        for cand in valid:
            rel, path = A.reserve_asset_path(root, cand["kind"], cand["name"])
            path.parent.mkdir(parents=True, exist_ok=True)
            body_text = A.asset_markdown(cand)
            path.write_text(body_text, encoding="utf-8", newline="\n")
            if path.read_text(encoding="utf-8") != body_text:  # T3：落盘必须读回
                raise HTTPException(status_code=500, detail=f"写入后读回不一致：{rel}")
            session.add(
                Asset(
                    book_id=book_id,
                    kind=cand["kind"],
                    name=cand["name"],
                    rel_path=rel,
                    summary=cand["summary"],
                )
            )
            created += 1
            created_items.append({"kind": cand["kind"], "name": cand["name"], "rel_path": rel})
        await session.commit()
        return {
            "ok": True,
            "mode": "accept",
            "dry_run": False,
            "chapter": chapter,
            "valid_count": len(valid),
            "rejected_count": len(rejected),
            "rejected": rejected[:20],
            "created": created,
            "skipped": skipped,
            "created_items": created_items,
        }

    # dry-run：LLM 出候选，机器先过一遍，不落任何文件
    existing_rows = (
        await session.execute(
            select(Asset).where(Asset.book_id == book_id).order_by(Asset.updated_at.desc())
        )
    ).scalars().all()
    existing_text = "\n".join(
        f"- [{A.KIND_LABELS.get(a.kind, a.kind)}] {a.name}：{str(a.summary or '')[:80]}"
        for a in existing_rows[:80]
    ) or "（无）"

    from server.prompting.registry import get_prompt

    prompt = get_prompt("asset_extract").render(
        chapter_number=str(chapter),
        chapter_text=text,
        existing_assets=existing_text[:4000],
    )
    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book.id)
    r_model = await llm_service.resolve_model_for_role(user.id, "researcher")
    # 同 relation_extract：researcher 未单独配置时复用 assistant 通道，避免掉进不可用的默认链。
    if not r_model:
        r_model = await llm_service.resolve_model_for_role(user.id, "assistant")
    r_temp = await llm_service.resolve_temperature_for_role(user.id, "researcher")
    # 同上：同步 LLM 调用必须挪出事件循环，否则提炼期间整个后端无响应。
    r = await asyncio.to_thread(
        llm_service._chat,
        "researcher",
        [{"role": "user", "content": prompt}],
        max_tokens=5000,
        timeout=240,
        model=r_model,
        temperature=r_temp,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=f"LLM 提炼失败：{r.get('error')}")

    raw_parsed = llm_service.parse_json_loose(r.get("text") or "")
    valid, rejected = A.validate_candidates(raw_parsed, text, chapter, existing)
    return {
        "ok": True,
        "mode": "dry_run",
        "dry_run": True,
        "chapter": chapter,
        "model": r.get("model"),
        "degraded": r.get("degraded"),
        "raw_count": len(raw_parsed) if isinstance(raw_parsed, list) else 0,
        "valid_count": len(valid),
        "rejected_count": len(rejected),
        "rejected": rejected[:20],
        "candidates": valid,
        "created": 0,
        "skipped": 0,
    }
