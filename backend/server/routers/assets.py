"""资产：设定 / 角色 / 悬念（文件真源 + 索引）。

对应旧稿的设定体系（9大类 + 子类），kind 存大类，extra 可存子类。
C89 的 hidden_from_ai / reveal_volume 直接进模型。
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

# 子包目录与本门面文件同名：显式把目录挂成 __path__（不建 __init__.py，避免遮蔽本文件），
# 使 server.routers.assets.search 等子模块可被导入，调用方仍 import 本门面。
__path__ = [str(Path(__file__).resolve().parent / "assets")]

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


class PromoteIn(BaseModel):
    """待确认实体 → 正式卡（人审确认后才调，不自动提升）。"""

    kind: str = Field(min_length=1, max_length=8)
    name: str = Field(min_length=1, max_length=24)
    as_name: str = Field(default="", max_length=24)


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


# 共享 characters.json 里“一个文件装 22 人”：不能把整份 JSON 当正文回给编辑器，
# 但也不能像旧版那样把整张卡做成只读。这里做“只改当前角色、保留其他角色”的定点读写。
CHARACTERS_REL = "canon/characters.json"


def _char_lines(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str):
        return [s.strip(" -*") for s in re.split(r"[\n｜|]", v) if s.strip(" -*")]
    return []


def _find_character(data: dict, name: str) -> dict | None:
    items = data.get("characters") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    key = (name or "").strip()
    for c in items:
        if not isinstance(c, dict):
            continue
        if key and key in {str(c.get("id") or "").strip(), str(c.get("name") or "").strip()}:
            return c
    return None


def _character_md(c: dict) -> str:
    """把 characters.json 的单个角色转成编辑器认识的 Markdown 段。"""
    name = str(c.get("name") or c.get("id") or "")
    role = str(c.get("role") or "")
    brief = str(c.get("description") or c.get("summary") or "")
    appearance = str(c.get("appearance") or "")
    background = str(c.get("background") or "")
    voice = str(c.get("voice") or "")
    syntax_ban = str(c.get("syntax_ban") or "")
    age = str(c.get("age") or "未定")
    gender = str(c.get("gender") or "未定")
    lines = [
        f"# {name}", "",
        "## 角色定位", role, "",
        "## 简要描述", brief, "",
        "## 外貌", appearance, "",
        "## 身世经历", background, "",
    ]
    for label, key in (
        ("性格", "personality"), ("目标", "goals"), ("内在冲突", "inner_conflict"),
        ("隐藏秘密", "secrets"), ("弱点", "weaknesses"),
    ):
        lines += [f"## {label}", *[f"- {x}" for x in _char_lines(c.get(key))], ""]
    lines += [
        "## 说话规则", voice, "",
        "## 禁句", syntax_ban, "",
        "## 核心属性", f"年龄：{age}", f"性别：{gender}", "",
    ]
    return "\n".join(lines).rstrip() + "\n"


def _parse_character_md(text: str) -> dict:
    """解析 CharacterEditor.structuredText()，只依赖 ## 段，容错空段。"""
    def grab(label: str) -> str:
        """从 Markdown 文本截取指定标题小节的正文。"""
        m = re.search(rf"(?m)^##[ \t]*{re.escape(label)}[ \t]*\r?\n([\s\S]*?)(?=\r?\n##[ \t]|\Z)", text or "")
        return m.group(1).strip() if m else ""

    out = {
        "role": grab("角色定位"),
        "description": grab("简要描述"),
        "appearance": grab("外貌"),
        "background": grab("身世经历"),
        "voice": grab("说话规则"),
        "syntax_ban": grab("禁句"),
    }
    for label, key in (
        ("性格", "personality"), ("目标", "goals"), ("内在冲突", "inner_conflict"),
        ("隐藏秘密", "secrets"), ("弱点", "weaknesses"),
    ):
        out[key] = [s.lstrip("-* ").strip() for s in grab(label).splitlines() if s.strip()]
    props = grab("核心属性")
    am = re.search(r"(?m)^年龄[:：]\s*(.+)$", props)
    gm = re.search(r"(?m)^性别[:：]\s*(.+)$", props)
    out["age"] = am.group(1).strip() if am else "未定"
    out["gender"] = gm.group(1).strip() if gm else "未定"
    return out


def _write_json_verified(path: Path, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    if path.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")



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
    """列出书内资产（含分类计数；空库时自动补索引）。"""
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
    """新建资产卡并写入 canon 文件（读回校验），返回资产。"""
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


# ============ 待确认实体 → 正式卡（人审提升，续写流程 P0 收尾） ============


@router.post("/{book_id}/entities/promote")
async def promote_pending_entity(
    book_id: str,
    body: PromoteIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """把 canon/待确认实体.json 里一条（status=待确认）提升为正式卡。

    只在人调本接口时发生：写 characters/locations/items.json（文件即真源），
    待确认条目改「已提升」并记 promoted_to/promoted_at，保留 seen_in 与原引文。
    落盘后再把 canon 重同步进 DB，设定页立刻能看到新卡；同步失败不影响已落盘真源。
    """
    from server.services.canon_sync import sync_assets
    from server.services.entity_promotion import promote_entity

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    safe_join(root, "canon")  # 防穿越：目标文件在服务内部再各自 safe_join

    res = promote_entity(root, body.kind, body.name, as_name=body.as_name or None)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "提升失败")

    try:
        assets_sync: dict = await sync_assets(session, book)
    except Exception as e:  # noqa: BLE001
        assets_sync = {"ok": False, "error": str(e)[:160]}
    return {
        "ok": True,
        "saved_to": res["saved_to"],
        "kind": res["kind"],
        "name": res["name"],
        "pending_to": res["pending_to"],
        "card": res.get("card"),
        "assets_sync": assets_sync,
    }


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
    例外：canon/设定.md / 角色.md / 伏笔.md 是分类级 Markdown，返回当前段/条，
    保存时只替换这一段，其他条目保留。
    """
    book = await _own_book(book_id, user, session)
    a = (await session.execute(select(Asset).where(Asset.id == asset_id, Asset.book_id == book_id))).scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="资产不存在")

    text = ""
    full_text = ""
    focus_label = ""
    excerpt = ""
    rel_norm = (a.rel_path or "").replace("\\", "/")
    # 共享 characters.json：按角色定点读出编辑器结构，不能把整份 JSON 塞进正文，
    # 也不能整张卡只读。写回时只更新当前角色，其他角色原样保留。
    if rel_norm == CHARACTERS_REL:
        try:
            p = safe_join(Path(book.content_root), CHARACTERS_REL)
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"characters.json 读取失败：{e}")
        c = _find_character(data, a.name)
        if c is None:
            raise HTTPException(status_code=404, detail="角色不在 characters.json 中")
        return {
            "ok": True,
            "asset": _asset_dict(a),
            "text": _character_md(c),
            "full_text": "",
            "focus": f"角色：{c.get('name') or a.name}",
            "is_own_file": False,
            "show_full_text": False,
            "readonly": False,
            "note": "来自共享 characters.json；保存只改当前角色，其他角色不动",
        }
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
            excerpt, focus_label = _shared_md_excerpt(full_text, a.rel_path or "", a.name)
            if excerpt:
                text = _shared_md_body(excerpt, a.rel_path or "", a.name)
            else:
                text = full_text
    asset_payload = _asset_dict(a)
    if show_full_text:
        # 共享 md 的卡片摘要取当前段/行的短句，避免“简述比详述还长”
        asset_payload["summary"] = _shared_md_display_summary(excerpt or text, a.rel_path or "")
    if show_full_text:
        is_foreshadow_item = (a.rel_path or "").replace("\\", "/") == "canon/伏笔.md"
        note = (
            f"来源：{a.rel_path}（共享文件，只改当前"
            f"{'条' if is_foreshadow_item else '段'}；"
            "保存不会动其他内容）"
            + (f" · 已定位到 {focus_label}" if focus_label else "")
        )
    elif own_file:
        note = ""
    else:
        note = "该资产来自共享 canon 数据文件，正文只读（改简述即可）"
    return {
        "ok": True,
        "asset": asset_payload,
        "text": text,
        "full_text": full_text,
        "focus": focus_label,
        "is_own_file": own_file,
        "show_full_text": show_full_text,
        "readonly": not (own_file or show_full_text),
        "note": note,
    }


# 每资产一个文件的目录前缀（只有这些才允许当正文读写）
OWN_FILE_PREFIXES = ("canon/setting/", "canon/character/", "canon/suspense/", "canon/place/",
                     "canon/item/", "canon/concept/", "canon/knowledge/")

# 分类级共享 md：一张索引卡对应文件里的一段/一条；打开只返回这一段，
# 保存只替换这一段，绝不覆盖整份分类文件。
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


def _shared_md_display_summary(excerpt: str, rel: str) -> str:
    """给共享 md 卡片生成短摘要：只取正文第一句/第一行，绝不比详述长。"""
    lines = [ln.strip() for ln in (excerpt or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    if (rel or "").replace("\\", "/") == "canon/伏笔.md":
        line = lines[0]
        parts = re.split(r"[｜|]", line, maxsplit=2)
        text = parts[1].strip() if len(parts) >= 2 else line
    else:
        text = ""
        for line in lines:
            if line.startswith("#"):
                continue
            text = re.sub(r"^(?:[-*]|\d+[.、)])\s*", "", line).strip()
            if text:
                break
    text = re.sub(r"\*\*|__|`", "", text).strip()
    return text[:80]


def _shared_md_body(excerpt: str, rel: str, asset_name: str) -> str:
    """去掉卡片定位用的结构前缀，只把“正文”交给编辑器。

    设定/角色：去掉开头的 `## 标题` 行；
    伏笔：去掉开头的 `- F001｜` 编号前缀。
    保存时 _replace_shared_md 会自动补回前缀，因此用户看到的是可编辑正文，
    不是 Markdown 结构记号。
    """
    rel_norm = (rel or "").replace("\\", "/")
    block = (excerpt or "").strip("\n")
    if not block:
        return ""
    lines = block.splitlines()
    if rel_norm == "canon/伏笔.md":
        m = re.match(r"^\s*[-*]\s*F\d+\s*(?:[：:｜|]\s*)?", lines[0], flags=re.I)
        if m:
            lines[0] = lines[0][m.end():]
    else:
        if lines and re.match(r"^##\s+", lines[0]):
            lines = lines[1:]
            while lines and not lines[0].strip():
                lines.pop(0)
    return "\n".join(lines).strip("\n")


def _backup_text(p: Path) -> None:
    """共享 canon md 写前备份；空文件不产 .bak。"""
    if not p.is_file() or p.stat().st_size <= 0:
        return
    from datetime import datetime
    import shutil

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    shutil.copy2(p, p.with_name(f"{p.name}.{ts}.bak"))


def _replace_shared_md(original: str, rel: str, asset_name: str, new_text: str) -> str:
    """只替换共享 md 里当前卡片的 `## 段` 或 `- F` 行，保留其余条目字节。

    这是「设定详述可编辑」的安全边界：共享文件一文件装多条，不能整份覆写。
    """
    rel_norm = (rel or "").replace("\\", "/")
    prefix = _SHARED_PREFIX.get(rel_norm)
    if not prefix:
        raise HTTPException(status_code=400, detail="该资产不在共享 md 的可编辑范围")
    key = (asset_name or "").strip()
    if key.startswith(prefix):
        key = key[len(prefix):].strip()
    if not key:
        raise HTTPException(status_code=400, detail="资产名称为空，无法定位共享文件段落")

    lines = original.splitlines()
    block = (new_text or "").strip("\n")
    if not block.strip():
        raise HTTPException(status_code=400, detail="正文不能为空")

    if rel_norm == "canon/伏笔.md":
        fid = key.upper()
        start = -1
        for i, line in enumerate(lines):
            if re.match(rf"^\s*[-*]\s*{re.escape(fid)}\b", line, flags=re.I):
                start = i
                break
        if start < 0:
            raise HTTPException(status_code=404, detail=f"共享文件中找不到伏笔 {fid}")
        if re.search(r"^##\s+", block, flags=re.M):
            raise HTTPException(status_code=400, detail="伏笔正文里不能再出现 ## 标题，避免改坏其他段")
        end = len(lines)
        for j in range(start + 1, len(lines)):
            if re.match(r"^\s*[-*]\s*F\d+\b", lines[j], flags=re.I) or re.match(r"^##\s+", lines[j]):
                end = j
                break
        first = block.splitlines()[0].strip()
        raw_f_lines = [
            ln for ln in block.splitlines()
            if re.match(r"^\s*[-*]\s*F\d+\b", ln, flags=re.I)
        ]
        if len(raw_f_lines) > 1 or (
            raw_f_lines and not re.match(rf"^\s*[-*]\s*{re.escape(fid)}\b", raw_f_lines[0], flags=re.I)
        ):
            raise HTTPException(status_code=400, detail="伏笔编辑只能保留当前这一条，不能新增/改号")
        if not re.match(rf"^\s*[-*]\s*{re.escape(fid)}\b", first, flags=re.I):
            block = f"- {fid}｜{block}"
        f_lines = [
            ln for ln in block.splitlines()
            if re.match(r"^\s*[-*]\s*F\d+\b", ln, flags=re.I)
        ]
        if len(f_lines) != 1 or not re.match(rf"^\s*[-*]\s*{re.escape(fid)}\b", f_lines[0], flags=re.I):
            raise HTTPException(status_code=400, detail="伏笔编辑只能保留当前这一条，不能新增/改号")
        lines[start:end] = block.splitlines()
    else:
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
            raise HTTPException(status_code=404, detail=f"共享文件中找不到段落 {key}")
        end = len(lines)
        for j in range(start + 1, len(lines)):
            if re.match(r"^##\s+", lines[j]):
                end = j
                break
        heading = re.match(r"^##\s+(.+?)\s*$", block.splitlines()[0].strip())
        if heading:
            title = re.sub(r"（[^）]*）$", "", heading.group(1).strip())
            if title != key:
                raise HTTPException(status_code=400, detail="不能通过改段标题来改名；请只改段内正文")
            body = "\n".join(block.splitlines()[1:]).strip("\n")
        else:
            body = block
        if re.search(r"^##\s+", body, flags=re.M):
            raise HTTPException(status_code=400, detail="段落正文里不能再出现 ## 标题，避免改坏其他段")
        new_lines = [f"## {key}", "", *body.splitlines()]
        lines[start:end] = new_lines

    trailing = "\n" if original.endswith("\n") else ""
    return "\n".join(lines) + trailing


@router.patch("/{book_id}/assets/{asset_id}")
async def update_asset(
    book_id: str,
    asset_id: str,
    body: AssetPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """更新资产元数据与正文（共享 canon 只改当前条目），返回资产。"""
    book = await _own_book(book_id, user, session)
    a = (await session.execute(select(Asset).where(Asset.id == asset_id, Asset.book_id == book_id))).scalar_one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    old_name = a.name
    rel_norm = (a.rel_path or "").replace("\\", "/")

    # 共享 md 的卡名是定位键（伏笔：F001 / 设定：规则与代价），改名会找不到原文。
    if body.name is not None and body.name != old_name and rel_norm in SHARED_CANON_MD:
        raise HTTPException(status_code=400, detail="共享 canon 卡不能改名；请只改正文")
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
    # 共享 characters.json：只改当前角色条目，保留其余 21 人；禁止把整份 JSON
    # 当成一张卡的正文覆写（这是旧版“角色卡只读”的根因）。
    rel_norm = (a.rel_path or "").replace("\\", "/")
    if body.text is not None and rel_norm == CHARACTERS_REL:
        if not body.text.strip():
            raise HTTPException(status_code=400, detail="角色卡正文不能为空")
        p = safe_join(Path(book.content_root), CHARACTERS_REL)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"characters.json 读取失败：{e}")
        c = _find_character(data, old_name)
        if c is None:
            raise HTTPException(status_code=404, detail="角色不在 characters.json 中")
        parsed = _parse_character_md(body.text)
        c["role"] = parsed["role"] or c.get("role", "")
        c["description"] = parsed["description"]
        for key in ("personality", "goals", "inner_conflict", "secrets", "weaknesses"):
            c[key] = parsed[key]
        for key in ("appearance", "background", "voice", "syntax_ban", "age", "gender"):
            if parsed[key]:
                c[key] = parsed[key]
        if a.name and a.name != old_name:
            c["name"] = a.name
            if str(c.get("id") or "") == old_name:
                c["id"] = a.name
        _write_json_verified(p, data)
    # 共享分类 md：只替换当前 ## 段 / F 行，保留同文件其他条目。
    elif body.text is not None and rel_norm in SHARED_CANON_MD:
        p = safe_join(Path(book.content_root), rel_norm)
        if not p.is_file():
            raise HTTPException(status_code=404, detail="共享 canon 文件不存在")
        old_text = p.read_text(encoding="utf-8", errors="replace")
        new_full = _replace_shared_md(old_text, rel_norm, old_name, body.text)
        _backup_text(p)
        p.write_text(new_full, encoding="utf-8", newline="\n")
        if p.read_text(encoding="utf-8") != new_full:  # T3
            raise HTTPException(status_code=500, detail="写入后读回不一致")
        new_excerpt, _ = _shared_md_excerpt(new_full, rel_norm, old_name)
        a.summary = _shared_md_display_summary(new_excerpt or new_full, rel_norm)
    # 专属文件仍按旧规则整体写；共享 canon 的其他文件一律不覆写。
    elif body.text is not None and _is_own_file(a.rel_path):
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
    """为资产新建一条关系边并校验两端归属本书。"""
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
    """删除属于指定资产的一条关系边。"""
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


from server.routers.assets.search import (
    router as search_router,
    search_entity,
    search_text,
)

router.include_router(search_router)
