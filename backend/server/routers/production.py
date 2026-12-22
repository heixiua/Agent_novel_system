"""生产：上下文装配 / 生成触发 / 草稿管理（门面）。

2026-12-14 安全重构：按绞杀榕拆成三块，本文件保留路由门面与草稿链路。
- production_assembly.py          纯装配工具
- production_context.py          上下文装配路由
- production_generation_core.py  后台生成核心

调用方仍 import server.routers.production；外部行为不变。
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path

# 子包目录与本门面文件同名：显式把目录挂成 __path__（不建 __init__.py，避免遮蔽本文件），
# 使 server.routers.production.review 等子模块可被导入，调用方仍 import 本门面。
__path__ = [str(Path(__file__).resolve().parent / "production")]

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Asset, Book, Chapter, User
from lib.path_safety import safe_join
from server.auth import get_current_user
from server.prompting.registry import get_prompt
from server.services.canon_sync import foreshadow_status_text

from server.routers.production_context import assemble_context, router as context_router
from server.routers.production_generation_core import (
    _async_generate,
    _register_runners_once,
    ensure_generation_worker,
)
from server.routers.production_assembly import (
    DEFAULT_BUDGET,
    _CANON_GUARD_DIRS,
    _cast_descriptions,
    _current_volume,
    _diff_canon,
    _flat,
    _md_sections,
    _measure_prose,
    _own_book,
    _part,
    _prev_prose_fingerprint,
    _read,
    _snapshot_canon,
    _voice_from_description,
)
from server.routers.production.review import (
    REVIEW_MAX_CHARS,
    REVIEW_MAX_ITEMS,
    ReviewIn,
    _MD_SEP_CELL,
    _QUOTED_IN_BASIS,
    _REVIEW_WRAPPERS,
    _norm_review_cat,
    _prompt_meta,
    _strip_quote_wrappers,
    parse_review_output,
    review_chapter_route,
    router as review_router,
)

router = APIRouter()
_log = logging.getLogger("novel.review")

# 上下文装配路由先挂进来，保持原路径/响应不变。
router.include_router(context_router)
router.include_router(review_router)


class DraftIn(BaseModel):
    instruction: str = Field(default="", max_length=4000)
    model: str = Field(default="", max_length=120)


FINAL_REVIEW_ITEMS: tuple[tuple[str, str], ...] = (
    ("character_state", "人物生死/状态"),
    ("causal_logic", "关键因果翻转"),
    ("physical_common_sense", "物理常识"),
    ("villain_exit", "反派退场"),
)


class ConfirmedFactIn(BaseModel):
    """硬事实卡条目（阶段AW）：key/text/source 都由候选原样带回。"""
    key: str = Field(default="event", max_length=20)
    text: str = Field(default="", max_length=300)
    source: str = Field(default="", max_length=200)


class AdoptIn(BaseModel):
    """采纳请求体（可选）：human_ok=true 表示人工已看过未过审草稿，仍要采纳。

    final_review 是责编终审 4 条勾选（阶段AU · C3）：不强制阻断采纳，
    但会原样写入草稿 JSON 的 adoption_review 留痕，便于回溯人是否查过。
    confirmed_facts 是硬事实卡勾选确认（阶段AW）：不传不写；传了（含空列表）
    就按章写入 canon/confirmed_facts.json，供下一章 onebrain 强注入。
    """
    human_ok: bool = Field(default=False, description="人工确认已审阅未过审草稿，允许采纳并标 review")
    final_review: dict[str, bool] = Field(default_factory=dict, description="责编终审 4 条勾选（不阻断）")
    confirmed_facts: list[ConfirmedFactIn] | None = Field(
        default=None, description="人工勾选确认的硬事实卡条目；不传不写盘",
    )


class RevisionIn(BaseModel):
    """人工改稿点（对标官方续写页 L65「改稿经验会传下去」）。"""
    chapter: int = Field(ge=1, le=9999, description="改动发生在本章")
    note: str = Field(min_length=1, max_length=300, description="改了什么/退回意见")
    evidence: str = Field(default="", max_length=300, description="原句→改后，便于下章对照")
    by: str = Field(default="人审", max_length=40)


@router.post("/{book_id}/chapters/{number}/draft")
async def create_draft(
    book_id: str,
    number: int,
    body: DraftIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """把装配好的上下文 + 指令存成草稿请求（实际生成由任务系统执行）。

    这里只负责"落装配快照 + 建任务"，不假装已经生成。
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rel = f"drafts/ch{number:02d}_{ts}.json"
    path = safe_join(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "chapter": number,
        "instruction": body.instruction,
        "model": body.model,
        "created_at": datetime.now().isoformat(),
        "context": ctx,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")

    return {
        "ok": True,
        "draft": rel,
        "context_total_bytes": ctx["total_bytes"],
        "within_budget": ctx["within_budget"],
        "missing": ctx["missing"],
        "note": "装配已落盘；实际生成由任务系统执行",
    }


@router.get("/{book_id}/drafts")
async def list_drafts(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出该书 drafts 目录下的草稿文件（按名称倒序）。"""
    book = await _own_book(book_id, user, session)
    d = Path(book.content_root) / "drafts"
    if not d.is_dir():
        return {"ok": True, "drafts": []}
    items = []
    for p in sorted(d.glob("ch*.json"), reverse=True):
        st = p.stat()
        items.append(
            {
                "rel_path": f"drafts/{p.name}",
                "name": p.name,
                "bytes": st.st_size,
                "created": datetime.fromtimestamp(st.st_mtime).isoformat(),
            }
        )
    return {"ok": True, "drafts": items}


@router.post("/{book_id}/revisions")
async def add_revision(
    book_id: str,
    body: RevisionIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """记一条人工改稿点 → canon/改稿经验.json（对标官方续写页 L65）。

    只写这一份档案：不采纳正文、不碰正式章节、不猜"哪里改过"。
    同章同 note 重复提交幂等（返回 skipped=true，不重复累加）。
    """
    from server.services.revision_memory import REL, add_revision as _add, load_items

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    target = safe_join(root, REL)  # 文件名固定，仍走 safe_join 防穿越

    r = _add(root, body.chapter, body.note, evidence=body.evidence, by=body.by)
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=str(r.get("error") or "改稿记录写入失败"))

    # T3 落盘读回：文件必须存在，且能按「章号 + 内容」读回这一条
    if not target.is_file():
        raise HTTPException(status_code=500, detail="写入后找不到 canon/改稿经验.json")
    items = load_items(root)
    note = body.note.strip()
    hit = next((x for x in items
                if int(x.get("chapter") or 0) == body.chapter
                and str(x.get("note") or "") == note[:300]), None)
    if hit is None:
        raise HTTPException(status_code=500, detail="读回未见该条改稿记录")

    return {"ok": True, "total": r.get("total") or len(items),
            "skipped": bool(r.get("skipped")), "item": hit,
            "rel_path": REL}


@router.get("/{book_id}/revisions")
async def list_revision_notes(
    book_id: str,
    before_chapter: int = 0,
    limit: int = 20,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读人工改稿点。before_chapter>0 时只取该章之前（装配层同口径），否则全量。"""
    from server.services.revision_memory import REL, list_revisions, load_items

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    limit = max(1, min(int(limit or 20), 50))

    if before_chapter and before_chapter > 0:
        items = list_revisions(root, before_chapter, limit)
        mode = f"before_chapter={before_chapter}"
    else:
        items = sorted(load_items(root),
                       key=lambda x: int(x.get("chapter") or 0), reverse=True)[:limit]
        mode = "all"
    return {"ok": True, "revisions": items, "count": len(items),
            "mode": mode, "rel_path": REL}


def _draft_check_pass(data: dict) -> bool:
    """草稿是否过审：只认 check.pass（或顶层 pass）严格为 True。

    无 check / 无 pass 字段（老草稿）一律按未过审处理，不静默放行。
    """
    ck = data.get("check")
    if isinstance(ck, dict) and "pass" in ck:
        return ck.get("pass") is True
    if "pass" in data:
        return data.get("pass") is True
    return False


@router.post("/{book_id}/drafts/{name:path}/adopt")
async def adopt_draft(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    body: AdoptIn | None = None,
) -> dict:
    """采纳草稿：把草稿里的正文写进正式章节（需草稿含 text 字段）。

    审查 P1（#1）：前端曾把 `drafts/ch01.json` 整段塞进 {name}，编码成 %2F 后
    路由匹配不上直接 405。这里用 `:path` 兜住两种写法，并统一取 basename，
    调用方传相对路径或纯文件名都能工作。

    2026-12-19 人审闸口（全盘升级 A1/A10）：
    - check.pass 不为 True（含无 check 的老草稿）默认拒绝采纳（409）；
    - 请求体显式 human_ok=true 才放行，并把 Chapter.status 记为 review（未过审）；
    - check.pass=true 正常采纳，Chapter.status 记为 sealed。
    """
    import hashlib

    from server.services import llm_service

    name = Path(name).name
    if not name or not name.endswith(".json"):
        raise HTTPException(status_code=400, detail="草稿名不合法（应形如 ch01_20261203_120000.json）")
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    dpath = safe_join(root, f"drafts/{name}")
    if not dpath.is_file():
        raise HTTPException(status_code=404, detail=f"草稿不存在：drafts/{name}")


    try:
        data = json.loads(dpath.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"草稿格式错误：{e}") from e

    text = data.get("text") or ""
    number = int(data.get("chapter") or 0)
    if not text or not number:
        raise HTTPException(status_code=400, detail="草稿缺少 text/chapter，无法采纳")

    check_pass = _draft_check_pass(data)
    human_ok = bool(body.human_ok) if body is not None else False
    if not check_pass and not human_ok:
        raise HTTPException(
            status_code=409,
            detail="本章未过审，须人工确认后才可采纳（确认后重试请带 human_ok=true；采纳后章节状态记为 review/未过审）",
        )

    # 阶段AU · C3 责编终审留痕：4 条勾选不强制阻断，但必须写进草稿 meta 并读回（T3）。
    raw_review = body.final_review if body is not None and isinstance(body.final_review, dict) else {}
    review_items = {key: bool(raw_review.get(key, False)) for key, _ in FINAL_REVIEW_ITEMS}
    adoption_review = {
        "recorded_at": datetime.now().isoformat(timespec="seconds"),
        "human_ok": human_ok,
        "items": review_items,
        "provided": [key for key, _ in FINAL_REVIEW_ITEMS if key in raw_review],
        "checked_count": sum(1 for v in review_items.values() if v),
        "all_checked": all(review_items.values()),
    }
    data["adoption_review"] = adoption_review
    meta_text = json.dumps(data, ensure_ascii=False, indent=2)
    dpath.write_text(meta_text, encoding="utf-8", newline="\n")
    try:
        back = json.loads(dpath.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:  # T3 读回校验
        raise HTTPException(status_code=500, detail=f"终审记录读回失败：{e}") from e
    if back.get("adoption_review") != adoption_review:
        raise HTTPException(status_code=500, detail="终审记录写入后读回不一致")

    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()

    rel = ch.rel_path if ch else f"chapters/第{number:02d}章.md"
    target = safe_join(root, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    # 写前备份（命名与 chapters.py 保存同口径：第NN章.<ts>.md.bak）。
    # P2-06：目标 0 字节时不生成 .bak（空备份没有信息量）；非空时 .bak 字节数
    # 必须等于原文件，读完即校验，不允许写出 0 字节备份。
    old_bytes = target.read_bytes() if target.is_file() else b""
    if target.is_file() and target.stat().st_size > 0:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        bak = target.with_name(f"{target.stem}.{ts}{target.suffix}.bak")
        bak.write_bytes(old_bytes)
        if bak.stat().st_size != len(old_bytes):
            raise HTTPException(status_code=500, detail="备份字节数与原文件不一致")
    target.write_text(text, encoding="utf-8", newline="\n")
    if target.read_text(encoding="utf-8") != text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")

    if ch is None:
        title = data.get("title", "")
        if not title:
            try:
                from server.routers.chapters import _title_from_outline
                title = _title_from_outline(root, number)
            except Exception:
                title = ""
        ch = Chapter(book_id=book_id, number=number, title=title, rel_path=rel,
                     md5="", word_count=llm_service.word_count(text))
        session.add(ch)
    else:
        ch.word_count = llm_service.word_count(text)
    # 审查 P3（#18）：采纳只改字数、md5 陈旧，要等重启对账才修。这里同步写回。
    ch.md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
    # A10：Chapter.status 唯一业务写点——过审 sealed；人工放行的未过审稿 review。
    ch.status = "sealed" if check_pass else "review"
    await session.commit()

    # 正文落盘后立刻重建档案并同步资产索引：下一章装配要用
    # chapter_continuity / chapter_cast / character_state；不刷新的话，
    # 一键下一章只能退到“上一章开头 600 字”，设定面板也仍是一片 0。
    archive: dict = {}
    assets_sync: dict = {}
    ledger_sync: dict = {}
    try:
        from server.services.archive_build_service import build_archive
        from server.services.canon_sync import sync_assets

        archive = build_archive(root)
        assets_sync = await sync_assets(session, book)
    except Exception as e:  # noqa: BLE001
        archive = {"ok": False, "error": str(e)[:300]}
        assets_sync = {"ok": False, "error": str(e)[:300]}

    # 2026-12-19 A2/A9：数值总账/时间线唯一实现是 chapter_archive（支持中文数字）。
    # build_archive 不再写这两份文件；采纳时按成稿正文兜底同步（幂等），
    # scene_sim 路径先前写好的不会被覆盖为空，老草稿路径也能生成。
    try:
        from server.services.chapter_archive import sync_ledger, sync_timeline

        lg = sync_ledger(root, number, text=text)
        tl = sync_timeline(root, number, text=text)
        ledger_sync = {"ledger": lg, "timeline": tl}
        if isinstance(archive, dict):
            files = list(archive.get("files") or [])
            for _rel in ("canon/数值总账.json", "canon/时间线.json"):
                if _rel not in files:
                    files.append(_rel)
            archive["files"] = files
            counts = archive.get("counts")
            if isinstance(counts, dict):
                counts["numeric_ledger"] = int(lg.get("items") or 0)
                counts["time_marks"] = int(tl.get("chapters") or 0)
    except Exception as e:  # noqa: BLE001
        ledger_sync = {"ok": False, "error": str(e)[:300]}

    # 2026-12-19 阶段9 D：伏笔状态机随采纳章号推进（唯一入口 chapter_archive.sync_foreshadow_state）。
    # 真源 canon/伏笔.json 更新 status；build_archive 的派生快照 canon/foreshadow.json 镜像 status。
    # 幂等，不回退；失败不影响采纳主流程。
    foreshadow_sync: dict = {}
    try:
        from server.services.chapter_archive import sync_foreshadow_state

        foreshadow_sync = sync_foreshadow_state(root, number)
    except Exception as e:  # noqa: BLE001
        foreshadow_sync = {"ok": False, "error": str(e)[:300]}

    # 正文采纳后再写角色记忆：未采纳的草稿不能污染下一章的角色认知。
    memory: dict = {}
    try:
        ss = data.get("scene_sim") or {}
        events_rel = str(ss.get("events_path") or "")
        if events_rel:
            events_path = safe_join(root, events_rel)
            if events_path.is_file():
                events_doc = json.loads(events_path.read_text(encoding="utf-8"))
                from server.services.scene_sim_service import write_character_memory_from_events

                memory = write_character_memory_from_events(root, number, events_doc)
    except Exception as e:  # noqa: BLE001
        memory = {"ok": False, "error": str(e)[:300]}

    # 2026-12-11 修 bug1：采纳路径补新实体回写。
    # 原先只有 scene_sim 内部跑 promote_to_pending，多角色场景模拟关掉时新命名角色
    # 零留痕（实测第 4 章「吴贴书」），只能手改 characters.json → 绕过门禁。
    # 现在采纳后：① events 有就回写候选；② 再从成稿正文扫疑似新角色。
    # 两路都只写 canon/待确认实体.json，正式卡仍只能由人调 promote 建。
    new_entities: dict = {}
    try:
        from server.services.entity_promotion import pending_from_text, promote_to_pending

        ev = promote_to_pending(root, number)
        tx = pending_from_text(root, number, text)
        new_entities = {
            "from_events": {"ok": ev.get("ok"), "added": ev.get("added", 0),
                            "error": ev.get("error", "")},
            "from_text": {"ok": tx.get("ok"), "added": tx.get("added", 0),
                          "names": [c["name"] for c in (tx.get("candidates") or [])],
                          "error": tx.get("error", "")},
        }
    except Exception as e:  # noqa: BLE001
        new_entities = {"ok": False, "error": str(e)[:300]}

    # 2026-12-11 修 bug2：字数超上限不静默采纳（人工采纳仍允许，但必须回报）。
    from server.prompting.style_library import QUANT as _QUANT

    _han = llm_service.word_count(text)
    _over = _han > int(_QUANT["chapter_words_hi"])
    length_warning = (
        f"正文 {_han} 汉字，超单章上限 {_QUANT['chapter_words_hi']}，已采纳但记为超长（P1 口径）"
        if _over else ""
    )

    # 阶段AW：硬事实卡人工确认落盘（不传不写；传了空列表也写空，留“查过但未选”痕）
    confirmed_facts_result: dict = {"ok": True, "skipped": True}
    if body is not None and body.confirmed_facts is not None:
        from server.services.confirmed_facts_service import save_confirmed_facts

        try:
            confirmed_facts_result = save_confirmed_facts(
                root, number, [it.model_dump() for it in body.confirmed_facts],
            )
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"硬事实卡写入失败：{str(e)[:200]}") from e

    return {"ok": True, "adopted_to": rel, "word_count": ch.word_count, "chapter": number,
            "check_pass": check_pass, "status": ch.status,
            "adoption_review": adoption_review,
            "confirmed_facts": confirmed_facts_result,
            "archive": archive, "assets_sync": assets_sync,
            "ledger_sync": ledger_sync, "foreshadow_sync": foreshadow_sync,
            "character_memory": memory,
            "new_entities": new_entities,
            "words_over_limit": _over, "length_warning": length_warning}


@router.get("/{book_id}/chapters/{number}/confirmed-facts/proposal")
async def confirmed_facts_proposal(
    book_id: str,
    number: int,
    name: str = "",
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """硬事实卡候选（阶段AW）：只读，不写盘、不调模型。

    name 可传草稿文件名（如 ch02_xxx.json），采纳前按草稿正文抽取；
    不传则优先读正式章，没有正式章再退回本章最新草稿。
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    from server.services.confirmed_facts_service import proposal_for_root

    return proposal_for_root(root, number, draft_name=name)


@router.post("/{book_id}/chapters/{number}/reader-panel")
async def reader_panel_route(
    book_id: str,
    number: int,
    body: dict,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读者评审团：只评测不返工。

    body 可选：
      - text: 要评测的正文（不传则读正式章，只读）
      - model: 指定模型（默认走 qc 角色解析）
    """
    book = await _own_book(book_id, user, session)
    from server.services import llm_service, reader_panel

    text = str((body or {}).get("text") or "")
    if not text.strip():
        # 只读正式章，绝不写回
        ch = (await session.execute(
            select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number)
        )).scalar_one_or_none()
        if ch is None:
            raise HTTPException(status_code=404, detail="章节不存在")
        target = safe_join(Path(book.content_root), ch.rel_path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="章节正文文件不存在")
        text = _read(target)
    if not text.strip():
        raise HTTPException(status_code=400, detail="正文为空，无法评测")

    model = str((body or {}).get("model") or "") or await llm_service.resolve_model_for_role(user.id, "qc")
    report = reader_panel.run_reader_panel(
        text, number, Path(book.content_root), model=model)
    if not report.get("ok"):
        raise HTTPException(status_code=500, detail=str(report.get("error"))[:300])
    return report


@router.get("/{book_id}/chapters/{number}/reader-contract")
async def get_reader_contract(
    book_id: str,
    number: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读已落盘的读者契约（给写手/前端看，不改正文）。"""
    book = await _own_book(book_id, user, session)
    p = safe_join(Path(book.content_root), "canon/读者反馈.json")
    if not p.is_file():
        return {"ok": True, "exists": False, "contract": [], "note": "尚未跑过读者评审团"}
    try:
        d = json.loads(_read(p))
    except Exception:
        return {"ok": False, "error": "读者反馈.json 解析失败"}
    return {"ok": True, "exists": True,
            "contract": d.get("reader_contract") or [],
            "gate_candidates": d.get("gate_candidates") or [],
            "highlights": d.get("highlights") or [],
            "continue_ratio": d.get("continue_ratio"),
            "generated_at": d.get("generated_at")}


@router.post("/{book_id}/drafts/diff")
async def diff_two_drafts(
    book_id: str,
    body: dict,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """对比两份草稿（或草稿 vs 当前正文）。

    body: {"old": "ch01_xxx.json" | "chapters/第01章.md", "new": "ch01_yyy.json"}
    两个都可以是 drafts/ 下的草稿名，或 chapters/ 下的正文章节路径。
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    def _load_text(spec: str) -> tuple[str, str]:
        spec = str(spec or "").strip().replace("\\", "/")
        if not spec:
            return "", ""
        if spec.startswith("chapters/"):
            f = safe_join(root, spec)
            return (_read(f), spec) if f.is_file() else ("", spec)
        name = spec if spec.startswith("drafts/") else f"drafts/{spec}"
        f = safe_join(root, name)
        if not f.is_file():
            return "", name
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            return str(d.get("text") or ""), name
        except Exception:
            return "", name

    old_text, old_src = _load_text(body.get("old") or "")
    new_text, new_src = _load_text(body.get("new") or "")
    if not old_text and not new_text:
        raise HTTPException(status_code=400, detail="两版都读不到内容（检查草稿名或章节路径）")

    from server.services.prose_diff import diff_paragraphs
    result = diff_paragraphs(old_text, new_text)
    return {"ok": True, "old_source": old_src, "new_source": new_src, **result}


@router.post("/{book_id}/drafts/merge")
async def merge_draft_segments(
    book_id: str,
    body: dict,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """按逐段选择结果合成一份新草稿（不覆盖任何已有文件）。

    body: {"old": "...", "new": "...", "keep": {"changed:3": "old", ...}, "save_as": "ch01_merged.json"}
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    def _load_text(spec: str) -> str:
        spec = str(spec or "").strip().replace("\\", "/")
        if spec.startswith("chapters/"):
            f = safe_join(root, spec)
            return _read(f) if f.is_file() else ""
        name = spec if spec.startswith("drafts/") else f"drafts/{spec}"
        f = safe_join(root, name)
        if not f.is_file():
            return ""
        try:
            return str(json.loads(f.read_text(encoding="utf-8")).get("text") or "")
        except Exception:
            return ""

    old_text = _load_text(body.get("old") or "")
    new_text = _load_text(body.get("new") or "")
    from server.services.prose_diff import diff_paragraphs, merge_paragraphs

    diff = diff_paragraphs(old_text, new_text)
    merged = merge_paragraphs(diff["rows"], body.get("keep") or {})

    save_as = str(body.get("save_as") or "").strip()
    if not save_as:
        from datetime import datetime as _dt
        save_as = f"ch_merged_{_dt.now().strftime('%Y%m%d_%H%M%S')}.json"
    if not save_as.startswith("drafts/"):
        save_as = f"drafts/{save_as}"
    target = safe_join(root, save_as)
    payload = {
        "chapter": 0,
        "text": merged,
        "words": len(re.findall(r"[\u4e00-\u9fff]", merged)),
        "instruction": "逐段合并",
        "created_at": __import__("datetime").datetime.now().isoformat(),
        "merged_from": [body.get("old"), body.get("new")],
    }
    _write_verified(target, json.dumps(payload, ensure_ascii=False, indent=2))
    return {"ok": True, "saved_to": save_as, "words": payload["words"],
            "summary": diff["summary"]}


class GenerateIn(BaseModel):
    instruction: str = Field(default="", max_length=4000)
    check: bool = True  # 生成后是否跑质检
    # UI 手动点「开始生成」时 true：跳过幂等回放，否则同参数第二次点会回放上一份旧草稿
    force: bool = False
    # 自动修复轮数（0=不修，最多 3）。一键下一章默认 2 轮。
    repair_rounds: int = Field(default=0, ge=0, le=3)
    # 2026-12-13：默认走多角色场景模拟（MiroFish 路线：角色 agent 出回合 →
    # 叙述者合成），单写手只在显式 scene_sim=false 时使用。
    scene_sim: bool = True
    # 阶段18：分层投喂（assemble_lean）开关，默认关，保持现有产品行为不变。
    lean_context: bool = False
    # 阶段24：B 方案章后精修 pass（只改表达不改事实），默认关。
    polish: bool = False
    # 阶段E：流程停点（如 ["check"]）——跑到该步后任务置 paused 等作者确认。
    pause_at: list[str] = Field(default_factory=list)
    # 阶段AS：结构模式默认 onebrain（单脑直出：一次成稿+温度硬校验 0.8+AK/AO 只记 P2 提示）
    structure: str = Field(default="onebrain", max_length=16)


def _structure_for_payload(raw: str) -> dict:
    """阶段AI/AL/AM/AN/AQ/AS：structure 入参校验；默认/空 → onebrain（单脑直出），显式 production/full/minimal 原样传。
    am / an 是独立实验模式（am_service），显式拒绝而不静默回落。"""
    from server.services.structure_mode import (
        STRUCTURE_AM, STRUCTURE_AN, allowed_structure, normalize_structure,
    )

    if not allowed_structure(raw):
        raise HTTPException(status_code=400, detail="structure 只支持 onebrain、production、full、minimal、am 或 an")
    s = normalize_structure(raw)
    if s == STRUCTURE_AM:
        raise HTTPException(status_code=400, detail="structure=am 是复现马良内核实验模式，请用 am_service 独立调用；默认生成链路只支持 onebrain、production、full 或 minimal")
    if s == STRUCTURE_AN:
        raise HTTPException(status_code=400, detail="structure=an 是 AM+AK 捉虫实验模式，请用 am_service(with_debug=True) 独立调用；默认生成链路只支持 onebrain、production、full 或 minimal")
    return {"structure": s}


async def _ensure_model_ready(user: User, role: str = "writer") -> None:
    """P1-04：生成前检查是否真有可用模型通道；没有就给人话，而不是“全部档位失败”。"""
    from server.services import llm_service

    ready = await llm_service.generation_readiness(user.id, role)
    if not ready.get("ready"):
        raise HTTPException(status_code=400, detail=ready.get("hint") or "还没有可用的模型通道，请先在设置里配置模型")


@router.post("/{book_id}/chapters/{number}/generate-async")
async def generate_chapter_async(
    book_id: str,
    number: int,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """**异步生成**：入队后立即返回 task_id，后台 worker 真正执行（豆包审查 B-P0）。

    与同步 `/generate` 的区别：
    - 立即返回，HTTP 不再被 LLM 调用阻塞（原来 nginx 600s 超时会切断请求）
    - 进度/断点写进 DB，前端轮询 `GET /api/tasks/{id}` 看 step/progress
    - 可取消：`POST /api/tasks/{id}/cancel`
    - 失败/超时自动释放幂等键，可重试
    """
    from server.services import task_worker

    _register_runners_once()  # 懒注册（幂等）：确保 runner 在，不依赖 lifespan
    task_worker.start_worker()  # 懒启动（幂等）：保证有消费端
    await _own_book(book_id, user, session)

    # 额度闸门：在入队前拦，避免任务列表里多一条"额度不足"的红记录
    from server.services import quota_service

    await quota_service.assert_quota(session, user)

    # 审查 P3（#17）：空指令 + 装配内容不足时，原来会先建一条任务再在 worker 里失败，
    # 任务列表里平白多一条红记录。这里在入队前拦掉，直接给可操作提示。
    if not (body.instruction or "").strip():
        pre = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
        # 风格范式是全书常驻材料，不能拿它冒充“本章有输入”；
        # 只有风格、没有章纲/设定/上文时仍按空输入拦下。
        usable = sum(
            len(str(p.get("text") or ""))
            for p in (pre.get("parts") or [])
            if not str(p.get("label") or "").startswith("风格范式与正面样本")
        )
        if usable < 100:
            raise HTTPException(
                status_code=400,
                detail="本章没有可写的输入：既没有章纲卡/设定/上文，也没有给指令。"
                       "先在生成框里写一句（写什么、什么风格、结尾留什么钩子），或先补章纲卡。",
            )
    # 先校验用户输入，再校验模型通道；空输入不该被“没选模型”盖住。
    await _ensure_model_ready(user, "writer")

    # 幂等：同样请求已成功过 → 直接回放
    from server.services import idempotency_service as idem

    ctx_for_key = {"parts": [{"label": "instr", "text": body.instruction or ""}]}
    idem_key = idem.compute_key(book_id, number, body.instruction or "", "", ctx_for_key)
    if body.force:
        # 用户明确要重新生成：加时间戳绕开旧缓存，避免「再点一次还是上一份稿」
        idem_key = f"{idem_key}:force:{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
    hit = idem.replay(idem_key)
    if hit is not None and hit.get("status") == "succeeded":
        hit["ok"] = True
        hit["note"] = "命中幂等缓存，回放首次结果"
        return hit

    r = await task_worker.submit_async(
        "generate_chapter",
        book_id,
        {"user_id": user.id, "chapter": number, "book_id": book_id,
         "instruction": body.instruction or "", "idem_key": idem_key,
         "repair_rounds": body.repair_rounds,
         "scene_sim": bool(body.scene_sim),
         "lean_context": bool(body.lean_context),
         "polish": bool(body.polish),
         "pause_at": [str(x) for x in (body.pause_at or [])],
         **_structure_for_payload(body.structure)},
        timeout_s=900,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=429, detail=r.get("error") or "任务提交失败")
    return {"ok": True, "task_id": r["task_id"],
            "poll": f"/api/tasks/{r['task_id']}",
            "note": "已入队，后台执行。轮询 poll 地址看进度；可 POST /api/tasks/{id}/cancel 取消"}


@router.post("/{book_id}/chapters/{number}/scene-sim")
async def generate_scene_sim_async(
    book_id: str,
    number: int,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """场景模拟生成入口：与 /generate-async 共用草稿/质检/机检/采纳链路。

    显式独立路由，避免默认一次性生成被悄悄换掉；前端/脚本可单独调用。
    """
    body = GenerateIn(
        instruction=body.instruction,
        check=body.check,
        force=body.force,
        repair_rounds=body.repair_rounds,
        scene_sim=True,
        lean_context=body.lean_context,
        polish=body.polish,
        pause_at=body.pause_at,
        structure=body.structure,
    )
    return await generate_chapter_async(book_id, number, body, user, session)


@router.post("/{book_id}/next-chapter/generate-async")
async def generate_next_chapter_async(
    book_id: str,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """一键下一章：定位下一章 → 缺卡先自动补章纲卡 → 生成 → 自动修复 → 质检/机检 → 自动写入正文。

    安全边界：
    - 只写“下一章”；下一章已有正文时直接 409，绝不覆盖。
    - 没有章纲卡时自动生成并落盘（1A）；已有卡以人的文件为准，不覆盖。
    - 首稿低于 2200 字自动扩写一次（2A），扩写后仍要重新质检/机检。
    - 自动写入走 adopt_draft 同一套备份/读回逻辑；写入前会再检查一次。
    """
    from server.services import task_worker

    _register_runners_once()
    task_worker.start_worker()
    book = await _own_book(book_id, user, session)

    from server.services import quota_service

    await quota_service.assert_quota(session, user)
    await _ensure_model_ready(user, "writer")

    last = (
        await session.execute(
            select(Chapter).where(Chapter.book_id == book_id).order_by(Chapter.number.desc())
        )
    ).scalars().first()
    number = (last.number + 1) if last is not None else 1

    existing = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if existing is not None:
        p = safe_join(Path(book.content_root), existing.rel_path)
        if p.is_file() and p.stat().st_size > 0:
            raise HTTPException(
                status_code=409,
                detail=f"第 {number} 章已经有正文，不能一键覆盖。请先清空/删除这一章，或直接在当前章使用「整章生成」。",
            )

    # 缺章纲卡不再 400：入队后先自动生成卡并落盘（1A）。已有卡一律以人的文件为准。
    root = Path(book.content_root)
    from server.services.chapter_card_service import has_chapter_card

    auto_card = not has_chapter_card(root, number)

    from server.services import idempotency_service as idem

    idem_key = idem.compute_key(book_id, number, body.instruction or "", "", {"next": True})
    if body.force:
        idem_key = f"{idem_key}:force:{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
    hit = idem.replay(idem_key)
    if hit is not None and hit.get("status") == "succeeded" and hit.get("result", {}).get("auto_adopted"):
        hit["ok"] = True
        hit["chapter"] = int(hit.get("result", {}).get("chapter") or number)
        hit["note"] = "命中幂等缓存，回放首次一键下一章结果"
        return hit
    if hit is not None and hit.get("status") == "already_running":
        hit["ok"] = True
        hit["chapter"] = number
        return hit

    r = await task_worker.submit_async(
        "generate_chapter",
        book_id,
        {
            "user_id": user.id,
            "chapter": number,
            "book_id": book_id,
            "instruction": body.instruction or "",
            "idem_key": idem_key,
            "auto_apply": True,
            "auto_card": auto_card,
            "expand_short": True,
            "repair_rounds": body.repair_rounds if body.repair_rounds else 2,
            "scene_sim": bool(body.scene_sim),
            "lean_context": bool(body.lean_context),
            "polish": bool(body.polish),
            **_structure_for_payload(body.structure),
        },
        timeout_s=1200,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=429, detail=r.get("error") or "任务提交失败")
    return {
        "ok": True,
        "task_id": r["task_id"],
        "chapter": number,
        "auto_card": auto_card,
        "expand_short": True,
        "poll": f"/api/tasks/{r['task_id']}",
        "note": (
            f"已入队：第 {number} 章缺章纲卡，先用写作模型自动生成并落盘，再写正文；"
            "生成后自动修复/扩写/质检并写入正文。可在任务列表取消。"
            if auto_card
            else f"已入队：写第 {number} 章，生成后自动修复/扩写/质检并写入正文；可在任务列表取消。"
        ),
    }


@router.post("/{book_id}/chapters/{number}/generate")
async def generate_chapter_route(
    book_id: str,
    number: int,
    body: GenerateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """真跑一次生成：装配 → 调模型 → 落盘草稿 → 质检。

    全过程登记进 tasks（step 级 checkpoint），失败也留下轨迹。
    """
    from server.services import llm_service as _ls

    # 额度闸门：超额直接 402，不装配、不进任务队列、不烧上游
    from server.services import quota_service

    await quota_service.assert_quota(session, user)

    _ls.set_user_context(user.id)  # 让 _chat 读到该用户为各 role 配的温度
    _ls.set_book_context(book_id)
    await _ensure_model_ready(user, "writer")
    from lib.models import Task, TaskEvent
    from server.services import llm_service, idempotency_service as idem

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)

    # 0) 按用户为 writer/qc 配置的模型覆盖默认降级链
    writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
    qc_model = await llm_service.resolve_model_for_role(user.id, "qc")

    # 0b) 装配（幂等 key 依赖上下文全文，须先算出来）
    ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
    idem_key = idem.compute_key(book_id, number, body.instruction, writer_model, ctx)

    # 0c) 幂等闸门：同样请求重复提交 → 回放首次结果，不重复烧 LLM（T1 代码级）
    #     per-key 锁包住"检查→执行→记账"，杜绝并发双提交。
    with idem.key_lock(idem_key):
        hit = idem.replay(idem_key)
        if hit is not None:
            hit["ok"] = hit.get("status") == "succeeded"
            if hit["ok"]:
                hit["note"] = "命中幂等缓存，回放首次生成结果（未重复调用模型）"
            return hit

        # 1) 建任务
        task = Task(kind="generate_chapter", book_id=book_id, payload=json.dumps(
            {"chapter": number, "idem_key": idem_key}, ensure_ascii=False),
            status="running", step="plan", progress=5)
        session.add(task)
        await session.flush()
        session.add(TaskEvent(task_id=task.id, message=f"开始生成第 {number} 章"))
        await session.commit()
        await session.refresh(task)
        tid = task.id

        # 标记 running（执行中同样请求再进来 → already_running，不重复建任务）
        idem.remember(idem_key, "running", tid)
        ckpt: dict = {"chapter": number, "task": tid, "idem_key": idem_key}

        try:
            ckpt["context_bytes"] = ctx["total_bytes"]
            ckpt["context_missing"] = ctx["missing"]
            await _set_step(session, tid, "plan", 20, ckpt, f"装配完成：{ctx['total_bytes']}B，缺 {len(ctx['missing'])} 项")

            # 3) 调模型（只走多角色场景模拟；单写手整章生成已删除）
            from server.services import scene_sim_service

            session.add(TaskEvent(task_id=tid, message="场景模拟：拆场 → 角色回合 → 叙述者合成…"))
            await session.commit()
            gen = scene_sim_service.run_scene_sim(
                ctx, root, number, instruction=body.instruction, model=writer_model)
            if not gen.get("ok"):
                await _set_step(session, tid, "draft", 40, ckpt, f"生成失败：{gen.get('error')}")
                t = (await session.execute(select(Task).where(Task.id == tid))).scalar_one()
                t.status = "failed"
                t.error = str(gen.get("error"))[:800]
                await session.commit()
                idem.remember(idem_key, "failed", tid, error=gen.get("error") or "生成失败")
                return {"ok": False, "task_id": tid, "error": gen.get("error")}

            text = gen["text"]
            ckpt.update({
                "model": gen.get("model"),
                "tier": gen.get("tier"),
                "degraded": gen.get("degraded"),
                "words": llm_service.word_count(text),
                "completion_tokens": gen.get("completion_tokens"),
            })
            await _set_step(session, tid, "draft", 65, ckpt,
                            f"生成完成：{ckpt['words']} 字（{gen.get('model')}）")

            # 4) 落盘草稿
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            rel = f"drafts/ch{number:02d}_{ts}.json"
            payload = {
                "chapter": number,
                "text": text,
                "instruction": body.instruction,
                "model": gen.get("model"),
                "tier": gen.get("tier"),
                "degraded": gen.get("degraded"),
                "created_at": datetime.now().isoformat(),
                "task_id": tid,
                "context_bytes": ctx["total_bytes"],
                "context_missing": ctx["missing"],
            }
            llm_service.save_draft_file(root, rel, payload)
            ckpt["draft"] = rel
            await _set_step(session, tid, "draft", 75, ckpt, f"草稿已落盘：{rel}")

            # 5) 质检
            check: dict = {}
            if body.check:
                check = llm_service.check_chapter(ctx, text, model=qc_model)
                ckpt["check"] = {
                    "ok": check.get("ok"), "pass": check.get("pass"),
                    "p1": check.get("p1_count"), "p2": check.get("p2_count"),
                    "beats": check.get("scene_beats_covered"),
                }
                payload["check"] = check
                llm_service.save_draft_file(root, rel, payload)
                await _set_step(session, tid, "check", 90, ckpt,
                                f"质检：{'通过' if check.get('pass') else '未通过'}"
                                f"（P1 {check.get('p1_count', '?')} / P2 {check.get('p2_count', '?')}）")
            else:
                await _set_step(session, tid, "check", 90, ckpt, "跳过质检")

            # 5b) 机检闸门（engine 现成判据）
            gates: dict = {}
            try:
                from server.services import gate_service
                task_card = next((p["text"] for p in ctx.get("parts", []) if p["label"].startswith("章纲卡")), "")
                baseline = next((p["text"] for p in ctx.get("parts", []) if p["label"].startswith("文风")), "")
                gates = gate_service.run_all(text=text, task=task_card, book_dir=root,
                                             book_slug=book.slug, baseline=baseline,
                                             chapter=number)
                payload["gates"] = gates
                llm_service.save_draft_file(root, rel, payload)
                gate_items = gate_service.collect_issues(gates)
                p1g = sum(1 for i in gate_items if i["level"] == "P1")
                p0g = sum(1 for i in gate_items if i["level"] == "P0")
                ckpt["gates"] = {
                    "available": gates.get("all_available"), "p1": p1g, "p0": p0g,
                    "items": len(gate_items), "problems": gates.get("problems", []),
                }
                await _set_step(session, tid, "check", 95, ckpt,
                                f"机检：8 项共 {len(gate_items)} 条（P0 {p0g} / P1 {p1g}）"
                                + (f"，异常：{';'.join(gates.get('problems', []))}" if gates.get("problems") else ""))
            except Exception as e:
                ckpt["gates"] = {"error": str(e)[:200]}
                await _set_step(session, tid, "check", 95, ckpt, f"机检异常：{str(e)[:80]}")

            # 6) 完成（不自动采纳进正文，采纳是人的决定）
            t = (await session.execute(select(Task).where(Task.id == tid))).scalar_one()
            t.status = "succeeded"
            t.step = "commit"
            t.progress = 100
            t.result = rel
            t.checkpoint = json.dumps(ckpt, ensure_ascii=False)
            session.add(TaskEvent(task_id=tid, message="生成完成，草稿待采纳"))
            await session.commit()

            result_payload = {
                "ok": True,
                "task_id": tid,
                "draft": rel,
                "words": ckpt["words"],
                "model": gen.get("model"),
                "degraded": gen.get("degraded"),
                "check": {
                    "pass": check.get("pass"), "p1_count": check.get("p1_count"),
                    "p2_count": check.get("p2_count"), "summary": check.get("summary"),
                    "issues": check.get("issues", [])[:10],
                } if check else None,
                "gates": gates,
                "note": "草稿已落盘，需人工确认后采纳进正文",
            }
            # 记账：供重复提交回放
            idem.remember(idem_key, "succeeded", tid, result=result_payload)
            return result_payload

        except Exception as e:  # 任何异常都落到任务里，不留黑盒
            t = (await session.execute(select(Task).where(Task.id == tid))).scalar_one_or_none()
            if t is not None:
                t.status = "failed"
                t.error = str(e)[:800]
                session.add(TaskEvent(task_id=tid, message=f"异常：{e}"))
                await session.commit()
            idem.remember(idem_key, "failed", tid, error=str(e))
            return {"ok": False, "task_id": tid, "error": str(e)[:400]}


@router.get("/{book_id}/drafts/{name}")
async def read_draft(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读一个草稿的全文（含质检结果）。"""
    book = await _own_book(book_id, user, session)
    p = safe_join(Path(book.content_root), f"drafts/{name}")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="草稿不存在")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"草稿格式错误：{e}") from e
    return {"ok": True, "draft": data}


@router.get("/{book_id}/drafts/{name}/annotations")
async def draft_annotations(
    book_id: str,
    name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """草稿的 P2 旁注（阶段AU · C3）：采纳前在终审对话框里看自动标出的定位提示。

    只读：不写盘、不改草稿、不阻断采纳。
    """
    book = await _own_book(book_id, user, session)
    clean = Path(name).name
    if not clean.endswith(".json"):
        raise HTTPException(status_code=400, detail="草稿名不合法")
    p = safe_join(Path(book.content_root), f"drafts/{clean}")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="草稿不存在")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"草稿格式错误：{e}") from e
    text = str(data.get("text") or "")
    number = int(data.get("chapter") or 1)
    from server.services.manuscript_annotations import run_annotations

    out = run_annotations(text, chapter_number=number)
    out.update({"draft": clean, "chapter": number, "chars": len(text)})
    return out


class ContinueIn(BaseModel):
    intent: str = Field(default="continue", max_length=80)
    cursor: int = Field(default=0, ge=0)  # 光标在正文中的字符偏移（前端 textarea.selectionStart）
    before: str = Field(default="", max_length=20000)  # 光标前文本（含）
    after: str = Field(default="", max_length=20000)  # 光标后文本
    count: int = Field(default=3, ge=2, le=3)
    instruction: str = Field(default="", max_length=2000)


@router.post("/{book_id}/chapters/{number}/continue")
async def continue_at_cursor_route(
    book_id: str,
    number: int,
    body: ContinueIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """光标级定向续写：装配本章上下文 + 光标前后段 → 2-3 候选。

    不写任何文件、不改正文（T1：候选必须人工确认插入、人工保存）。
    """
    from server.services import llm_service

    await _own_book(book_id, user, session)  # 鉴权：确认是本人的书
    from server.services import quota_service

    await quota_service.assert_quota(session, user)  # 额度：超额不烧上游
    await _ensure_model_ready(user, "writer")

    # 校验 before/after 与 cursor 自洽（防前端乱传导致上下文错位）
    before = body.before
    after = body.after
    if len(before) != body.cursor:
        # 传了 cursor 但长度不符，以 cursor 为准从 before 截/补（保守：只截不补）
        before = before[: body.cursor]

    ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
    writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
    result = llm_service.continue_at_cursor(
        ctx,
        intent=body.intent,
        before=before,
        after=after,
        count=body.count,
        instruction=body.instruction,
        model=writer_model,
    )
    result["chapter"] = number
    result["cursor"] = len(before)
    return result


REWRITE_MAX_SELECTED = 2000      # 选中段上限（字）

REWRITE_MAX_INSTRUCTION = 200    # 改写要求上限（字）

REWRITE_MAX_OUTPUT_FLOOR = 4000  # 改写输出长度下限阈值（防整章返回）

_TEXT_TASKS = {
    "deai": (
        "你是小说编辑。对下面这段正文做「去 AI 味」处理：\n"
        "- 只做减法，不改剧情、不加新情节、不改人物设定\n"
        "- 删掉模板化套话（如「仿佛」「似乎」「不禁」「缓缓」「空气仿佛凝固」这类高频词）\n"
        "- 删掉空泛总结句、抒情拔高句\n"
        "- 保留原文信息量与叙事节奏\n"
        "直接输出改后的正文，不要解释、不要加前后缀。\n\n正文：\n{text}"
    ),
    "title": (
        "你是小说编辑。为下面这段正文起一个章节标题：\n"
        "- 6–12 个汉字，有画面感，不剧透关键转折\n"
        "- 不要「第X章」前缀，不要书名号\n"
        "- 只输出标题本身，不要任何解释\n\n正文：\n{text}"
    ),
    "custom": "{instruction}\n\n正文：\n{text}",
}

class TextTaskIn(BaseModel):
    kind: str = Field(default="custom", max_length=32)  # deai | title | custom | rewrite_selection
    text: str = Field(default="", max_length=60000)
    instruction: str = Field(default="", max_length=2000)
    # 选中段改写专用：选区前后文（只供模型理解，不许改写）
    before: str = Field(default="", max_length=2000)
    after: str = Field(default="", max_length=2000)


@router.post("/{book_id}/ai/text-task")
async def ai_text_task(
    book_id: str,
    body: TextTaskIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """通用 AI 文本处理：去AI味 / 生成标题 / 自定义指令 / 选中段局部改写。

    **不写文件**（T1：结果返回给前端，人确认后自己保存）。
    局部改写复用本路由（kind=rewrite_selection），不另造 /rewrite 平行接口。
    """
    from server.services import llm_service, quota_service

    await _own_book(book_id, user, session)

    selected = body.text.strip()
    if body.kind == "rewrite_selection":
        # 边界口径对齐任务卡 DB-02 §3.2：一律 400 + 人话
        if not selected:
            raise HTTPException(status_code=400, detail="选中段为空，无法改写")
        if len(selected) > REWRITE_MAX_SELECTED:
            raise HTTPException(
                status_code=400,
                detail=f"选中段过长（{len(selected)} 字，上限 {REWRITE_MAX_SELECTED} 字），请分段改写",
            )
        if len(body.instruction or "") > REWRITE_MAX_INSTRUCTION:
            raise HTTPException(
                status_code=400,
                detail=f"改写要求过长（{len(body.instruction)} 字，上限 {REWRITE_MAX_INSTRUCTION} 字），请精简后再试",
            )
    elif not selected:
        raise HTTPException(status_code=400, detail="正文为空")

    await quota_service.assert_quota(session, user)

    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book_id)
    # 复用已有角色（不做改写专用角色，避免改动角色体系）
    role = "writer"
    model = await llm_service.resolve_model_for_role(user.id, role)
    temp = await llm_service.resolve_temperature_for_role(user.id, role)

    if body.kind == "rewrite_selection":
        asset = get_prompt("rewrite.selection")
        prompt = asset.render(
            selected=selected,
            before=(body.before or "").strip() or "（无）",
            after=(body.after or "").strip() or "（无）",
            instruction=(body.instruction or "").strip() or "按你的判断改写这一段，保持原意与口吻",
        )
        t0 = time.perf_counter()
        r = llm_service._chat(role, [{"role": "user", "content": prompt}],
                              max_tokens=4000, model=model, allow_web=False,
                              temperature=temp)
        if not r.get("ok"):
            raise HTTPException(status_code=502, detail=f"改写失败：{r.get('error') or '模型无返回'}")
        out = llm_service.strip_code_fence(r.get("text") or "")
        if not out:
            raise HTTPException(status_code=502, detail="改写失败：模型返回为空，请重试")
        # 不允许整章返回：输出规模明显超出选中段时判异常，不静默把整章回给前端
        if len(out) > max(REWRITE_MAX_OUTPUT_FLOOR, len(selected) * 3 + 200):
            raise HTTPException(
                status_code=502,
                detail="模型返回内容异常（疑似整章输出），请缩小选区后重试",
            )
        return {
            "ok": True, "kind": body.kind, "text": out,
            "model": r.get("model"), "tier": r.get("tier_used"),
            "latency": round(time.perf_counter() - t0, 1),
            "prompt": _prompt_meta(asset),
            "note": "未写正文；是否采纳由人确认",
        }

    tpl = _TEXT_TASKS.get(body.kind)
    if tpl is None:
        raise HTTPException(status_code=400, detail=f"不支持的任务类型：{body.kind}")
    prompt = tpl.format(text=body.text[:40000], instruction=body.instruction or "按你的判断处理这段正文")

    if body.kind == "deai" and temp is None:
        temp = 0.3  # 去AI味要低温，减少模型自己发挥
    r = llm_service._chat(role, [{"role": "user", "content": prompt}],
                          max_tokens=8000, model=model, allow_web=False,
                          temperature=temp)
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=r.get("error") or "AI 处理失败")
    out = (r.get("text") or "").strip()
    return {"ok": True, "kind": body.kind, "text": out,
            "model": r.get("model"), "tier": r.get("tier_used")}


