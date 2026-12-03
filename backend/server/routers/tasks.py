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
from server.auth import get_current_user

router = APIRouter()

STEPS = ("plan", "draft", "check", "commit")
STATUSES = ("pending", "running", "succeeded", "failed", "cancelled")


class TaskIn(BaseModel):
    kind: str = Field(max_length=64)
    book_id: str = Field(default="", max_length=32)
    payload: dict = Field(default_factory=dict)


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
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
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

    task = Task(kind=body.kind, book_id=body.book_id, payload=json.dumps(body.payload, ensure_ascii=False))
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


@router.post("/{task_id}/resume")
async def resume_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """从失败/取消/暂停的任务续跑：创建新任务继承输入，记断点，链回原任务。"""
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
    session.add(TaskEvent(task_id=task_id, message=f"已续跑 → 新任务 {new.id}", level="info"))
    session.add(TaskEvent(task_id=new.id,
                          message=f"从 {task_id} 续跑（原进度 {old.progress}% {old.step}）", level="info"))
    await session.commit()
    await session.refresh(new)
    return {"ok": True, "task": _task_dict(new), "resumed_from": task_id}


@router.post("/{task_id}/retry")
async def retry_task(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """重跑失败任务：进度归零从头开始（区别于 resume 保留断点）。"""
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
    session.add(TaskEvent(task_id=task_id, message=f"已重跑 → 新任务 {new.id}", level="info"))
    session.add(TaskEvent(task_id=new.id, message=f"从 {task_id} 重新开始（进度归零）", level="info"))
    await session.commit()
    await session.refresh(new)
    return {"ok": True, "task": _task_dict(new), "retried_from": task_id}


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
            "created_at": t.created_at.isoformat() if t.created_at else None,
        })
        cur = _payload(t).get("_resume_of")
    chain.reverse()
    return {"ok": True, "chain": chain}
