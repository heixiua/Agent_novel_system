"""生产路由子模块：章节级 AI 审稿（从 production.py 绞杀榕拆出）。

原路径/响应/解析函数保持完全一致；production.py 作为门面 re-export。
"""
from __future__ import annotations

import logging
import re
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Chapter, User
from server.auth import get_current_user
from server.prompting.registry import get_prompt
from server.routers.production_assembly import _own_book

router = APIRouter()
_log = logging.getLogger("novel.review")

REVIEW_MAX_CHARS = 60000  # 超过直接 400，不静默截断（写进 DB-02 接口契约）

REVIEW_MAX_ITEMS = 8

_REVIEW_WRAPPERS = "「」『』“”‘’\"'《》<>【】[]`"

_QUOTED_IN_BASIS = re.compile(r"(?:「|『|\"|“|‘)([^」』\"”’]{6,80})(?:」|』|\"|”|’)")

_MD_SEP_CELL = re.compile(r":?-{2,}:?")


def _prompt_meta(asset) -> dict:
    """prompt 身份（契约要能核对到具体版本/指纹）。"""
    return {"id": asset.id, "version": asset.version, "fingerprint": asset.fingerprint}


class ReviewIn(BaseModel):
    text: str = Field(default="", max_length=200000)
    max_items: int = Field(default=REVIEW_MAX_ITEMS, ge=1, le=REVIEW_MAX_ITEMS)


def _strip_quote_wrappers(q: str) -> str:
    """模型常给原句套多层引号/书名号，反复剥壳。"""
    q = (q or "").strip()
    for _ in range(3):
        q2 = q.strip(_REVIEW_WRAPPERS).strip()
        if q2 == q:
            break
        q = q2
    return q


def _norm_review_cat(raw: str) -> tuple[int, str]:
    """分类归一：0=明确冲突、1=需作者确认、2=表达建议。"""
    s = (raw or "").strip()
    if "明确" in s or "冲突" in s:
        return 0, "明确冲突"
    if "确认" in s or "疑点" in s:
        return 1, "需作者确认"
    return 2, "表达建议"


def parse_review_output(raw: str, chapter_text: str,
                        max_items: int = REVIEW_MAX_ITEMS) -> tuple[list[dict], str]:
    """把「分类|原句|依据|建议」逐行解析成结构化 items。

    返回 (items, warning)。warning 非空 = 模型没按格式给，调用方返回
    ok:true + items:[] + warning（不 500），并留一行日志。
    """
    items: list[dict] = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        cells = [c.strip() for c in line.split("|")]
        # 容忍模型仍用 Markdown 表格：去掉首尾空单元格
        while cells and not cells[0]:
            cells.pop(0)
        while cells and not cells[-1]:
            cells.pop()
        if len(cells) < 3:
            continue
        if all(_MD_SEP_CELL.fullmatch(c or "") for c in cells[:3]):
            continue  # 表格分隔行 |---|---|
        if cells[0] in ("分类", "类别") and ("原句" in cells[1] or "原文" in cells[1]):
            continue  # 表头行
        cat_i, cat = _norm_review_cat(cells[0])
        quote = _strip_quote_wrappers(cells[1])
        basis = cells[2].strip()
        suggest = cells[3].strip() if len(cells) > 3 else ""
        if not quote and not basis:
            continue
        related = [s.strip() for s in _QUOTED_IN_BASIS.findall(basis)]
        anchor = quote[:20]
        in_text = bool(quote) and quote in chapter_text
        if not in_text and anchor and anchor in chapter_text:
            in_text = True
        items.append({
            "idx": len(items),
            "cat": cat,
            "cat_i": cat_i,
            "quote": quote,
            "anchor": anchor,
            "basis": basis,
            "suggest": suggest,
            "related": related,
            "in_text": in_text,
        })
        if len(items) >= max_items:
            break
    warning = ""
    if not items:
        warning = "模型没有按「分类|原句|依据|建议」的格式返回，本次没有可展示的审稿条目"
    return items, warning


@router.post("/{book_id}/chapters/{number}/review")
async def review_chapter_route(
    book_id: str,
    number: int,
    body: ReviewIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """章节级 AI 审稿：只读返回结构化问题，不改正文、不写文件、不自动采纳。

    - 入参 text 用编辑器当前正文（可含未保存修改），不走磁盘正文
    - 三类：0=明确冲突、1=需作者确认、2=表达建议；最多 8 条，不评分
    - quote 不在正文时 in_text=false，前端不高亮（anchor 为前 20 字定位串）
    """
    from server.services import llm_service, quota_service

    await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")

    text = body.text or ""
    if not text.strip():
        raise HTTPException(status_code=400, detail="章节正文为空，无法审稿")
    if len(text) > REVIEW_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"章节正文过长（{len(text)} 字，上限 {REVIEW_MAX_CHARS} 字），请分段审稿",
        )

    await quota_service.assert_quota(session, user)  # 与生成/改写同一额度闸门

    asset = get_prompt("review.chapter")
    max_items = max(1, min(int(body.max_items or REVIEW_MAX_ITEMS), REVIEW_MAX_ITEMS))
    prompt = asset.render(text=text, max_items=max_items)

    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book_id)
    qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
    temp = await llm_service.resolve_temperature_for_role(user.id, "qc")
    t0 = time.perf_counter()
    r = llm_service._chat("qc", [{"role": "user", "content": prompt}],
                          max_tokens=4000, model=qc_model, allow_web=False,
                          temperature=temp)
    latency = round(time.perf_counter() - t0, 1)
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=f"审稿失败：{r.get('error') or '模型无返回'}")

    raw = llm_service.strip_code_fence(r.get("text") or "")
    items, warning = parse_review_output(raw, text, max_items)
    if warning:
        # 留一行可定位原因；不回显整段正文，不带密钥/路径
        _log.warning(
            "审稿输出无法解析：model=%s raw_len=%d head=%r",
            r.get("model") or "?", len(raw), (raw[:60].replace("\n", " ") or "（空）"),
        )
    out = {
        "ok": True,
        "items": items,
        "latency": latency,
        "model": r.get("model"),
        "prompt": _prompt_meta(asset),
    }
    if warning:
        out["warning"] = warning
    return out