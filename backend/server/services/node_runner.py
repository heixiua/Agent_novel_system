"""节点执行器：把 run() 里内嵌的记录器/评审器抽出来（2026-12-09）。

**为什么抽**：`book_bootstrap_service.run()` 已涨到 520+ 行，超过 E1 的 1300 行硬阈值
（整个文件 1630 行）。其中「记录节点 + 跑评审 + 校验产出」这三件事与业务流程无关，
是横切关注点，抽出来能让 `run()` 瘦身，也让这些能力能被其它 runner（比如一键下一章）复用。

**边界**：
- 本模块只管「记录/评审/校验」，不碰 prompt 渲染与落盘；
- 需要 `hooks`（进度上报）、`llm_service._chat`、`get_prompt` 三个依赖，用参数注入，
  不在模块顶层 import（避免循环依赖）。
"""
from __future__ import annotations

import json
from typing import Any, Callable

from sqlalchemy import select

from lib.config import settings
from lib.models import NodeRun, Task
from server.services import node_contract as nc


def node_retry_limit() -> int:
    """返回节点级重试上限（单一来源 settings.bootstrap_node_retries）。"""
    return max(0, int(settings.bootstrap_node_retries))


def run_node_with_retry(
    node_id: str,
    gen_fn: Callable[[int, str], Any],
    validate_fn: Callable[[Any], Any],
    *,
    max_retries: int | None = None,
    correction_fn: Callable[[Exception, Any, int], str] | None = None,
    on_retry: Callable[[dict[str, Any]], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[Any, int]:
    """节点级重试：gen_fn(attempt, correction)→validate_fn(输出)，失败带 correction 只重调本节点，返回(结果,尝试次数)。"""
    limit = node_retry_limit() if max_retries is None else max(0, int(max_retries))
    correction = ""
    last_err: Exception | None = None
    raw: Any = None
    for attempt in range(1, limit + 2):
        if cancel_check is not None and cancel_check():
            raise RuntimeError(f"节点 {node_id} 用户取消")
        raw = None
        try:
            raw = gen_fn(attempt, correction)
            return validate_fn(raw), attempt
        except Exception as e:  # noqa: BLE001 - 校验/模型失败走节点级重试
            if cancel_check is not None and cancel_check():
                raise
            last_err = e
            try:
                built = correction_fn(e, raw, attempt) if correction_fn else str(e)
            except Exception:  # noqa: BLE001 - 纠偏提示构造失败不掩盖原错
                built = str(e)
            correction = str(built or e)
            if on_retry is not None:
                try:
                    on_retry({"node": node_id, "attempt": attempt,
                              "error": str(e), "correction": correction})
                except Exception:  # noqa: BLE001 - 审计失败不阻断主流程
                    pass
            if attempt > limit:
                break
    assert last_err is not None
    raise last_err


class NodeRunner:
    """节点执行记录器 + 评审器 + 产出校验器。

    用法（在 run() 里）：
        runner = NodeRunner(book_id=book_id, hooks=hooks, qc_model=qc_model,
                            chat=llm_service._chat, get_prompt=get_prompt)
        runner.record("core", True, list(core_files), summary="书名《X》")
        runner.check_outputs("core", list(core_files))
        rv = runner.review("storyline", "故事线节点", content)
        if rv["exit"] == "修改":
            ...重做...
    """

    def __init__(
        self,
        *,
        book_id: str,
        hooks: Any,
        qc_model: str,
        chat: Callable[..., dict],
        get_prompt: Callable[[str], Any],
        cancel_check: Callable[[], bool] | None = None,
        workflow: nc.WorkflowTemplate | None = None,
        task_id: str = "",
    ) -> None:
        self.book_id = book_id
        self.hooks = hooks
        self.qc_model = qc_model
        self._chat = chat
        self._get_prompt = get_prompt
        self._cancel = cancel_check or (lambda: False)
        self.workflow = workflow or nc.load_workflow("book_bootstrap")
        self.task_id = str(task_id or getattr(hooks, "task_id", "") or "")
        self.results: list[nc.NodeResult] = []
        self.retry_log: list[dict[str, Any]] = []

    def note_retry(self, record: dict[str, Any]) -> None:
        """记一条节点级重试审计（节点/阶段/attempt/失败原因/correction），随 node_runs 落盘。"""
        item = {
            "node": str(record.get("node") or ""),
            "stage": str(record.get("stage") or ""),
            "attempt": max(1, int(record.get("attempt") or 1)),
            "error": str(record.get("error") or "")[:500],
            "correction": str(record.get("correction") or "")[:1000],
        }
        self.retry_log.append(item)

    # ---------- 记录 ----------
    def record(
        self,
        node: str,
        ok: bool,
        produces: list[str],
        *,
        summary: str = "",
        error: str = "",
        attempt: int = 1,
        exit_code: str = "",
        reason: str = "",
    ) -> nc.NodeResult:
        """记一个节点的执行结果，并立刻写进 checkpoint（前端/复盘能看到）。"""
        spec = nc.get_node_spec(node, self.workflow)
        kind = spec.kind if spec else ("review" if ":" in str(node) else "agent")
        status = "done" if ok else "skipped"
        if not reason:
            if kind == "review":
                reason = "review"
            elif not self.results:
                reason = "entry"
            else:
                reason = "handoff"
        r = nc.NodeResult(
            node=node, ok=ok, session_id=nc.new_session_id(), summary=summary,
            produces=sorted(produces), error=error, attempt=attempt, exit=exit_code,
            kind=kind, status=status, reason=reason,
        )
        self.results.append(r)
        try:
            self.hooks.checkpoint({
                "stage": "nodes",
                "book_id": self.book_id,
                "node_chain": self.report(),
            })
        except Exception:
            pass
        return r

    async def persist(self, session: Any, *, task_id: str | None = None) -> list[NodeRun]:
        """把本次执行结果批量写进 node_runs（6 态表）。"""
        tid = str(task_id or self.task_id or "")
        rows = await persist_results(
            session, tid, self.results,
            book_id=self.book_id, workflow=self.workflow,
        )
        await persist_node_retries(
            session, tid, self.retry_log,
            book_id=self.book_id, workflow=self.workflow,
        )
        return rows

    def check_outputs(self, node: str, produces: list[str]) -> None:
        """校验节点是否产出了它声明的东西；缺了立刻报「哪个节点（哪个 agent）缺什么」。"""
        spec = nc.get_node_spec(node, self.workflow)
        if spec is None:
            return
        ok, missing = nc.verify_node_outputs(spec, produces)
        if not ok:
            raise ValueError(
                f"节点 {node}（{spec.agent}）声明要产出但没给：{', '.join(missing)}")

    def report(self) -> dict:
        """返回节点链执行结果报告。"""
        return nc.node_chain_report(self.results)

    # ---------- 评审 ----------
    def review(
        self,
        node: str,
        target_name: str,
        content: str,
        *,
        attempt: int = 1,
        max_attempt: int = 2,
    ) -> dict:
        """跑一次评审。**失败不阻断**——评审挂了按通过放行，不让整本书卡死。"""
        spec = nc.get_node_spec(node, self.workflow)
        if spec is None:
            return {"exit": "通过", "summary": "（无节点声明，跳过评审）"}
        if not (content or "").strip():
            # 空内容直接判修改：这比让模型瞎评更诚实（2026-12-09 实跑踩过传空串）
            return {"exit": "修改", "summary": "提交内容为空，无法评审",
                    "problems": [{"level": "P1", "where": "全文", "why": "内容为空",
                                  "fix": "重新生成后再提交"}]}
        try:
            prompt = self._get_prompt("book_review").render(
                **nc.review_prompt_vars(spec, target_name, content))
            rr = self._chat("qc", [{"role": "user", "content": prompt}],
                            max_tokens=2000, timeout=180,
                            model=self.qc_model, cancel_check=self._cancel)
            if not rr.get("ok"):
                return {"exit": "通过",
                        "summary": f"评审调用失败，按通过放行：{str(rr.get('error'))[:60]}"}
            res = nc.parse_review(rr.get("text") or "", attempt=attempt,
                                  max_attempt=max_attempt)
            summary = res.get("summary") or ""
            if res.get("handoff"):
                summary = f"{summary}｜{res['handoff']}" if summary else res["handoff"]
            self.record(f"{node}:review", True, [], summary=summary,
                        exit_code=res.get("exit") or "", attempt=attempt)
            return res
        except Exception as e:  # noqa: BLE001
            return {"exit": "通过", "summary": f"评审异常，按通过放行：{str(e)[:60]}"}


# ============ 阶段H：节点运行态数据层（node_runs） ============

def _parse_produces(raw: str) -> list[str]:
    try:
        v = json.loads(raw or "[]")
        return [str(x) for x in v] if isinstance(v, list) else []
    except Exception:  # noqa: BLE001
        return []


def node_run_dict(r: NodeRun) -> dict[str, Any]:
    """NodeRun ORM → API 字典（字段对齐调研：node_id/kind/agent/status/attempt/reason/exit/session_id/summary/produces/task_id）。"""
    status = str(r.status or "todo")
    return {
        "id": r.id,
        "book_id": r.book_id,
        "task_id": r.task_id,
        "workflow_id": r.workflow_id,
        "node_id": r.node_id,
        "kind": r.kind,
        "agent": r.agent,
        "status": status,
        "status_label": nc.NODE_STATUS_LABELS.get(status, status),
        "attempt": int(r.attempt or 1),
        "reason": r.reason or "",
        "exit": r.exit or "",
        "session_id": r.session_id or "",
        "summary": r.summary or "",
        "produces": _parse_produces(r.produces),
        "error": r.error or "",
        "created_at": r.created_at.isoformat() if r.created_at else "",
        "updated_at": r.updated_at.isoformat() if r.updated_at else "",
    }


def workflow_for_task(task: Task) -> nc.WorkflowTemplate | None:
    """任务 kind → workflow 模板（一键开书 kind=book_bootstrap）。"""
    kind = str(getattr(task, "kind", "") or "")
    if not kind:
        return None
    try:
        return nc.load_workflow(kind)
    except Exception:  # noqa: BLE001
        return None


def _latest_rows(rows: list[NodeRun]) -> dict[str, NodeRun]:
    out: dict[str, NodeRun] = {}
    for r in rows:
        cur = out.get(r.node_id)
        if cur is None or int(r.attempt or 1) > int(cur.attempt or 1):
            out[r.node_id] = r
    return out


async def _task_rows(session: Any, task_id: str) -> list[NodeRun]:
    return list((await session.execute(
        select(NodeRun).where(NodeRun.task_id == task_id).order_by(NodeRun.created_at, NodeRun.id)
    )).scalars().all())


async def ensure_task_nodes(
    session: Any,
    task_id: str,
    *,
    book_id: str = "",
    workflow: nc.WorkflowTemplate | None = None,
) -> dict[str, NodeRun]:
    """确保一个任务的每个模板节点都有一条 node_run（幂等）；返回 node_id→最新行。"""
    wf = workflow or nc.load_workflow("book_bootstrap")
    rows = await _task_rows(session, task_id)
    latest = _latest_rows(rows)
    changed = False
    for spec in wf.nodes:
        if spec.name in latest:
            continue
        r = NodeRun(
            book_id=str(book_id or ""), task_id=str(task_id or ""),
            workflow_id=wf.id, node_id=spec.name, kind=spec.kind,
            agent=spec.agent, status="todo", attempt=1, reason="", exit="",
            session_id=nc.new_session_id(), summary="", produces="[]", error="",
        )
        session.add(r)
        latest[spec.name] = r
        changed = True
    if changed:
        await session.flush()
    return latest


async def persist_results(
    session: Any,
    task_id: str,
    results: list[nc.NodeResult],
    *,
    book_id: str = "",
    workflow: nc.WorkflowTemplate | None = None,
) -> list[NodeRun]:
    """把 NodeRunner 的结果批量 upsert 到 node_runs。"""
    wf = workflow or nc.load_workflow("book_bootstrap")
    if not task_id:
        return []
    latest = await ensure_task_nodes(session, task_id, book_id=book_id, workflow=wf)
    for res in results:
        spec = nc.get_node_spec(res.node, wf)
        row = latest.get(res.node)
        if row is None:
            row = NodeRun(
                book_id=str(book_id or ""), task_id=str(task_id),
                workflow_id=wf.id, node_id=res.node,
                kind=(spec.kind if spec else res.kind),
                agent=(spec.agent if spec else ""),
                session_id=res.session_id or nc.new_session_id(),
            )
            session.add(row)
            latest[res.node] = row
        row.kind = spec.kind if spec else (res.kind or row.kind or "agent")
        row.agent = spec.agent if spec else (row.agent or "")
        row.status = res.status if nc.validate_node_status(res.status) else ("done" if res.ok else "skipped")
        row.attempt = max(1, int(res.attempt or 1))
        row.reason = res.reason or row.reason or ("review" if res.kind == "review" else "handoff")
        row.exit = res.exit or ""
        row.session_id = res.session_id or row.session_id or nc.new_session_id()
        row.summary = res.summary or ""
        row.produces = json.dumps(sorted(set(res.produces or [])), ensure_ascii=False)
        row.error = res.error or ""
    await session.flush()
    return list(latest.values())


async def persist_node_retries(
    session: Any,
    task_id: str,
    retries: list[dict[str, Any]],
    *,
    book_id: str = "",
    workflow: nc.WorkflowTemplate | None = None,
) -> list[NodeRun]:
    """把节点级重试审计写进 node_runs 表（node_id=<节点>:retry，error=失败原因，summary=correction）。"""
    if not str(task_id or "").strip() or not retries:
        return []
    wf = workflow or nc.load_workflow("book_bootstrap")
    rows: list[NodeRun] = []
    for item in retries:
        node = str(item.get("node") or "").strip() or "unknown"
        spec = nc.get_node_spec(node, wf)
        stage = str(item.get("stage") or "").strip()
        error = str(item.get("error") or "")[:1000]
        if stage:
            error = f"[{stage}] {error}"[:1000]
        row = NodeRun(
            book_id=str(book_id or ""), task_id=str(task_id),
            workflow_id=wf.id, node_id=f"{node}:retry",
            kind=(spec.kind if spec else "agent"), agent=(spec.agent if spec else ""),
            status="skipped", attempt=max(1, int(item.get("attempt") or 1)),
            reason="node_retry", exit="",
            session_id=nc.new_session_id(),
            summary=str(item.get("correction") or "")[:2000],
            produces="[]", error=error,
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    return rows


async def transition_node_status(
    session: Any,
    task_id: str,
    node_id: str,
    new_status: str,
    *,
    reason: str = "",
    exit_name: str | None = None,
    summary: str | None = None,
    produces: list[str] | None = None,
    error: str = "",
    workflow: nc.WorkflowTemplate | None = None,
    book_id: str = "",
) -> NodeRun:
    """把某节点推进到新状态（校验 6 态与流转表）。供实测/动作层复用。"""
    if not nc.validate_node_status(new_status):
        raise ValueError(f"未知节点状态：{new_status}（可选：{'/'.join(nc.NODE_STATUSES)}）")
    wf = workflow or nc.load_workflow("book_bootstrap")
    latest = await ensure_task_nodes(session, task_id, book_id=book_id, workflow=wf)
    row = latest.get(node_id)
    if row is None:
        raise KeyError(f"节点不存在：{node_id}")
    old = str(row.status or "todo")
    if old != new_status and not nc.can_transition_status(old, new_status):
        raise ValueError(f"节点 {node_id} 状态不能从 {old} 直接进入 {new_status}")
    row.status = new_status
    if reason:
        row.reason = reason
    if exit_name is not None:
        row.exit = exit_name
    if summary is not None:
        row.summary = summary
    if produces is not None:
        row.produces = json.dumps(sorted(set(produces)), ensure_ascii=False)
    if error:
        row.error = error
    await session.flush()
    return row


async def node_step_payload(session: Any, task: Task, node_id: str) -> dict[str, Any]:
    """agent 步骤接口数据：本节点 task + 契约 + 交接摘要 + 独立 session。"""
    wf = workflow_for_task(task)
    if wf is None:
        raise ValueError(f"任务 kind={getattr(task, 'kind', '')} 没有对应的 workflow 模板")
    latest = await ensure_task_nodes(
        session, task.id, book_id=str(getattr(task, "book_id", "") or ""), workflow=wf)
    spec = wf.node(node_id)
    if spec is None:
        raise KeyError(f"节点不存在：{node_id}")
    row = latest[node_id]
    if not row.session_id:
        row.session_id = nc.new_session_id()
        await session.flush()

    idx = [n.name for n in wf.nodes].index(node_id)
    handoff: dict[str, Any] = {}
    prior_summary = ""
    for prev in reversed(wf.nodes[:idx]):
        prow = latest.get(prev.name)
        if prow is not None and (prow.status == "done" or prow.summary):
            handoff = {
                "from_node": prow.node_id,
                "from_agent": prow.agent,
                "exit": prow.exit or "",
                "summary": prow.summary or "",
                "session_id": prow.session_id or "",
                "attempt": int(prow.attempt or 1),
                "status": prow.status,
            }
            prior_summary = prow.summary or ""
            if prow.status == "done":
                break
    contract = {
        "requires": list(spec.requires),
        "produces": list(spec.produces),
        "can_write": list(spec.can_write),
        "exits": spec.exits_list(),
        "task": spec.task,
        "agent": spec.agent,
        "kind": spec.kind,
        "pause": spec.pause,
    }
    payload_obj: dict[str, Any] = {}
    try:
        v = json.loads(task.payload or "{}")
        if isinstance(v, dict):
            payload_obj = v
    except Exception:  # noqa: BLE001
        pass
    try:
        ckpt_obj = json.loads(task.checkpoint or "{}")
    except Exception:  # noqa: BLE001
        ckpt_obj = {}
    task_dict = {
        "id": task.id, "kind": task.kind, "book_id": task.book_id,
        "status": task.status, "step": task.step, "progress": task.progress,
        "payload": payload_obj, "result": task.result, "error": task.error,
        "checkpoint": ckpt_obj,
    }
    return {
        "ok": True,
        "task": task_dict,
        "workflow": {
            "id": wf.id, "title": wf.title, "version": wf.version,
            "entry": wf.entry, "end": wf.end, "nodes": wf.node_ids(),
        },
        "node_id": node_id,
        "node_index": idx + 1,
        "node_total": len(wf.nodes),
        "node": {
            "id": spec.name,
            "kind": spec.kind,
            "agent": spec.agent,
            "is_review": spec.is_review,
            "status": row.status,
            "status_label": nc.NODE_STATUS_LABELS.get(row.status, row.status),
            "attempt": int(row.attempt or 1),
            "reason": row.reason or "",
            "exit": row.exit or "",
            "session_id": row.session_id or "",
            "summary": row.summary or "",
            "produces": _parse_produces(row.produces),
            "error": row.error or "",
            "task": spec.task,
            "pause": spec.pause,
            "requires": list(spec.requires),
            "produces_spec": list(spec.produces),
            "can_write": list(spec.can_write),
            "exits": spec.exits_list(),
        },
        "task_text": spec.task,
        "contract": contract,
        "handoff": handoff,
        "handoff_summary": prior_summary,
        "session": {
            "id": row.session_id,
            "independent": True,
            "task_id": task.id,
            "node_id": node_id,
            "book_id": row.book_id or task.book_id,
        },
    }


async def node_action(
    session: Any,
    task: Task,
    node_id: str,
    action: str,
    *,
    note: str = "",
    exit_name: str = "",
    summary: str | None = None,
    produces: list[str] | None = None,
    ok: bool = True,
) -> dict[str, Any]:
    """节点级动作：revise / restart / switch / finish（数据层，不调模型）。"""
    wf = workflow_for_task(task)
    if wf is None:
        raise ValueError(f"任务 kind={getattr(task, 'kind', '')} 没有对应的 workflow 模板")
    latest = await ensure_task_nodes(
        session, task.id, book_id=str(getattr(task, "book_id", "") or ""), workflow=wf)
    spec = wf.node(node_id)
    if spec is None:
        raise KeyError(f"节点不存在：{node_id}")
    row = latest[node_id]
    affected = wf.downstream(node_id)
    if action == "revise":
        if row.status not in ("todo", "done", "skipped", "waiting"):
            raise ValueError(f"节点 {node_id} 当前状态 {row.status} 不能修改重跑")
        row.attempt = int(row.attempt or 1) + 1
        row.reason = "revise"
        row.status = "todo"
        row.exit = ""
        row.error = ""
        if note:
            row.error = ""  # note 只回传，不污染错误字段
        await session.flush()
        return {"ok": True, "action": "revise", "node_run": node_run_dict(row),
                "node_id": node_id, "attempt": row.attempt, "reason": "revise",
                "note": note, "affected_downstream": affected}
    if action == "restart":
        row.attempt = int(row.attempt or 1) + 1
        row.reason = "restart"
        row.status = "todo"
        row.exit = ""
        row.error = ""
        reset: list[str] = [node_id]
        for d in affected:
            drow = latest.get(d)
            if drow is not None and drow.status not in ("todo", ""):
                drow.status = "skipped"
                drow.reason = "restart"
                drow.exit = ""
                drow.error = ""
                reset.append(d)
        await session.flush()
        return {"ok": True, "action": "restart", "node_run": node_run_dict(row),
                "node_id": node_id, "attempt": row.attempt, "reason": "restart",
                "affected_downstream": affected, "reset_nodes": reset}
    if action == "switch":
        if not exit_name:
            raise ValueError("switch 需要 exit（出口名）")
        if exit_name not in spec.exits:
            raise ValueError(f"节点 {node_id} 没有出口「{exit_name}」；可选：{'/'.join(spec.exits) or '无'}")
        row.reason = "switch"
        row.exit = exit_name
        row.status = "done"
        row.error = ""
        nxt = spec.exits.get(exit_name, "")
        await session.flush()
        return {"ok": True, "action": "switch", "node_run": node_run_dict(row),
                "node_id": node_id, "exit": exit_name, "next_node": nxt,
                "affected_downstream": wf.downstream(nxt) if nxt else []}
    if action == "finish":
        ex = exit_name
        if ex:
            if spec.exits and ex not in spec.exits:
                raise ValueError(f"节点 {node_id} 没有出口「{ex}」；可选：{'/'.join(spec.exits) or '无'}")
        elif spec.exits:
            ex = "通过" if "通过" in spec.exits else next(iter(spec.exits))
        row.status = "done" if ok else "skipped"
        row.exit = ex
        row.reason = row.reason or ("review" if spec.is_review else "handoff")
        if summary is not None:
            row.summary = summary
        if produces is not None:
            row.produces = json.dumps(sorted(set(produces)), ensure_ascii=False)
        row.error = "" if ok else (row.error or "节点未通过")
        nxt = spec.exits.get(ex, "") if ex else wf.next_node(node_id)
        await session.flush()
        return {"ok": True, "action": "finish", "node_run": node_run_dict(row),
                "node_id": node_id, "exit": ex, "next_node": nxt,
                "workflow_finished": not bool(nxt)}
    raise ValueError(f"未知节点动作：{action}（可选：revise/restart/switch/finish）")


async def finish_workflow(session: Any, task: Task, *, reason: str = "stopped") -> list[NodeRun]:
    """结束工作流：把未完成节点标 skipped（不覆盖已完成节点）。"""
    wf = workflow_for_task(task)
    if wf is None:
        raise ValueError(f"任务 kind={getattr(task, 'kind', '')} 没有对应的 workflow 模板")
    latest = await ensure_task_nodes(
        session, task.id, book_id=str(getattr(task, "book_id", "") or ""), workflow=wf)
    for row in latest.values():
        if row.status not in ("done", "skipped"):
            row.status = "skipped"
            row.reason = reason
            row.exit = ""
    await session.flush()
    return [latest[n.name] for n in wf.nodes if n.name in latest]
