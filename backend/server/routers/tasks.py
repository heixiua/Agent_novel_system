"""任务：创建 / 列表 / 详情 / 事件 / step 级 checkpoint。

学到 ainovel-cli：checkpoint 精确到 step（plan/draft/check/commit），崩溃可续跑。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Task, TaskEvent, User
from lib.timefmt import iso_utc
from server.auth import get_current_user

router = APIRouter()

STEPS = ("plan", "draft", "check", "commit")
STATUSES = ("pending", "running", "paused", "succeeded", "failed", "cancelled")


class TaskIn(BaseModel):
    kind: str = Field(max_length=64)
    book_id: str = Field(default="", max_length=32)
    payload: dict = Field(default_factory=dict)
    # 阶段E：流程停点（如 ["check"]），合并进 payload.pause_at
    pause_at: list[str] = Field(default_factory=list)


class TaskPatch(BaseModel):
    status: str | None = None
    step: str | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    result: str | None = None
    error: str | None = None
    checkpoint: dict | None = None
    event: str | None = None


def _task_dict(t: Task) -> dict:
    return {
        "id": t.id,
        "kind": t.kind,
        "book_id": t.book_id,
        "status": t.status,
        "step": t.step,
        "progress": t.progress,
        "payload": json.loads(t.payload or "{}"),
        "result": t.result,
        "error": t.error,
        "checkpoint": json.loads(t.checkpoint or "{}"),
        "created_at": iso_utc(t.created_at),
        "updated_at": iso_utc(t.updated_at),
    }


@router.get("")
async def list_tasks(
    status: str | None = None,
    limit: int = 50,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出任务——**只返回本人书的任务**（豆包审查 B-P0：原来返回全库任务）。

    2026-12-02 复审：过滤必须在 SQL 里、limit 之前做；原来先 limit 50 再按本人书
    过滤，任务一多自己的任务会被别人的任务挤出窗口。
    """
    from sqlalchemy import or_

    from lib.models import Book

    my_books = list((await session.execute(
        select(Book.id).where(Book.owner_id == user.id)
    )).scalars().all())
    is_admin = bool(getattr(user, "is_admin", False))

    stmt = select(Task)
    if is_admin:
        # 管理员：自己书的 + 系统级任务（无 book_id）
        stmt = stmt.where(or_(Task.book_id.in_(my_books), Task.book_id == ""))
    else:
        # 普通用户：只能看自己书的任务
        stmt = stmt.where(Task.book_id.in_(my_books))
    if status:
        stmt = stmt.where(Task.status == status)
    stmt = stmt.order_by(Task.created_at.desc()).limit(max(1, min(200, limit)))
    rows = (await session.execute(stmt)).scalars().all()
    return {"ok": True, "tasks": [_task_dict(t) for t in rows]}


@router.post("")
async def create_task(
    body: TaskIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """创建任务（校验书籍归属与停点步骤）并返回任务信息。"""
    from lib.models import Book

    # 归属校验（豆包审查 2026-12-02 残留）：不能在别人书下建任务
    if body.book_id:
        owns = (await session.execute(
            select(Book.id).where(Book.id == body.book_id, Book.owner_id == user.id)
        )).scalar_one_or_none()
        if owns is None:
            raise HTTPException(status_code=404, detail="小说不存在")
    elif not bool(getattr(user, "is_admin", False)):
        # 无 book_id 的系统任务只允许管理员建（否则普通用户建了也看不见）
        raise HTTPException(status_code=403, detail="系统任务仅管理员可创建")

    payload = dict(body.payload or {})
    raw_pause = list(payload.get("pause_at") or []) + list(body.pause_at or [])
    pause_at: list[str] = []
    for step in raw_pause:
        s = str(step)
        if s not in STEPS:
            raise HTTPException(status_code=400, detail=f"未知停点步骤：{s}（可选：{'/'.join(STEPS)}）")
        if s not in pause_at:
            pause_at.append(s)
    if pause_at:
        payload["pause_at"] = pause_at
    task = Task(kind=body.kind, book_id=body.book_id, payload=json.dumps(payload, ensure_ascii=False))
    session.add(task)
    await session.flush()
    session.add(TaskEvent(task_id=task.id, message=f"任务已创建：{body.kind}"))
    await session.commit()
    await session.refresh(task)
    return {"ok": True, "task": _task_dict(task)}


async def _own_task(task_id: str, user: User, session: AsyncSession) -> Task:
    """取任务并校验归属（豆包审查：get/patch/resume/retry/chain 原来都不校验，
    任何登录用户都能读/改/续跑别人的任务）。

    - 有 book_id 的任务：必须是自己书的任务
    - 无 book_id 的系统任务：仅管理员
    """
    from lib.models import Book

    t = (await session.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    is_admin = bool(getattr(user, "is_admin", False))
    if t.book_id:
        owns = (await session.execute(
            select(Book.id).where(Book.id == t.book_id, Book.owner_id == user.id)
        )).scalar_one_or_none()
        if owns is None and not is_admin:
            raise HTTPException(status_code=404, detail="任务不存在")
    elif not is_admin:
        raise HTTPException(status_code=404, detail="任务不存在")
    return t


@router.get("/{task_id}")
async def get_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """返回任务详情及其事件时间线。"""
    t = await _own_task(task_id, user, session)
    events = (
        await session.execute(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))
    ).scalars().all()
    return {
        "ok": True,
        "task": _task_dict(t),
        "events": [{"at": e.at.isoformat(), "level": e.level, "message": e.message} for e in events],
    }


@router.patch("/{task_id}")
async def update_task(
    task_id: str,
    body: TaskPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """局部更新任务状态/进度/结果并追加事件，返回任务。"""
    t = await _own_task(task_id, user, session)

    if body.status is not None:
        if body.status not in STATUSES:
            raise HTTPException(status_code=400, detail=f"未知状态：{body.status}")
        t.status = body.status
    if body.step is not None:
        if body.step and body.step not in STEPS:
            raise HTTPException(status_code=400, detail=f"未知步骤：{body.step}")
        t.step = body.step
    if body.progress is not None:
        t.progress = body.progress
    if body.result is not None:
        t.result = body.result
    if body.error is not None:
        t.error = body.error
    if body.checkpoint is not None:
        t.checkpoint = json.dumps(body.checkpoint, ensure_ascii=False)
    if body.event:
        session.add(TaskEvent(task_id=t.id, message=body.event, level="info"))

    await session.commit()
    await session.refresh(t)
    return {"ok": True, "task": _task_dict(t)}


# ---- 断点续跑（借鉴 workbench-legacy/tasks/store.py，零新列：断点记在 payload）----
RESUMABLE = ("failed", "cancelled", "paused")


def _payload(t: Task) -> dict:
    try:
        p = json.loads(t.payload or "{}")
        return p if isinstance(p, dict) else {}
    except json.JSONDecodeError:
        return {}


async def _can_resume(task_id: str, session: AsyncSession) -> tuple[bool, str, Task | None]:
    t = (await session.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
    if t is None:
        return False, "任务不存在", None
    if t.status not in RESUMABLE:
        return False, f"当前状态 {t.status} 不可续跑（只支持 failed/cancelled/paused）", t
    # 防重复分支：查有没有别的任务 payload._resume_of 指向它
    rows = (await session.execute(select(Task))).scalars().all()
    n = sum(1 for r in rows if _payload(r).get("_resume_of") == task_id)
    if n:
        return False, f"该任务已有 {n} 个续跑分支，请从最新的那个继续", t
    return True, "", t


@router.post("/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """取消任务（豆包审查 C-P1：生成失败/卡住时用户没法取消）。

    - 只有 pending/running 可取消；已终态返回 400 说明原因
    - 取消后同时释放幂等键，用户可以重新发起同一请求
    - 校验任务属于本人书（防跨用户取消）
    """
    from lib.models import Book

    t = await _own_task(task_id, user, session)
    if t.status not in ("pending", "running", "paused"):
        raise HTTPException(
            status_code=400,
            detail=f"当前状态 {t.status} 不可取消（只有 pending/running/paused 可取消）",
        )

    t.status = "cancelled"
    t.error = (t.error or "") or "用户取消"
    session.add(TaskEvent(task_id=t.id, message="任务已被用户取消", level="warning"))

    # 释放幂等键，允许重新发起
    released = False
    try:
        from server.services import idempotency_service as idem

        ik = _payload(t).get("idem_key")
        if ik:
            idem.remember(ik, "failed", t.id, error="用户取消，可重试")
            released = True
    except Exception:
        pass

    # 通知后台 worker 真正停下（豆包审查 B-P0：worker 支持 cancel）
    try:
        from server.services import task_worker

        task_worker.cancel(t.id)
    except Exception:
        pass

    await session.commit()
    await session.refresh(t)
    return {"ok": True, "task": _task_dict(t), "idem_released": released,
            "note": "已取消；可以重新发起同一请求" if released else "已取消"}


@router.post("/{task_id}/continue")
async def continue_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """阶段E：作者确认停点后「继续」——从停点接着跑（不是从头重跑）。

    仅 status == "paused" 可用；新任务 payload 带 `_resume_from_pause` +
    `_resume_draft`（暂停时落盘的断点草稿），并消费掉本次停点（从 pause_at 移除），
    避免续跑时在同一停点再次暂停。
    """
    await _own_task(task_id, user, session)
    ok, why, old = await _can_resume(task_id, session)
    if not ok:
        raise HTTPException(status_code=400, detail=why)
    if old.status != "paused":
        raise HTTPException(
            status_code=400,
            detail=f"当前状态 {old.status} 不在等待确认，只有 paused 任务可点继续",
        )

    def _obj(s: str) -> dict:
        try:
            v = json.loads(s or "{}")
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}

    res = _obj(old.result)
    ckpt = _obj(old.checkpoint)
    paused_at = str(res.get("paused_at") or ckpt.get("paused_at") or old.step or "check")
    draft = str(res.get("draft") or ckpt.get("draft") or "")
    if paused_at == "check" and not draft:
        raise HTTPException(status_code=409, detail="等待确认的任务缺少断点草稿，无法从 check 继续")

    payload = _payload(old)
    pause_list = [str(x) for x in (payload.get("pause_at") or [])]
    new_payload = dict(payload)
    new_payload.update({
        "_resume_of": task_id,
        "_resume_from_pause": paused_at,
        "_resume_draft": draft,
        "pause_at": [p for p in pause_list if p != paused_at],
        "_resume_at_step": old.step,
        "_resume_at_progress": old.progress,
    })
    new = Task(
        kind=old.kind, book_id=old.book_id,
        payload=json.dumps(new_payload, ensure_ascii=False),
        status="pending", step=old.step or paused_at, progress=old.progress or 0,
    )
    session.add(new)
    await session.flush()
    session.add(TaskEvent(task_id=task_id,
                          message=f"作者已确认停点 {paused_at}，创建续跑任务 → 新任务 {new.id}",
                          level="info"))
    session.add(TaskEvent(task_id=new.id,
                          message=f"从 {task_id} 的 {paused_at} 停点继续（草稿 {draft or '—'}）",
                          level="info"))
    await session.commit()
    await session.refresh(new)

    from server.services import task_worker

    q = task_worker.enqueue_existing(new.id)
    queued = bool(q.get("ok"))
    queue_error = None if queued else (q.get("error") or "入队失败")
    return {
        "ok": True,
        "task": _task_dict(new),
        "continued_from": task_id,
        "paused_at": paused_at,
        "queued": queued,
        "queue_error": queue_error,
        "note": (f"已从 {paused_at} 停点继续，新任务已入队"
                 if queued else
                 f"新任务已保存为 pending，但入队失败：{queue_error}；可稍后重试入队"),
    }


@router.post("/{task_id}/resume")
async def resume_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从失败/取消/暂停的任务创建续跑任务：沿用原输入，重新入队从头执行。

    断点字段（_resume_at_*）只作追溯；通用 worker 不保证各 kind 能从中间步跳跑，
    因此实际语义是「用原 payload 重新入队从头执行」，响应文案如实说明。
    """
    await _own_task(task_id, user, session)   # 归属校验（防跨用户续跑）
    ok, why, old = await _can_resume(task_id, session)
    if not ok:
        raise HTTPException(status_code=400, detail=why)
    payload = _payload(old)
    new_payload = dict(payload)
    new_payload.update({
        "_resume_of": task_id,
        "_resume_at_progress": old.progress,
        "_resume_at_step": old.step,
        "_resume_at_error": (old.error or "")[:300],
    })
    new = Task(
        kind=old.kind, book_id=old.book_id,
        payload=json.dumps(new_payload, ensure_ascii=False),
        status="pending", step="", progress=0,
    )
    session.add(new)
    await session.flush()
    session.add(TaskEvent(task_id=task_id, message=f"已创建续跑任务 → 新任务 {new.id}", level="info"))
    session.add(TaskEvent(task_id=new.id,
                          message=f"从 {task_id} 续跑：沿用原输入从头执行（原进度 {old.progress}% {old.step} 仅作追溯）",
                          level="info"))
    await session.commit()
    await session.refresh(new)
    from server.services import task_worker

    q = task_worker.enqueue_existing(new.id)
    queued = bool(q.get("ok"))
    queue_error = None if queued else (q.get("error") or "入队失败")
    return {
        "ok": True,
        "task": _task_dict(new),
        "resumed_from": task_id,
        "queued": queued,
        "queue_error": queue_error,
        "note": ("已重新入队执行，沿用原任务输入从头开始（断点仅作追溯，不从中间步跳跑）"
                 if queued else
                 f"新任务已保存为 pending，但入队失败：{queue_error}；可稍后重试入队"),
    }


@router.post("/{task_id}/retry")
async def retry_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """重跑失败任务：创建新任务归零进度，沿用原输入重新入队从头执行。"""
    await _own_task(task_id, user, session)   # 归属校验
    ok, why, old = await _can_resume(task_id, session)
    if not ok:
        raise HTTPException(status_code=400, detail=why)
    payload = _payload(old)
    new_payload = dict(payload)
    new_payload.update({"_resume_of": task_id, "_retry_of": task_id, "_resume_at_progress": 0})
    new = Task(
        kind=old.kind, book_id=old.book_id,
        payload=json.dumps(new_payload, ensure_ascii=False),
        status="pending", step="", progress=0,
    )
    session.add(new)
    await session.flush()
    session.add(TaskEvent(task_id=task_id, message=f"已创建重跑任务 → 新任务 {new.id}", level="info"))
    session.add(TaskEvent(task_id=new.id, message=f"从 {task_id} 重跑：进度归零，沿用原输入从头执行",
                          level="info"))
    await session.commit()
    await session.refresh(new)
    from server.services import task_worker

    q = task_worker.enqueue_existing(new.id)
    queued = bool(q.get("ok"))
    queue_error = None if queued else (q.get("error") or "入队失败")
    return {
        "ok": True,
        "task": _task_dict(new),
        "retried_from": task_id,
        "queued": queued,
        "queue_error": queue_error,
        "note": ("已重新入队执行，沿用原任务输入从头开始"
                 if queued else
                 f"新任务已保存为 pending，但入队失败：{queue_error}；可稍后重试入队"),
    }


@router.get("/{task_id}/chain")
async def resume_chain(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """追溯续跑链（从最初到最新）。"""
    await _own_task(task_id, user, session)   # 归属校验（防跨用户读链条）
    chain: list[dict] = []
    cur: str | None = task_id
    seen: set[str] = set()
    while cur and cur not in seen:
        seen.add(cur)
        t = (await session.execute(select(Task).where(Task.id == cur))).scalar_one_or_none()
        if t is None:
            break
        chain.append({
            "id": t.id, "status": t.status, "progress": t.progress,
            "step": t.step, "kind": t.kind,
            "created_at": iso_utc(t.created_at),
        })
        cur = _payload(t).get("_resume_of")
    chain.reverse()
    return {"ok": True, "chain": chain}
