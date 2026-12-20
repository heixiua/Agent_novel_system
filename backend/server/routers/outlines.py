"""大纲：总纲 / 卷纲 / 卷弧 / 章纲卡（文件真源，CRUD + 结构解析）。

设计要点：
- 内容在 `library/<book>/outlines/` 的 md 文件，DB 不存正文（地基规则3）
- 路径走 safe_join（地基规则4）
- 写入必须读回（T3）
- 章纲卡额外解析成结构化字段（章节作用/梗概/规则/场景拍/伏笔/元数据），前端直接渲染
"""
from __future__ import annotations

import re
import shutil
import time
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

OUTLINE_SUBDIRS = ("01_大纲与规划", "02_章纲卡")

# 大纲大类判定（按文件名/目录）
KIND_RULES: list[tuple[str, str]] = [
    (r"总纲", "master"),        # 全书总纲
    (r"卷纲", "volume"),        # 卷纲
    (r"卷弧", "arc"),           # 卷弧
    (r"细纲", "detail"),        # 细纲
    (r"02_章纲卡/", "card"),    # 章纲卡
    (r"世界观", "worldview"),
    (r"任务卡", "task"),
]

CARD_SECTIONS = ["章节作用", "章节梗概", "章节总结", "硬规则", "规则与规矩", "场景拍", "伏笔", "元数据", "写手交付"]


class OutlineIn(BaseModel):
    rel_path: str = Field(min_length=1, max_length=500, description="相对 outlines/ 的路径")
    text: str = ""


class OutlinePatch(BaseModel):
    text: str | None = None
    new_name: str | None = Field(default=None, max_length=200)


def _kind(rel: str) -> str:
    for pat, kind in KIND_RULES:
        if re.search(pat, rel):
            return kind
    return "other"


def _outline_root(book: Book) -> Path:
    return Path(book.content_root) / "outlines"


def _md5(text: str) -> str:
    import hashlib

    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _backup_if_nonempty(path: Path) -> Path | None:
    """写前备份：源文件存在且非空才复制；0 字节/不存在不产 .bak（P2-06 口径）。"""
    if not path.is_file() or path.stat().st_size <= 0:
        return None
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    bak = path.with_name(f"{path.name}.{ts}.bak")
    shutil.copy2(path, bak)
    return bak


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


def parse_card(text: str) -> dict:
    """把章纲卡 md 解析成结构化字段（供前端流式渲染）。

    返回：{ big_title, sections: [{title, body}], beats: [{title, budget, body}] }
    """
    # 大标题：# 章纲卡 · 第01章《公堂》...
    big = ""
    m = re.search(r"^#\s+(.+)$", text, re.M)
    if m:
        big = m.group(1).strip()

    sections: list[dict] = []
    beats: list[dict] = []

    # 按 ## 切段
    marks = [(mm.start(), mm.group(1).strip()) for mm in re.finditer(r"^##\s+(.+)$", text, re.M)]
    for i, (pos, title) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        body = text[pos:end]
        body = re.sub(r"^##\s+.+$", "", body, count=1, flags=re.M).strip()

        if "场景拍" in title:
            # 场景拍内部按 ### 拆拍
            bmarks = [(bm.start(), bm.group(1).strip()) for bm in re.finditer(r"^###\s+(.+)$", body, re.M)]
            for j, (bpos, btitle) in enumerate(bmarks):
                bend = bmarks[j + 1][0] if j + 1 < len(bmarks) else len(body)
                bbody = body[bpos:bend]
                bbody = re.sub(r"^###\s+.+$", "", bbody, count=1, flags=re.M).strip()
                budget_m = re.search(r"（约\s*(\d+)\s*字）", btitle)
                budget = int(budget_m.group(1)) if budget_m else None
                clean_title = re.sub(r"（约\s*\d+\s*字）", "", btitle).strip()
                beats.append({"title": clean_title, "budget": budget, "body": bbody})
            sections.append({"title": title, "body": body, "is_beats": True})
        else:
            sections.append({"title": title, "body": body, "is_beats": False})

    return {"big_title": big, "sections": sections, "beats": beats}


def _item(book: Book, p: Path) -> dict:
    root = _outline_root(book)
    rel = p.relative_to(root).as_posix()
    st = p.stat()
    return {
        "rel_path": rel,
        "name": p.name,
        "kind": _kind(rel),
        "bytes": st.st_size,
        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(),
    }


@router.get("/{book_id}/outlines")
async def list_outlines(
    book_id: str,
    kind: str | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出书内大纲文件与分类计数，可按 kind 过滤。"""
    book = await _own_book(book_id, user, session)
    root = _outline_root(book)
    if not root.is_dir():
        return {"ok": True, "items": [], "counts": {}}

    items = [_item(book, p) for p in sorted(root.rglob("*.md"))]
    if kind:
        items = [it for it in items if it["kind"] == kind]

    counts: dict[str, int] = {}
    for it in items:
        counts[it["kind"]] = counts.get(it["kind"], 0) + 1
    return {"ok": True, "items": items, "counts": counts}


@router.get("/{book_id}/outlines/read")
async def read_outline(
    book_id: str,
    rel_path: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读取指定大纲文件正文与 md5，卡片类附解析结果。"""
    book = await _own_book(book_id, user, session)
    path = safe_join(_outline_root(book), rel_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="大纲文件不存在")
    text = path.read_text(encoding="utf-8", errors="replace")
    result: dict = {
        "ok": True,
        "rel_path": rel_path,
        "kind": _kind(rel_path),
        "text": text,
        "md5": _md5(text),
    }
    if result["kind"] == "card":
        result["card"] = parse_card(text)
    return result


@router.post("/{book_id}/outlines")
async def create_outline(
    book_id: str,
    body: OutlineIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """新增大纲文件（自动补 .md），写盘校验后返回条目。"""
    book = await _own_book(book_id, user, session)
    rel = body.rel_path.strip().replace("\\", "/").lstrip("/")
    if not rel.endswith(".md"):
        rel += ".md"
    path = safe_join(_outline_root(book), rel)
    if path.exists():
        raise HTTPException(status_code=400, detail="该大纲文件已存在")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.text, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != body.text:  # T3
        raise HTTPException(status_code=500, detail="写入后读回不一致")
    return {"ok": True, "item": _item(book, path)}


@router.patch("/{book_id}/outlines")
async def update_outline(
    book_id: str,
    rel_path: str,
    body: OutlinePatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """更新大纲正文或改名（写前备份，改名删旧文件），返回条目。"""
    book = await _own_book(book_id, user, session)
    root = _outline_root(book)
    path = safe_join(root, rel_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="大纲文件不存在")

    target = path
    if body.new_name:
        target = safe_join(root, str(Path(rel_path).parent / body.new_name))

    if body.text is not None:
        # 写前备份（可回滚）；0 字节源文件不产空 .bak
        _backup_if_nonempty(path)
        target.write_text(body.text, encoding="utf-8", newline="\n")
        if target.read_text(encoding="utf-8") != body.text:  # T3
            raise HTTPException(status_code=500, detail="写入后读回不一致")
    if body.new_name and target != path:
        path.unlink(missing_ok=True)

    return {"ok": True, "item": _item(book, target)}


@router.delete("/{book_id}/outlines")
async def delete_outline(
    book_id: str,
    rel_path: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除 = 移到 _trash（不真删，可恢复）。"""
    book = await _own_book(book_id, user, session)
    root = _outline_root(book)
    path = safe_join(root, rel_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="大纲文件不存在")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    trash = Path(book.content_root) / "_trash" / f"{rel_path.replace('/', '_')}.{ts}.bak"
    trash.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(trash))
    return {"ok": True, "trashed_to": trash.relative_to(Path(book.content_root)).as_posix()}

# ============ 章纲卡字段级编辑（只替换目标段，不重建整篇） ============


class CardFieldsIn(BaseModel):
    fields: dict[str, str] = Field(description="段名 -> 新正文。段名可省略「一、」前缀")
    ensure_missing: bool = False  # 是否补齐缺失的标准段


@router.get("/{book_id}/outlines/card")
async def read_card_structured(
    book_id: str,
    rel_path: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读章纲卡的结构化视图（大标题 + 引言 + 各段 + 子段名）。"""
    from server.services import card_edit

    book = await _own_book(book_id, user, session)
    path = safe_join(_outline_root(book), rel_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="大纲文件不存在")
    text = path.read_text(encoding="utf-8", errors="replace")
    view = card_edit.structured_view(text)
    view["ok"] = True
    view["rel_path"] = rel_path
    view["md5"] = _md5(text)
    view["chars"] = len(text)
    return view


@router.patch("/{book_id}/outlines/card")
async def patch_card_fields(
    book_id: str,
    rel_path: str,
    body: CardFieldsIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """按段替换章纲卡（只动目标段，其余字节不变）。

    写前备份 → 精确替换 → 读回校验 → 返回新 md5 与已改段名。
    """
    from server.services import card_edit

    book = await _own_book(book_id, user, session)
    path = safe_join(_outline_root(book), rel_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="大纲文件不存在")

    old = path.read_text(encoding="utf-8", errors="replace")
    new = old
    to_add: list[str] = []

    if body.ensure_missing:
        new, to_add = card_edit.ensure_sections(new)

    try:
        new, changed = card_edit.patch_fields(new, body.fields)
    except KeyError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if changed:
        # 写前备份；0 字节源文件不产空 .bak
        _backup_if_nonempty(path)
        path.write_text(new, encoding="utf-8", newline="\n")
        back = path.read_text(encoding="utf-8")
        if back != new:  # T3
            raise HTTPException(status_code=500, detail="写入后读回不一致")

    return {
        "ok": True,
        "changed": changed,
        "added": to_add,
        "old_chars": len(old),
        "new_chars": len(new),
        "md5": _md5(new),
    }

# ============ 细纲滚动生成（对齐 ainovel-cli 的卷弧双层滚动规划） ============


class RollIn(BaseModel):
    start_chapter: int = Field(ge=1, le=5000)
    count: int = Field(default=1, ge=1, le=5, description="本次生成几章（滚动，不一次规划全书）")
    instruction: str = Field(default="", max_length=2000)
    dry_run: bool = Field(default=False, description="true 只装配上下文不调模型")
    overwrite: bool = Field(default=False, description="已存在细纲是否覆盖")


@router.get("/{book_id}/outlines/arc-map")
async def get_arc_map(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """卷弧地图：每卷每弧的章号区间（滚动规划的依据）。"""
    from server.services import outline_roll as R

    book = await _own_book(book_id, user, session)
    plan = Path(book.content_root) / "outlines" / "01_大纲与规划"
    volumes = R.scan_all_volumes(plan)
    total = sum(len(v["arcs"]) for v in volumes)
    return {
        "ok": True,
        "volumes": volumes,
        "volume_count": len(volumes),
        "arc_count": total,
        "chapter_span": (
            [volumes[0]["arcs"][0]["start"], volumes[-1]["arcs"][-1]["end"]] if volumes else None
        ),
    }


@router.get("/{book_id}/outlines/locate")
async def locate_chapter(
    book_id: str,
    chapter: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """查第 N 章属于哪一卷哪一弧，以及细纲/章纲卡是否已存在。"""
    from server.services import outline_roll as R

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    plan = root / "outlines" / "01_大纲与规划"
    volumes = R.scan_all_volumes(plan)
    arc = R.locate_arc(volumes, chapter)
    detail = R.existing_detail(plan, chapter)
    card = root / "outlines" / "02_章纲卡" / f"第{chapter:02d}章.md"
    return {
        "ok": True,
        "chapter": chapter,
        "arc": arc,
        "has_detail": detail is not None,
        "detail_bytes": detail.stat().st_size if detail else 0,
        "has_card": card.is_file(),
    }


@router.post("/{book_id}/outlines/roll")
async def roll_detail(
    book_id: str,
    body: RollIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """滚动生成细纲：按章号自动定位卷弧 → 装配上游 → 调模型 → 校验 → 落盘。

    只生成**请求的那几章**，不一次规划全书（对齐 ainovel-cli）。
    """
    from server.services import llm_service, outline_roll as R
    from server.prompting.registry import get_prompt

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    plan = root / "outlines" / "01_大纲与规划"

    volumes = R.scan_all_volumes(plan)
    if not volumes:
        raise HTTPException(status_code=400, detail="没有卷弧文件，无法定位（先做卷弧）")

    results: list[dict] = []
    for i in range(body.count):
        n = body.start_chapter + i
        item: dict = {"chapter": n}

        # 幂等：已存在且不覆盖 → 跳过
        exist = R.existing_detail(plan, n)
        if exist and not body.overwrite:
            item.update({"ok": True, "skipped": True, "reason": "细纲已存在（overwrite=false）",
                         "bytes": exist.stat().st_size})
            results.append(item)
            continue

        ctx = R.build_context(root, n)
        if ctx["arc"] is None:
            item.update({"ok": False, "error": "该章不在任何卷弧范围内"})
            results.append(item)
            continue

        item["arc"] = ctx["arc"]["code"]

        if body.dry_run:
            item.update({
                "ok": True, "dry_run": True,
                "context": {k: len(str(v)) for k, v in ctx.items() if k != "arc"},
            })
            results.append(item)
            continue

        prompt = get_prompt("detail_outline").render(
            book_name=book.name,
            chapter_no=n,
            arc_context=ctx["arc_context"],
            volume_context=ctx["volume_context"],
            canon_facts=ctx["canon_facts"],
            cast=ctx["cast"],
            prev_chapters=ctx["prev_chapters"],
            instruction=body.instruction or "（无额外要求）",
        )

        t0 = time.time()
        # 豆包审查 ④：这里原来没 set_user_context / 没解析用户模型与温度，
        # 导致用户给 writer 配的模型和温度在这条路径上完全不生效
        llm_service.set_user_context(user.id)
        llm_service.set_book_context(book_id)
        w_model = await llm_service.resolve_model_for_role(user.id, "writer")
        w_temp = await llm_service.resolve_temperature_for_role(user.id, "writer")
        r = llm_service._chat("writer", [{"role": "user", "content": prompt}],
                              max_tokens=12000, timeout=300,
                              model=w_model, temperature=w_temp)
        if not r.get("ok"):
            item.update({"ok": False, "error": f"LLM 失败：{r.get('error')}"})
            results.append(item)
            continue

        text = (r.get("text") or "").strip()
        v = R.validate_detail(text, n)
        item.update({
            "ok": v["ok"],
            "chars": v["chars"],
            "problems": v["problems"],
            "warnings": v["warnings"],
            "model": r.get("model"),
            "elapsed": round(time.time() - t0, 1),
        })

        if not v["ok"]:
            # 校验不过不落盘（避免脏数据进真源）
            item["note"] = "校验未通过，未落盘"
            results.append(item)
            continue

        target = plan / f"细纲_第{n:02d}章.md"
        # 覆盖前备份；0 字节源文件不产空 .bak
        _backup_if_nonempty(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        back = target.read_text(encoding="utf-8")
        if back != text:  # T3
            item.update({"ok": False, "error": "写入后读回不一致"})
            results.append(item)
            continue

        item["saved"] = f"细纲_第{n:02d}章.md"
        results.append(item)

    ok_count = sum(1 for x in results if x.get("ok") and not x.get("skipped") and x.get("saved"))
    return {
        "ok": True,
        "dry_run": body.dry_run,
        "requested": body.count,
        "saved": ok_count,
        "results": results,
    }


# ============ 章纲卡片板（旧稿 UI 规格第六节：全局大纲卡 + 卷卡 + 章纲条目） ============


def _first_para(text: str, limit: int = 200) -> str:
    """取标题后的第一段非空正文（跳过 > 引言和 --- 分隔线），截 limit 字。不编造。"""
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith(">") or set(s) <= {"-", "*", "—"}:
            continue
        return s[:limit]
    return ""


def _parse_vol_meta(text: str) -> dict:
    """从卷纲抽取：目标字数 / 目标章数 / 章节数。抽不到写 None，不猜。"""
    meta: dict = {"chapters": 0, "target_words": None, "target_chapters": None}
    m = re.search(r"目标\s*([\d,，]+)\s*字\s*[·・]?\s*(\d+)\s*章", text)
    if m:
        meta["target_words"] = int(m.group(1).replace(",", "").replace("，", ""))
        meta["target_chapters"] = int(m.group(2))
    # 卷跨度里的章数：第1—125章
    if not meta["chapters"]:
        span = re.search(r"第\s*(\d+)\s*[-—–~至到]\s*(\d+)\s*章", text[:400])
        if span:
            meta["chapters"] = int(span.group(2)) - int(span.group(1)) + 1
    return meta


@router.get("/{book_id}/outlines/board")
async def outline_board(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """章纲 tab 卡片板：全局大纲卡 + 卷卡（含章纲条目）。（文件真源，不编造内容）

    后端只做确定性装配与字段抽取；卡片式的布局/交互由前端完成。
    """
    from server.services import outline_roll as R

    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    plan = root / "outlines" / "01_大纲与规划"
    cards_dir = root / "outlines" / "02_章纲卡"
    chapter_nos = set(
        (await session.execute(select(Chapter.number).where(Chapter.book_id == book.id))).scalars().all()
    )

    # ---- 全局大纲卡 ----
    master_files = sorted(plan.glob("总纲*.md"))
    if not master_files:
        master_files = sorted((root / "outlines").glob("总纲*.md"))
    global_card = {"title": "", "summary": "", "empty": True}
    if master_files:
        mt = master_files[0].read_text(encoding="utf-8", errors="replace")
        mm = re.search(r"^#\s+(.+)$", mt, re.M)
        global_card = {
            "title": mm.group(1).strip() if mm else master_files[0].stem,
            "summary": _first_para(mt),
            "empty": not mt.strip(),
        }

    # ---- 章纲卡（按章号）----
    cards_by_no: dict[int, dict] = {}
    for p in sorted(cards_dir.glob("第*章.md")):
        m = re.search(r"第\s*(\d+)\s*章", p.name)
        if not m:
            continue
        no = int(m.group(1))
        text = p.read_text(encoding="utf-8", errors="replace")
        parsed = parse_card(text)
        big = parsed.get("big_title") or p.stem
        # 章节作用 / 梗概
        summary = ""
        tags: list[dict] = []
        fs_count = 0
        for sec in parsed.get("sections", []):
            title = sec.get("title", "")
            body = sec.get("body", "")
            if ("作用" in title or "梗概" in title or "总结" in title) and not summary:
                summary = re.sub(r"\s+", " ", body).strip()[:150]
            # 标签：悬念级别 / 转折级别（只从元数据段抽，避免误匹配正文）
            if "元数据" in title:
                for label, pat in (("悬念", r"悬念[^\n：:]*[：:]\s*([^\s，,；;]+)"),
                                   ("转折", r"转折[^\n：:]*[：:]\s*([^\s，,；;]+)")):
                    tm = re.search(pat, body)
                    if tm:
                        tags.append({"label": label, "value": tm.group(1).strip()})
            if "伏笔" in title:
                fs_count = len(re.findall(r"FS-\d+", body))
        # 标题只取「第01章《公堂》」这类主标题，去掉尾部括号说明（（B+ 写手指令样板…））
        short_title = re.sub(r"[（(][^）)]*(?:样板|2026|写手指令|定稿)[^）)]*[）)]", "", big)
        short_title = short_title.replace("章纲卡 · ", "").strip()
        cards_by_no[no] = {
            "no": no,
            "title": short_title,
            "summary": summary,
            "tags": tags,
            "foreshadow_count": fs_count,
            "rel_path": p.relative_to(root / "outlines").as_posix(),
        }

    # ---- 卷卡 ----
    volumes_data = R.scan_all_volumes(plan)  # 复用已有卷弧解析，不重造
    vol_files = list(plan.glob("卷纲_第*卷.md")) + list(plan.glob("卷纲_第*–*卷.md"))
    volumes: list[dict] = []
    for vd in volumes_data:
        vno = vd["volume"]
        arcs = vd["arcs"]
        lo = min((a["start"] for a in arcs), default=0)
        hi = max((a["end"] for a in arcs), default=0)
        # 找卷纲文件（单卷或合卷）
        vtxt = ""
        vrel = ""
        for vf in vol_files:
            if re.search(rf"第\s*{vno}\s*卷", vf.name) or (vno >= 2 and "第2–6卷" in vf.name):
                vt = vf.read_text(encoding="utf-8", errors="replace")
                vrel = vf.relative_to(root / "outlines").as_posix()
                if vno >= 2 and "第2–6卷" in vf.name:
                    # 合卷文件：截取本卷段（## 第N卷 到下一个 ## 第M卷）
                    sm = re.search(rf"^#+\s*第\s*{vno}\s*卷[^\n]*$([\s\S]*?)(?=^#+\s*第\s*\d+\s*卷|\Z)", vt, re.M)
                    vt = sm.group(1) if sm else ""
                vtxt += vt
        meta = _parse_vol_meta(vtxt)
        # 章节数：卷弧跨度优先
        span_ch = hi - lo + 1 if hi >= lo else 0
        meta["chapters"] = span_ch or meta["chapters"]
        # “正文 N章”只数真实存在的正文，不拿卷纲规划值冒充
        meta["body_chapters"] = sum(1 for n in chapter_nos if lo <= n <= hi) if span_ch else 0
        # 卷名：优先从卷纲标题行「## 第2卷《笔》」抽（含标题），再看合卷段落标题
        vname = f"第{vno}卷"
        for vf in vol_files:
            ft = vf.read_text(encoding="utf-8", errors="replace")
            # 精确匹配本卷标题行
            for line in ft.splitlines():
                hm = re.search(r"^#{1,4}\s*[^\n第]*?第\s*(\d+)\s*卷\s*[《·]\s*([^》\n]+)", line)
                if hm and int(hm.group(1)) == vno:
                    vname = hm.group(2).strip(" 》·")
                    break
            if vname != f"第{vno}卷":
                break
        # 本卷的章纲条目（章号落在卷跨度内）
        vcards = [c for n, c in cards_by_no.items() if lo <= n <= hi] if span_ch else []
        vcards.sort(key=lambda c: c["no"])
        volumes.append({
            "volume_no": vno,
            "name": vname,
            "summary": _first_para(vtxt, 160),
            "meta": {**meta, "cards": len(vcards)},
            "expand_content": re.sub(r"\s+", " ", vtxt).strip()[:1200],
            "rel_path": vrel,
            "cards": [{k: c[k] for k in ("no", "title", "summary", "tags", "foreshadow_count", "rel_path")} for c in vcards],
        })

    # 有章纲卡但没有卷纲/卷弧时，不能让卡片“加载了却不渲染”。
    # 用一个诚实的“未分卷”容器兜住，内容仍来自真实卡片文件。
    covered = {c["no"] for v in volumes for c in v.get("cards", [])}
    orphans = [c for n, c in sorted(cards_by_no.items()) if n not in covered]
    if orphans:
        unassigned_body = sum(1 for c in orphans if c["no"] in chapter_nos)
        volumes.append({
            "volume_no": 0,
            "name": "未分卷",
            "summary": "尚未归入卷纲的章纲卡（按章号排列）",
            "meta": {
                "chapters": unassigned_body,
                "body_chapters": unassigned_body,
                "target_words": None,
                "target_chapters": None,
                "cards": len(orphans),
            },
            "expand_content": "",
            "cards": [{k: c[k] for k in ("no", "title", "summary", "tags", "foreshadow_count", "rel_path")} for c in orphans],
        })

    total = f"已加载 {len(cards_by_no)} 个章纲卡 · {len(volumes)} 卷"
    return {
        "ok": True,
        "global_card": global_card,
        "volumes": volumes,
        "loaded_count": len(cards_by_no),
        "total": total,
    }
