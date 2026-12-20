"""阶段Y1：可选「精修」端点——把 self_refine_service 接成产品 API（默认关、不写盘）。

POST /api/books/{book_id}/chapters/{number}/self-refine

- 读该章当前草稿（chapters/第NN章.md，或请求体 text）→ assemble_context() 装配上下文
  → self_refine_service.refine_chapter（已有草稿当 provided_draft → 自审重写 → 按机检 issues 再修）；
- **不写盘、不覆盖正式章**：返回精修稿 + 每轮 messages_trace + 机检前后对比，由人决定是否采纳
  （采纳走现有保存/采纳接口，人审闸口不变）；
- 已封版（status=sealed）的章 409 拒绝；
- 默认链路零改动：一键开书 / 下一章 / scene_sim 都不引用本模块（双轨并存，单测守门）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Chapter, User
from lib.path_safety import safe_join
from server.auth import get_current_user

router = APIRouter()

_LEVEL_RANK = {"P0": 0, "P1": 1, "P2": 2}


class SelfRefineIn(BaseModel):
    """精修入参（可选）。rounds：1=只自审重写；2=自审重写 + 按机检 issues 再修。"""

    rounds: int = Field(default=2, ge=1, le=2)
    text: str | None = Field(default=None, max_length=60000, description="编辑区当前正文；不给则读该章磁盘草稿")
    style_name: str = Field(default="", max_length=64)
    target_words: int = Field(default=2500, ge=800, le=6000)
    include_trace: bool = Field(default=True, description="是否回传每轮 messages_trace（含 assistant 上一稿）")


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8-sig") if p.is_file() else ""
    except OSError:
        return ""


def _must_not_say(root: Path, number: int) -> list[str]:
    """读本章场景计划里的 must_not_say（只读；没有就空表）。"""
    for rel in (f"drafts/scene_第{number:02d}章_plan.json", f"drafts/scene_第{number}章_plan.json"):
        raw = _read_text(root / rel).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        mns = data.get("must_not_say") if isinstance(data, dict) else None
        if isinstance(mns, list):
            return [str(x).strip() for x in mns if str(x).strip()]
        if isinstance(mns, str) and mns.strip():
            return [mns.strip()]
    return []


def _gate_eval(text: str, *, root: Path, slug: str, number: int,
               task_card: str, baseline: str) -> dict:
    """跑一遍全套机检（与 chapters.py gate-run 同口径），但**不落 evidence、不写盘**。"""
    from server.routers.chapters import _count_words
    from server.services import gate_service

    if not (text or "").strip():
        return {"available": False, "reason": "空稿"}
    r = gate_service.run_all(text=text, task=task_card, book_dir=root, book_slug=slug,
                             baseline=baseline, chapter=number)
    r = gate_service.apply_word_window(r, text)
    issues = gate_service.collect_issues(r)
    issues = sorted(issues, key=lambda i: _LEVEL_RANK.get(str(i.get("level") or "P2").upper(), 3))
    p0 = sum(1 for i in issues if i.get("level") == "P0")
    p1 = sum(1 for i in issues if i.get("level") == "P1")
    p2 = sum(1 for i in issues if i.get("level") == "P2")
    verdict = "p0" if p0 else ("p1" if p1 else ("p2" if p2 else "pass"))
    return {
        "available": True,
        "chars": _count_words(text),
        "p0": p0, "p1": p1, "p2": p2, "verdict": verdict,
        "issues_total": len(issues),
        "issues_top": [{"level": i.get("level"), "from": i.get("from"), "kind": i.get("kind"),
                        "detail": str(i.get("detail") or "")[:220]} for i in issues[:30]],
        "_issues": issues,
    }


def _public(summary: dict) -> dict:
    return {k: v for k, v in summary.items() if not k.startswith("_")}


@router.post("/{book_id}/chapters/{number}/self-refine")
async def chapter_self_refine(
    book_id: str,
    number: int,
    body: SelfRefineIn | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """可选「精修」：让模型看见自己刚写的草稿 → 自审列问题 → 整章重写 → 按机检 issues 再修。

    **不写盘、不覆盖正式章**（T1）：只回传精修稿 / 每轮 trace / 机检前后对比，采纳与否由人决定。
    """
    from server.routers.chapters import _find_task_card, _style_baseline_text
    from server.routers.production_assembly import _own_book
    from server.routers.production_context import assemble_context_impl
    from server.routers.production_assembly import DEFAULT_BUDGET
    from server.services import llm_service, quota_service
    from server.services import self_refine_service as sr

    body = body or SelfRefineIn()
    book = await _own_book(book_id, user, session)
    ch = (
        await session.execute(select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number))
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    status = str(ch.status or "draft").lower()
    if status == "sealed":
        raise HTTPException(status_code=409, detail="本章已封版，不能精修；如确需改动请先退回草稿")

    root = Path(book.content_root)
    if body.text is not None and body.text.strip():
        draft, source = body.text.strip(), "request"
    else:
        path = safe_join(root, ch.rel_path)
        if not path.is_file():
            raise HTTPException(status_code=409, detail=f"第 {number} 章正文文件缺失（{ch.rel_path}）")
        draft, source = path.read_text(encoding="utf-8-sig", errors="replace").strip(), "file"
    if not draft:
        raise HTTPException(status_code=400, detail="本章还没有正文，无法精修（先写一稿，或在请求体里带上 text）")

    await quota_service.assert_quota(session, user)

    ctx = await assemble_context_impl(book_id, number, DEFAULT_BUDGET, user, session)
    task_card, task_src = _find_task_card(root, number)
    baseline, baseline_src = _style_baseline_text(root)
    mns = _must_not_say(root, number)
    style_name = (body.style_name or "").strip() or str(book.style or "").strip()

    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book_id)
    role = "writer"
    model = await llm_service.resolve_model_for_role(user.id, role)
    temp = await llm_service.resolve_temperature_for_role(user.id, role)

    cache: dict[str, dict] = {}

    def _eval(t: str) -> dict:
        key = hashlib.sha256((t or "").encode("utf-8")).hexdigest()
        if key not in cache:
            cache[key] = _gate_eval(t, root=root, slug=book.slug, number=number,
                                    task_card=task_card, baseline=baseline)
        return cache[key]

    def gate_fn(t: str):
        """对文本跑自审评估并返回问题列表。"""
        s = _eval(t)
        return s.get("_issues") or []

    def _chat(role_: str, messages: list[dict], **kw):
        # 与 production.ai_text_task 同口径：带用户/书上下文，低温覆盖走用户设置
        return llm_service._chat(role_, messages, temperature=temp, **kw)

    before = _eval(draft)
    res = await asyncio.to_thread(
        lambda: sr.refine_chapter(
            draft, ctx, None, model, body.rounds,
            chapter=number, style_name=style_name, target_words=int(body.target_words),
            must_not_say=mns, book_dir=root, gate_fn=gate_fn, chat_fn=_chat,
            trace_messages=bool(body.include_trace),
        )
    )
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=f"精修失败：{res.get('error') or '模型无返回'}")
    final_text = res.get("final_text") or ""
    after = _eval(final_text) if final_text else {"available": False, "reason": "空稿"}

    drafts = [{k: d.get(k) for k in ("round", "stage", "han", "chars", "sha256", "elapsed_s",
                                      "model", "review_notes", "split_ok")}
              for d in (res.get("drafts") or [])]
    calls = [{k: c.get(k) for k in ("round", "stage", "ok", "elapsed_s", "han", "split_ok",
                                     "assistant_echo_equals_prev", "assistant_sha256",
                                     "prompt_tokens", "completion_tokens", "error", "skipped")}
             for c in (res.get("calls") or [])]
    return {
        "ok": True,
        "book_id": book_id,
        "chapter": number,
        "status": status,
        "source": source,
        "rounds": int(body.rounds),
        "model": res.get("model") or model,
        "refine_rounds": res.get("refine_rounds"),
        "total_elapsed_s": res.get("total_elapsed_s"),
        "partial_error": res.get("partial_error") or "",
        "written_to_disk": False,
        "note": "未写盘、未覆盖正式章；是否采纳由人确认（沿用现有保存/采纳接口）",
        "final_text": final_text,
        "final_han": res.get("final_han"),
        "final_sha256": res.get("final_sha256"),
        "drafts": drafts,
        "calls": calls,
        "gate_compare": {"before": _public(before), "after": _public(after)},
        "context": {"task_card": task_src, "style_baseline": baseline_src,
                    "must_not_say_count": len(mns)},
        "prompt_ids": res.get("prompt_ids"),
        "messages_trace": res.get("messages_trace") if body.include_trace else None,
    }