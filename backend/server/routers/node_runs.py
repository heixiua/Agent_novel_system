"""阶段H：节点执行层 API（数据层，UI 后置）。

提供：
- GET  /api/tasks/{task_id}/nodes                         任务节点运行态列表
- GET  /api/tasks/{task_id}/nodes/{node_id}/step           agent 步骤接口（task+契约+交接摘要+独立 session）
- POST /api/tasks/{task_id}/nodes/{node_id}/revise         修改某节点重跑（attempt+1, reason=revise）
- POST /api/tasks/{task_id}/nodes/{node_id}/restart        从某节点重来（下游未完成执行作废）
- POST /api/tasks/{task_id}/nodes/{node_id}/switch         切换出口
- POST /api/tasks/{task_id}/nodes/{node_id}/finish         完成节点并选出口
- POST /api/tasks/{task_id}/finish                         结束工作流（未完成节点标 skipped）
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import User
from server.auth import get_current_user
from server.services import node_runner as nr

router = APIRouter()


class NodeActionIn(BaseModel):
    note: str = ""
    exit: str = ""
    summary: str | None = None
    produces: list[str] | None = None
    ok: bool = True


async def _task_or_404(task_id: str, user: User, session: AsyncSession):
    from server.routers.tasks import _own_task

    return await _own_task(task_id, user, session)


def _wf_or_404(task):
    wf = nr.workflow_for_task(task)
    if wf is None:
        raise HTTPException(status_code=404, detail=f"任务 kind={task.kind} 没有对应的 workflow 模板")
    return wf


@router.get("/tasks/{task_id}/nodes")
async def list_task_nodes(
    task_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出任务各节点运行态（含任务/暂停/出口信息）。"""
    t = await _task_or_404(task_id, user, session)
    wf = _wf_or_404(t)
    latest = await nr.ensure_task_nodes(session, t.id, book_id=t.book_id, workflow=wf)
    await session.commit()
    nodes = []
    for spec in wf.nodes:
        row = latest.get(spec.name)
        if row is not None:
            d = nr.node_run_dict(row)
            d["task"] = spec.task
            d["pause"] = spec.pause
            d["exits"] = spec.exits_list()
            nodes.append(d)
    return {
        "ok": True,
        "task_id": t.id,
        "workflow": {"id": wf.id, "title": wf.title, "version": wf.version,
                     "entry": wf.entry, "end": wf.end},
        "nodes": nodes,
    }


@router.get("/tasks/{task_id}/nodes/{node_id}/step")
async def get_node_step(
    task_id: str,
    node_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """返回指定节点步骤载荷，缺失或非法转 HTTP 错误。"""
    t = await _task_or_404(task_id, user, session)
    _wf_or_404(t)
    try:
        data = await nr.node_step_payload(session, t, node_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'")) from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    await session.commit()
    return data


async def _do_action(task_id: str, node_id: str, action: str,
                     body: NodeActionIn | None,
                     user: User, session: AsyncSession) -> dict:
    t = await _task_or_404(task_id, user, session)
    _wf_or_404(t)
    b = body or NodeActionIn()
    try:
        res = await nr.node_action(
            session, t, node_id, action,
            note=b.note, exit_name=b.exit, summary=b.summary,
            produces=b.produces, ok=b.ok,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'")) from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    await session.commit()
    res["task_id"] = t.id
    return res


@router.post("/tasks/{task_id}/nodes/{node_id}/revise")
async def revise_node(task_id: str, node_id: str, body: NodeActionIn | None = None,
                      user: User = Depends(get_current_user),
                      session: AsyncSession = Depends(get_session)) -> dict:
    """对节点执行 revise 退回重做动作并返回结果。"""
    return await _do_action(task_id, node_id, "revise", body, user, session)


@router.post("/tasks/{task_id}/nodes/{node_id}/restart")
async def restart_node(task_id: str, node_id: str, body: NodeActionIn | None = None,
                       user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> dict:
    """对节点执行 restart 动作（重新开始）并返回结果。"""
    return await _do_action(task_id, node_id, "restart", body, user, session)


@router.post("/tasks/{task_id}/nodes/{node_id}/switch")
async def switch_node(task_id: str, node_id: str, body: NodeActionIn | None = None,
                      user: User = Depends(get_current_user),
                      session: AsyncSession = Depends(get_session)) -> dict:
    """按指定出口对节点执行 switch 跳转并返回结果。"""
    b = body or NodeActionIn()
    if not b.exit:
        raise HTTPException(status_code=400, detail="switch 需要 exit（出口名）")
    return await _do_action(task_id, node_id, "switch", b, user, session)


@router.post("/tasks/{task_id}/nodes/{node_id}/finish")
async def finish_node(task_id: str, node_id: str, body: NodeActionIn | None = None,
                      user: User = Depends(get_current_user),
                      session: AsyncSession = Depends(get_session)) -> dict:
    """对节点执行 finish 动作（标记完成）并返回结果。"""
    return await _do_action(task_id, node_id, "finish", body, user, session)


@router.post("/tasks/{task_id}/finish")
async def finish_task_workflow(task_id: str, user: User = Depends(get_current_user),
                               session: AsyncSession = Depends(get_session)) -> dict:
    """结束整条任务工作流并返回各节点运行态。"""
    t = await _task_or_404(task_id, user, session)
    wf = _wf_or_404(t)
    rows = await nr.finish_workflow(session, t)
    await session.commit()
    return {
        "ok": True, "action": "finish_workflow", "task_id": t.id,
        "workflow_id": wf.id,
        "nodes": [nr.node_run_dict(r) for r in rows],
    }