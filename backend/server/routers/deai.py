"""去AI味：检测 / 改写→复检 / 检测历史（阶段B P1 质量闭环）。

- `POST /api/deai/detect`   本地确定性检测（零 token）→ {score, band, paragraphs, history, ...}
- `POST /api/deai/rewrite`  复用已有 AI text-task（kind=deai）出候选 → 用同一个 detect 复检 → before_after
- `GET  /api/deai/history`  本章检测历史（evidence/deai_第NN章_history.jsonl）

硬约束：不写正文（候选文本返回前端，人点「采用」才进编辑区）；检测历史落 evidence/ 的 .jsonl，
不会被 gate-history 的 *.json glob 扫到。阈值/词表只在 style_library（T7 单一来源）。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Chapter, User
from lib.path_safety import safe_join
from server.auth import get_current_user
from server.services import deai_service

router = APIRouter()


class DeaiDetectIn(BaseModel):
    book_id: str = Field(min_length=1, max_length=64)
    chapter: int = Field(ge=1)
    # 编辑区当前内容（未保存也能检）；不给则读磁盘正文
    text: str | None = None


class DeaiRewriteIn(DeaiDetectIn):
    pass


async def _resolve_text(body: DeaiDetectIn, user: User, session: AsyncSession):
    """校验书/章归属并取正文：编辑区 text 优先，否则读磁盘。"""
    from server.routers.chapters import _own_book

    book = await _own_book(body.book_id, user, session)
    ch = (
        await session.execute(
            select(Chapter).where(Chapter.book_id == body.book_id, Chapter.number == body.chapter)
        )
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    root = Path(book.content_root)
    if body.text is not None and body.text.strip():
        return root, body.text, "editor"
    path = safe_join(root, ch.rel_path)
    if not path.is_file():
        raise HTTPException(status_code=409, detail=f"第 {body.chapter} 章正文文件缺失（{ch.rel_path}）")
    return root, path.read_text(encoding="utf-8", errors="replace"), "file"


@router.post("/detect")
async def deai_detect(
    body: DeaiDetectIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """本地确定性检测（零 token）：AI 腔词表 + 文风量化 + 生机感三闸死气指纹 → 评分分档。"""
    root, text, source = await _resolve_text(body, user, session)
    report = deai_service.analyze(text)
    if not report.get("available"):
        report.update(
            {"chapter": body.chapter, "source": source,
             "history": deai_service.read_history(root, body.chapter)}
        )
        return report
    rec = deai_service.make_history_record(report, chapter=body.chapter, source=source, via="detect")
    history = deai_service.append_history(root, body.chapter, rec)
    report.update({"chapter": body.chapter, "source": source, "history": history})
    return report


@router.post("/rewrite")
async def deai_rewrite(
    body: DeaiRewriteIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """去AI味改写 + 自动复检：复用已有 AI text-task（kind=deai），再用同一个 detect 跑候选。

    - 改写结果**不写正文/不写文件**，返回 candidate 由人点「采用」进编辑区
    - 返回 before / after 两份报告与 before_after 分数对比
    """
    root, text, source = await _resolve_text(body, user, session)
    before = deai_service.analyze(text)
    if not before.get("available"):
        before.update(
            {"chapter": body.chapter, "source": source,
             "history": deai_service.read_history(root, body.chapter)}
        )
        return {"ok": True, "available": False, "reason": before.get("reason"),
                "chapter": body.chapter, "before": before}

    h = deai_service.append_history(
        root, body.chapter,
        deai_service.make_history_record(before, chapter=body.chapter, source=source, via="rewrite_before"),
    )
    before.update({"chapter": body.chapter, "source": source, "history": h})

    # 复用已有 AI text-task（不另造 prompt / 不另调模型通道）
    from server.routers import production as production_router
    from server.services import llm_service

    task = production_router.TextTaskIn(kind="deai", text=text)
    res = await production_router.ai_text_task(body.book_id, task, user, session)
    # 模型偶尔裹 ``` 代码块；与 rewrite_selection 同一口径剥掉
    candidate = llm_service.strip_code_fence((res.get("text") or "").strip()).strip()
    if not candidate:
        raise HTTPException(status_code=502, detail="改写失败：模型返回为空，请重试")

    after = deai_service.analyze(candidate)
    if after.get("available"):
        h2 = deai_service.append_history(
            root, body.chapter,
            deai_service.make_history_record(after, chapter=body.chapter, source="candidate", via="rewrite_after"),
        )
        after["history"] = h2
    else:
        after["history"] = deai_service.read_history(root, body.chapter)
    after.update({"chapter": body.chapter, "source": "candidate"})

    before_after = deai_service.compare_reports(before, after) if after.get("available") else None
    return {
        "ok": True,
        "available": True,
        "chapter": body.chapter,
        "source": source,
        "candidate": candidate,
        "rewrite": {"model": res.get("model"), "tier": res.get("tier")},
        "before": before,
        "after": after,
        "before_after": before_after,
        "note": "改写结果未写正文；人点「采用」才进编辑区（仍需手动保存）。",
    }


@router.get("/history")
async def deai_history(
    book_id: str,
    chapter: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """本章检测历史（只读真实落盘记录，最新在前）。"""
    from server.routers.chapters import _own_book

    book = await _own_book(book_id, user, session)
    rows = deai_service.read_history(Path(book.content_root), chapter)
    return {"ok": True, "chapter": chapter, "count": len(rows), "records": rows}