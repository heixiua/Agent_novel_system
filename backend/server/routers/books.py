"""小说（书）管理：列表 / 创建 / 详情 / 更新。

内容真源在文件系统；这里维护元数据与按用户隔离的内容根目录。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.config import settings
from lib.db import get_session
from lib.exports import download_dir, write_text_file
from lib.models import Book, Chapter, User
from lib.path_safety import safe_join
from lib.timefmt import iso_utc
from server.auth import get_current_user
from server.prompting.style_library import find_style, render_style_contract
from server.services import backup_service, import_service

router = APIRouter()

_SLUG_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")


def _write_style_contract(root: Path, style: str) -> None:
    """建书/改风格时同步写法真源；不能只在 DB 存一个风格标签。"""
    text = render_style_contract(style)
    if not text.strip():
        raise HTTPException(status_code=500, detail="写法模板为空")
    p = root / "bible" / "风格范式.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    if p.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致：bible/风格范式.md")


def _sync_book_meta_style(root: Path, style: str) -> None:
    """同步 book.json 里的风格标签；避免 DB、book.json、风格范式三处口径打架。"""
    p = root / "outlines" / "00_元数据" / "book.json"
    if not p.exists():
        return
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail="book.json 无法解析，不能改风格") from exc
    data["style"] = style
    s = find_style(style)
    data["style_contract"] = "bible/风格范式.md"
    if s:
        data["style_template"] = s["id"]
        data["style_template_name"] = s["name"]
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    p.write_text(text, encoding="utf-8", newline="\n")
    if p.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致：book.json")


def _slug(name: str) -> str:
    s = _SLUG_RE.sub("_", name.strip())
    return s.strip("_") or "book"


class BookIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    genre: str = Field(default="", max_length=64)
    # P2-02：风格（可选）/ 目标总字数（可选，0=未设；ge=0 拒绝负数）
    style: str = Field(default="", max_length=128)
    target_words: int = Field(default=0, ge=0)


class OneClickIn(BookIn):
    """一键开书：书名/题材/风格/目标字数 + 一句话设定 + 可选简介。"""
    premise: str = Field(default="", max_length=4000)
    # 阶段J：可选简介（表单可手填或由「生成简介」候选点选）；作为 premise 补充，向后兼容
    intro: str = Field(default="", max_length=4000)
    # 阶段28 缺口④：默认按占位名自动采用核心卡 title；传 true 则任何书名都以核心卡 title 为准。
    auto_name: bool = False
    # 阶段E：流程停点（如 ["check"]）——一键开书跑到 check 步停住，等作者确认后继续。
    pause_at: list[str] = Field(default_factory=list)
    # 阶段AQ：结构模式默认 production（轮A：AM 三内核+AK 六类捉虫+AO 跨场账本+温度硬校验）；
    # full/minimal 保留为可选实验，onebrain/am/an 仍由路由显式拒绝（独立实验服务调用）。
    structure: str = Field(default="production", max_length=16)


class BookPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    genre: str | None = Field(default=None, max_length=64)
    style: str | None = Field(default=None, max_length=128)
    target_words: int | None = Field(default=None, ge=0)
    phase: str | None = Field(default=None, max_length=32)
    flow: str | None = Field(default=None, max_length=32)


def _book_dict(b: Book) -> dict:
    return {
        "id": b.id,
        "slug": b.slug,
        "name": b.name,
        "genre": b.genre,
        "style": b.style,
        "target_words": b.target_words,
        "phase": b.phase,
        "flow": b.flow,
        "content_root": b.content_root,
        # O1：owner-only 接口额外给出可搬移的相对口径与外部书标记；
        # 日志/报告不要打印上面的绝对路径。
        "content_root_rel": b.content_root_rel,
        "content_root_external": bool(b.content_root_external),
        "created_at": iso_utc(b.created_at),
        "updated_at": iso_utc(b.updated_at),
    }


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


async def _create_book_record(
    session: AsyncSession,
    user: User,
    *,
    name: str,
    genre: str = "",
    style: str = "",
    target_words: int = 0,
) -> Book:
    """建书 + 标准目录骨架；空白书与一键开书共用同一套落盘口径。"""
    slug = _slug(name)
    exists = (
        await session.execute(select(Book).where(Book.owner_id == user.id, Book.slug == slug))
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=400, detail="同名小说已存在")

    root = settings.data_path / user.id / slug
    for sub in (
        "chapters",
        "outlines",
        "outlines/02_章纲卡",
        "outlines/01_大纲与规划",
        "outlines/00_元数据",
        "canon",
        "materials",
        "bible",
        "drafts",
    ):
        (root / sub).mkdir(parents=True, exist_ok=True)
    _write_style_contract(root, style)

    book = Book(
        owner_id=user.id, slug=slug, name=name, genre=genre,
        style=style, target_words=target_words, content_root=str(root),
    )
    session.add(book)
    await session.commit()
    await session.refresh(book)
    return book


@router.get("")
async def list_books(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出当前用户的全部书（按更新时间倒序）。"""
    rows = (
        await session.execute(select(Book).where(Book.owner_id == user.id).order_by(Book.updated_at.desc()))
    ).scalars().all()
    return {"ok": True, "books": [_book_dict(b) for b in rows]}


@router.post("")
async def create_book(
    body: BookIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """新建书籍记录并返回书籍信息。"""
    book = await _create_book_record(
        session, user,
        name=body.name, genre=body.genre, style=body.style,
        target_words=body.target_words,
    )
    return {"ok": True, "book": _book_dict(book)}


@router.post("/one-click")
async def create_book_one_click(
    body: OneClickIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """一键开书：建书 + 生成开书材料 + 写第 1 章（异步任务）。

    与“新建小说”的区别：不是建空目录，而是一路跑到第 1 章草稿/正文。
    第 1 章是否自动写入正文仍由现有质量闸门决定（P1 未清就留在 drafts 待复核）。
    """
    from server.routers import production as production_router
    from server.services import quota_service, task_worker

    # 先验额度/模型，再建书。否则模型没配时会留下一个空书目录，
    # 用户看到“开书失败”却多出一本空白书，属于状态不一致。
    await quota_service.assert_quota(session, user)
    await production_router._ensure_model_ready(user, "writer")
    production_router.ensure_generation_worker()
    # 阶段AL/AM/AN/AQ：onebrain、am、an 为独立实验模式，不走一键开书；显式拒绝而非静默回落。
    # production（默认轮A）/full/minimal 可走一键开书。
    from server.services.structure_mode import (
        STRUCTURE_AM, STRUCTURE_AN, STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_ONEBRAIN,
        STRUCTURE_PRODUCTION, allowed_structure, normalize_structure,
    )
    if not allowed_structure(body.structure):
        raise HTTPException(status_code=400, detail="structure 只支持 production、full、minimal、onebrain、am 或 an")
    structure = normalize_structure(body.structure)
    if structure == STRUCTURE_ONEBRAIN:
        raise HTTPException(status_code=400, detail="structure=onebrain 是单脑一次成稿实验模式，请用 onebrain_service 独立调用；一键开书只支持 production、full 或 minimal")
    if structure == STRUCTURE_AM:
        raise HTTPException(status_code=400, detail="structure=am 是复现马良内核实验模式，请用 am_service 独立调用；一键开书只支持 production、full 或 minimal")
    if structure == STRUCTURE_AN:
        raise HTTPException(status_code=400, detail="structure=an 是 AM+AK 捉虫实验模式，请用 am_service(with_debug=True) 独立调用；一键开书只支持 production、full 或 minimal")

    book = await _create_book_record(
        session, user,
        name=body.name, genre=body.genre, style=body.style,
        target_words=body.target_words,
    )

    premise = (body.premise or "").strip()
    intro = (body.intro or "").strip()
    if intro:
        # 简介只作为一句话设定的补充材料，不改变开书节点链路
        premise = f"{premise}\n\n【作品简介】\n{intro}" if premise else f"【作品简介】\n{intro}"
    task_payload = {
        "user_id": user.id,
        "book_id": book.id,
        "premise": premise,
        "auto_name": bool(body.auto_name),
        "pause_at": [str(x) for x in (body.pause_at or [])],
    }
    # 阶段AQ：structure 一律进 payload（默认 production=轮A；显式 full/minimal 也必须显式传递，
    # 否则 worker 里 normalize 缺省会回落 production，旧实验模式就切不过去了）。
    task_payload["structure"] = structure
    r = await task_worker.submit_async(
        "book_bootstrap",
        book.id,
        task_payload,
        timeout_s=2700,
    )
    if not r.get("ok"):
        # 任务没入队 = 这次开书没有发生；回滚书记录和刚建的空骨架，
        # 不留下“一本永远停在 0 字的书”。
        root = Path(book.content_root)
        await session.delete(book)
        await session.commit()
        shutil.rmtree(root, ignore_errors=True)
        raise HTTPException(status_code=429, detail=r.get("error") or "一键开书任务提交失败")
    return {
        "ok": True,
        "book": _book_dict(book),
        "task_id": r["task_id"],
        "poll": f"/api/tasks/{r['task_id']}",
        "note": "已入队：先生成世界观/口径表/第1章章纲卡，再写第1章并质检",
    }


@router.post("/import")
async def import_book(
    file: UploadFile = File(...),
    name: str = Form(""),
    genre: str = Form(""),
    mode: str = Form("auto"),
    target_chars: int = Form(2500),
    dry_run: bool = Form(False),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """导入旧稿：上传整本 txt/md → 拆章 → 建书。

    老作者迁移是能不能卖出去的关键一步，所以：
    - 先 dry_run 预览（拆出几章、每章标题/字数），用户确认再真正落盘
    - 拆章规则是确定性代码（import_service），不靠模型猜
    - 写入后逐章读回校验（T3），md5/字数与索引一致
    """
    raw = await file.read()
    if len(raw) > 32 * 1024 * 1024:
        raise HTTPException(413, "文件超过 32MB，请先拆分")

    # 内测 P3-03：文件选择器可以绕过 accept 选到 .docx，按 UTF-8 读会得到乱码。
    # 扩展名白名单 + 二进制嗅探双保险，明确拒绝并告诉用户怎么办。
    fname = (file.filename or "").strip()
    ext = Path(fname).suffix.lower()
    if ext and ext not in (".txt", ".md", ".markdown", ".text"):
        raise HTTPException(
            400,
            f"只能导入 txt / md 纯文本（当前是 {ext}）。"
            "Word 文档请先「另存为 → 纯文本(.txt)」再导入。",
        )
    if b"\x00" in raw[:8192]:
        raise HTTPException(
            400,
            "这个文件看起来是二进制（Word/PDF/压缩包等），不是纯文本。"
            "请先另存为 txt / md 再导入。",
        )

    parsed = import_service.parse(raw, mode=mode, target_chars=max(500, min(20000, target_chars)))
    if not parsed.ok:
        raise HTTPException(400, parsed.error or "解析失败")

    # 字数口径必须和入库一致：都按"最终正文（含补上的标题）去掉空白"统计，
    # 否则预览说 53 字、库里说 68 字（审查 P3）。
    preview = [
        {"number": c.number, "title": c.title,
         "chars": import_service.count_chars(import_service.chapter_body(c)),
         "head": c.text[:60].replace("\n", " ")}
        for c in parsed.chapters[:30]
    ]
    if dry_run:
        return {
            "ok": True, "dry_run": True, "mode": parsed.mode, "note": parsed.note,
            "count": len(parsed.chapters),
            "total_chars": sum(
                import_service.count_chars(import_service.chapter_body(c))
                for c in parsed.chapters
            ),
            "chapters": preview,
        }

    book_name = (name or Path(file.filename or "导入的书").stem).strip()[:200] or "导入的书"
    slug = _slug(book_name)
    if (await session.execute(select(Book).where(Book.owner_id == user.id, Book.slug == slug))).scalar_one_or_none():
        slug = f"{slug}_{datetime.now().strftime('%H%M%S')}"

    root = settings.data_path / user.id / slug
    root.mkdir(parents=True, exist_ok=True)
    for sub in ("chapters", "outlines", "canon", "materials"):
        (root / sub).mkdir(exist_ok=True)

    book = Book(owner_id=user.id, slug=slug, name=book_name, genre=genre, content_root=str(root))
    session.add(book)
    await session.flush()

    written = 0
    for c in parsed.chapters:
        rel = f"chapters/第{c.number:02d}章.md"
        path = safe_join(root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = import_service.chapter_body(c)
        path.write_text(body, encoding="utf-8", newline="\n")
        if path.read_text(encoding="utf-8") != body:  # T3 读回
            raise HTTPException(500, f"第 {c.number} 章写入后读回不一致")
        session.add(Chapter(
            book_id=book.id, number=c.number, title=c.title, rel_path=rel,
            md5=hashlib.md5(body.encode("utf-8")).hexdigest(),
            word_count=import_service.count_chars(body),
        ))
        written += 1

    await session.commit()
    await session.refresh(book)
    return {
        "ok": True, "dry_run": False, "mode": parsed.mode, "note": parsed.note,
        "book": _book_dict(book), "chapters": written,
        "total_chars": sum(
            import_service.count_chars(import_service.chapter_body(c))
            for c in parsed.chapters
        ),
    }


@router.get("/trash")
async def list_trash(user: User = Depends(get_current_user)) -> dict:
    """回收站（审查 P2 #6：删掉的书原来只能靠手翻 _trash 找回来）。"""
    root = settings.data_path / "_trash" / user.id
    if not root.is_dir():
        return {"ok": True, "items": []}
    items = []
    for p in sorted(root.iterdir()):
        if not p.is_dir():
            continue
        meta = {}
        try:
            mf = p / "_meta.json"
            if mf.is_file():
                import json as _json

                meta = _json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        try:
            st = p.stat()
            size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        except Exception:
            st, size = None, 0
        items.append(
            {
                "slug": p.name,
                "name": meta.get("name") or p.name,
                "genre": meta.get("genre", ""),
                "deleted_at": meta.get("deleted_at") or (
                    datetime.fromtimestamp(st.st_mtime).isoformat() if st else None),
                "bytes": size,
            }
        )
    return {"ok": True, "items": items}


@router.post("/trash/{slug}/restore")
async def restore_trash(
    slug: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从回收站恢复一本书：目录移回原位置 + 重建 DB 记录 + 对账索引。"""
    import json as _json

    src = settings.data_path / "_trash" / user.id / slug
    if not src.is_dir():
        raise HTTPException(status_code=404, detail="回收站里没有这本书")
    dst = settings.data_path / user.id / slug
    if dst.exists():
        raise HTTPException(status_code=409, detail="同名目录已存在，无法恢复（可能已恢复过或又建了同名书）")
    meta = {}
    try:
        mf = src / "_meta.json"
        if mf.is_file():
            meta = _json.loads(mf.read_text(encoding="utf-8"))
            mf.unlink()
    except Exception:
        meta = {}
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    # P3-08：恢复时沿用删除前的 book id，外部引用/链接不会失效。
    # 只有 id 已被占用（极端情况）才退回新 id，并写进 note 让人知道。
    keep_id = str(meta.get("id") or "").strip()
    id_note = "沿用原 book id"
    if keep_id:
        exists = (await session.execute(select(Book).where(Book.id == keep_id))).scalar_one_or_none()
        if exists is not None:
            keep_id = ""
            id_note = "原 book id 已被占用，本次恢复生成了新 id"
    else:
        id_note = "回收站元数据里没有 book id（旧版本删除的书），本次恢复生成了新 id"
    kwargs = {"id": keep_id} if keep_id else {}
    book = Book(owner_id=user.id, slug=slug, name=meta.get("name") or slug,
                genre=meta.get("genre", ""), content_root=str(dst), **kwargs)
    session.add(book)
    await session.commit()
    await session.refresh(book)
    try:
        from server.services import reindex_service

        await reindex_service.reconcile_book(session, book)
    except Exception:
        pass
    return {"ok": True, "book": _book_dict(book), "id_note": id_note}


@router.get("/{book_id}")
async def get_book(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """返回当前用户指定书籍的详情。"""
    book = await _own_book(book_id, user, session)
    return {"ok": True, "book": _book_dict(book)}


@router.patch("/{book_id}")
async def patch_book(
    book_id: str,
    body: BookPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """局部更新书籍字段（改风格同步风格契约），返回书籍。"""
    book = await _own_book(book_id, user, session)
    for field in ("name", "genre", "style", "target_words", "phase", "flow"):
        val = getattr(body, field)
        if val is not None:
            setattr(book, field, val)
    if body.style is not None:
        root = Path(book.content_root)
        _write_style_contract(root, body.style)
        _sync_book_meta_style(root, body.style)
    await session.commit()
    await session.refresh(book)
    return {"ok": True, "book": _book_dict(book)}


@router.delete("/{book_id}")
async def delete_book(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除书籍记录并把内容目录移入回收站归档。"""
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root) if book.content_root else None
    await session.delete(book)
    await session.commit()
    # 内容目录移到归档而不是直接删（可回滚）
    if root and root.is_dir():
        trash = settings.data_path / "_trash" / user.id / book.slug
        trash.parent.mkdir(parents=True, exist_ok=True)
        if trash.exists():
            shutil.rmtree(trash, ignore_errors=True)
        # 记一份元信息，恢复时才知道书名与题材（审查 P2 #6）
        try:
            import json as _json

            (root / "_meta.json").write_text(
                _json.dumps(
                    {"id": book.id, "name": book.name, "genre": book.genre, "slug": book.slug,
                     "deleted_at": datetime.now().isoformat(timespec="seconds")},
                    ensure_ascii=False, indent=2),
                encoding="utf-8", newline="\n",
            )
        except Exception:
            pass
        shutil.move(str(root), str(trash))
    return {"ok": True, "archived_to": str(settings.data_path / "_trash" / user.id / book.slug)}


# ---------------- 整书导出 / 备份（豆包审查 G-P0：没有这个不能收钱） ----------------

@router.post("/{book_id}/reindex")
async def reindex_book(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """文件↔DB 对账：补缺失索引、修陈旧 md5、修路径；报告缺文件（豆包审查 D-P1）。"""
    from server.services import reindex_service

    book = await _own_book(book_id, user, session)
    r = await reindex_service.reconcile_book(session, book)
    return {"ok": True, **r,
            "note": ("已修正 " + str(len(r["added"]) + len(r["fixed_md5"]) + len(r["fixed_path"])) + " 处")
            if r["changed"] else "索引与文件一致"}


@router.get("/{book_id}/export")
async def export_book(
    book_id: str,
    fmt: str = "md",
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """整书导出（只返回文本，由前端触发下载）。

    注意：WebView2 里 `<a download>` 会被静默丢弃（内测 P1-01）。
    产品界面走 `POST /{book_id}/export`，由后端把文件真写到下载目录。
    """
    body, meta = await _build_book_export(book_id, fmt, user, session)
    return {"ok": True, "text": body, "bytes": len(body.encode("utf-8")), **meta}


@router.post("/{book_id}/export")
async def export_book_to_disk(
    book_id: str,
    fmt: str = "md",
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """整书导出**落盘**：写进系统下载目录，返回绝对路径（内测 P1-01 修复）。"""
    body, meta = await _build_book_export(book_id, fmt, user, session)
    book = await _own_book(book_id, user, session)
    try:
        target = write_text_file(download_dir(Path(book.content_root) if book.content_root else None),
                                 meta["filename"], body)
    except OSError as e:
        raise HTTPException(500, f"导出失败：{e}")
    return {"ok": True, "path": str(target), "bytes": len(body.encode("utf-8")), **meta}


async def _build_book_export(book_id: str, fmt: str, user: User, session: AsyncSession) -> tuple[str, dict]:
    """拼整书正文（md 带标题层级，txt 纯文本），返回 (正文, 元信息)。"""
    from lib.models import Chapter

    if fmt not in ("md", "txt"):
        raise HTTPException(status_code=400, detail="fmt 只能是 md 或 txt")
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root) if book.content_root else None
    if not root or not root.is_dir():
        raise HTTPException(status_code=404, detail="书籍目录不存在")

    rows = (
        await session.execute(
            select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.number)
        )
    ).scalars().all()
    if not rows:
        raise HTTPException(status_code=404, detail="这本书还没有章节")

    from lib.path_safety import safe_join
    from lib.textfmt import titled_chapter_label
    from server.prompting.style_library import hanzi_count

    parts: list[str] = []
    missing: list[int] = []
    total = 0
    if fmt == "md":
        parts.append(f"# {book.name}\n")
    for c in rows:
        p = safe_join(root, c.rel_path)
        text = p.read_text(encoding="utf-8") if p.is_file() else ""
        if not p.is_file():
            missing.append(c.number)
        # 标题已含「第一章 / 第1章」时不再重复拼（内测 P3-05）
        label = titled_chapter_label(c.number, c.title)
        if fmt == "md":
            parts.append(f"\n## {label}\n\n{text}\n")
        else:
            parts.append(f"\n{label}\n\n{text}\n")
        total += hanzi_count(text)

    body = "".join(parts)
    # 体积保护：整书正文塞进 JSON 会撑爆内存/超时（实测 500 章 1.7s/1.4MB 没问题，
    # 但 5000 章就会到 15MB+，JSON 序列化 + 传输会明显变慢）
    MAX_BYTES = 8 * 1024 * 1024
    size = len(body.encode("utf-8"))
    if size > MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(f"整书正文 {size/1024/1024:.1f}MB 超过单次导出上限 8MB。"
                    f"请改用「备份」导出 zip（POST /books/{book_id}/backup），或分卷导出。"),
        )
    return body, {
        "filename": f"{book.slug}.{fmt}",
        "chapters": len(rows),
        "words": total,
        "missing_files": missing,
        "note": f"缺 {len(missing)} 个正文文件" if missing else "全部章节齐全",
    }


@router.get("/{book_id}/backup")
async def backup_book(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """整书打包备份（zip）：把 content_root 打成 zip 落到 data/_backups/。

    返回下载用的相对路径与大小；不直接返回 zip 字节（避免大文件塞进 JSON）。
    """
    import base64
    import zipfile
    from datetime import datetime as _dt

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root) if book.content_root else None
    if not root or not root.is_dir():
        raise HTTPException(status_code=404, detail="书籍目录不存在")

    ts = _dt.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    bdir = settings.data_path / "_backups" / user.id
    bdir.mkdir(parents=True, exist_ok=True)
    zpath = bdir / f"{book.slug}_{ts}.zip"
    # 防同名覆盖：同毫秒内连续备份时追加序号
    # （豆包审查遗留：原来用秒级时间戳，同秒两次备份会静默覆盖前一份）
    if zpath.exists():
        i = 2
        while True:
            cand = bdir / f"{book.slug}_{ts}_{i}.zip"
            if not cand.exists():
                zpath = cand
                break
            i += 1
    count = 0
    # 备份前检查：索引里有但磁盘上缺的章节，要在返回里明确告警
    # （否则用户以为备份完整，恢复时才发现少文件）
    from lib.models import Chapter
    from lib.path_safety import safe_join
    from sqlalchemy import select

    rows = (await session.execute(
        select(Chapter).where(Chapter.book_id == book_id)
    )).scalars().all()
    missing = [c.number for c in rows if not safe_join(root, c.rel_path).is_file()]

    try:
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(root.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(root))
                    count += 1
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"打包失败：{e}") from e

    size = zpath.stat().st_size
    note = "备份已落盘到 data/_backups，可人工拷贝走"
    if missing:
        note = (f"⚠ 备份不完整：第 {missing} 章有索引但磁盘缺文件。"
                f"建议先跑 reindex 或从更早的备份恢复这些章节")
    return {
        "ok": True, "path": str(zpath), "filename": zpath.name,
        "files": count, "bytes": size,
        "size_mb": round(size / 1024 / 1024, 2),
        "missing_chapters": missing,
        "note": note,
    }


@router.get("/{book_id}/backups")
async def list_backups(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出这本书的备份（供「恢复」入口选择）。"""
    from datetime import datetime as _dt

    book = await _own_book(book_id, user, session)
    bdir = settings.data_path / "_backups" / user.id
    items = []
    if bdir.is_dir():
        for z in sorted(backup_service.list_backup_paths(bdir, book.slug),
                        key=lambda p: p.stat().st_mtime, reverse=True):
            st = z.stat()
            items.append({
                "name": z.name,
                "bytes": st.st_size,
                "size_mb": round(st.st_size / 1024 / 1024, 2),
                "mtime": _dt.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            })
    return {"ok": True, "book": book.slug, "backups": items,
            "note": "恢复前会先把当前内容另存一份备份，不会覆盖丢失"}


@router.post("/{book_id}/restore-backup")
async def restore_backup(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从 zip 备份恢复整书内容（豆包审查 G-P0「恢复入口」）。

    安全：
    - 先把当前 content_root 整体另存为 `_prerestore_<ts>` 备份，可回退
    - 防穿越：拒绝含 ../ 或绝对路径的 zip 成员
    - 恢复到临时目录 → 校验 → 用 os.replace 换入（不在原地解压）
    - 恢复后自动 reindex，让 DB 索引与文件对齐
    """
    import shutil
    import tempfile
    import zipfile
    from datetime import datetime as _dt

    from server.services import reindex_service

    book = await _own_book(book_id, user, session)
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail="非法备份文件名")
    # 归属校验（豆包审查 ⑦：原来可以把 B 书的备份恢复到 A 书，
    # reindex 还会把 B 的章节索引写进 A）
    # 2026-12-02：只 startswith 对 A / A_B 同前缀书名会穿透 → 改用时间戳格式精确匹配
    if not backup_service.backup_belongs_to(book.slug, name):
        raise HTTPException(
            status_code=400,
            detail=f"该备份不属于《{book.name}》（备份名须为「{book.slug}_<日期>_<时间>_<毫秒>.zip」）",
        )
    bdir = settings.data_path / "_backups" / user.id
    zpath = bdir / name
    if not zpath.is_file():
        raise HTTPException(status_code=404, detail="备份不存在")

    root = Path(book.content_root) if book.content_root else None
    if root is None:
        raise HTTPException(status_code=400, detail="书籍目录未初始化")

    ts = _dt.now().strftime("%Y%m%d_%H%M%S")
    # 1) 先备份当前内容（可回退）
    prerestore = root.parent / f"_prerestore_{book.slug}_{ts}"
    try:
        if root.is_dir():
            shutil.copytree(root, prerestore)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"恢复前备份当前内容失败：{e}") from e

    # 2) 解压到临时目录（先不覆盖）
    tmpdir = Path(tempfile.mkdtemp(prefix="moan-restore-"))
    try:
        with zipfile.ZipFile(zpath) as z:
            for member in z.namelist():
                m = member.replace("\\", "/")
                if m.startswith("/") or ".." in Path(m).parts:
                    raise HTTPException(status_code=400, detail=f"备份含非法路径：{member}")
            z.extractall(tmpdir)
    except HTTPException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"备份损坏无法解压：{e}") from e

    # 3) 换入（原目录改名，临时目录改名过去）
    try:
        if root.exists():
            old = root.parent / f"_replaced_{book.slug}_{ts}"
            os.replace(root, old)
            shutil.rmtree(old, ignore_errors=True)
        shutil.move(str(tmpdir), str(root))
    except Exception as e:  # noqa: BLE001
        # 回滚
        try:
            if prerestore.is_dir() and not root.exists():
                shutil.move(str(prerestore), str(root))
        except Exception:
            pass
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"恢复失败，已回退到恢复前状态：{e}") from e

    # 4) reindex，让 DB 索引对齐恢复后的文件
    fix = {}
    try:
        fix = await reindex_service.reconcile_book(session, book)
    except Exception as e:  # noqa: BLE001
        fix = {"error": str(e)[:200]}

    return {
        "ok": True, "restored_from": name,
        "prerestore_copy": str(prerestore),
        "reindex": {k: fix.get(k) for k in ("added", "missing", "fixed_md5") if k in fix},
        "note": "已恢复；恢复前的内容也留了一份，可再回退",
    }


@router.get("/{book_id}/backup/download")
async def download_backup(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """下载指定备份（返回 base64，供前端直接生成下载）。

    防穿越：name 必须是纯文件名且在本用户备份目录里。
    """
    import base64

    book = await _own_book(book_id, user, session)
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail="非法文件名")
    if not backup_service.backup_belongs_to(book.slug, name):
        raise HTTPException(status_code=400, detail=f"该备份不属于《{book.name}》")
    p = settings.data_path / "_backups" / user.id / name
    if not p.is_file():
        raise HTTPException(status_code=404, detail="备份不存在")
    data = p.read_bytes()
    return {"ok": True, "filename": name,
            "b64": base64.b64encode(data).decode("ascii"),
            "bytes": len(data)}
