"""单机后台任务 worker：生成请求立即返回 task_id，真正在后台跑。

豆包审查 B-P0：原来生成接口在 HTTP 请求里同步调 LLM，任务表只是旁路记账，
`resume` 只复制一条 pending 任务、没有消费端 —— 断点续跑是假的。

本模块提供真消费端：
- `submit(kind, book_id, payload, runner)`：登记任务入队，立即返回 task_id
- 后台线程池取任务执行，边跑边写 progress/step/checkpoint 到 DB
- 超时/异常 → 任务标 failed 并释放幂等键
- 支持 cancel：任务在等待队列里可取消；运行中的打标记（runner 自行检查）
- 单 worker 线程（单机版够用，避免 SQLite 写锁竞争）

runner 签名：`runner(payload: dict, hooks: HookSet) -> dict`
    hooks.progress(step, pct, note=None)   更新进度
    hooks.checkpoint(dict)                 存断点
    hooks.cancelled() -> bool              是否被要求取消
"""
from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger("novel.worker")

_MAX_QUEUE = 32
_QUEUE: "queue.Queue[str]" = queue.Queue(maxsize=_MAX_QUEUE)
_CANCEL: set[str] = set()
_LOCK = threading.Lock()
_WORKER: threading.Thread | None = None
_RUNNING_TASK: str = ""


@dataclass
class HookSet:
    task_id: str
    _cancel_check: Callable[[], bool] = field(default=lambda: False)

    def progress(self, step: str = "", pct: int | None = None, note: str | None = None) -> None:
        """更新进度。step/pct/note 都可选。"""
        _update_task(self.task_id, step=step or "", progress=pct, event=note)

    def checkpoint(self, data: dict[str, Any]) -> None:
        """写入当前任务步骤的检查点数据。"""
        _update_task(self.task_id, checkpoint=data)

    def cancelled(self) -> bool:
        """返回任务是否已被请求取消。"""
        return self._cancel_check()


def _run_async(coro):
    """在任意上下文里跑协程。

    - 当前线程没有事件循环 → asyncio.run()
    - 当前线程**已有**运行中的事件循环（runner 内部用 asyncio.run 建了循环，
      而 hooks 又要在同一线程写库）→ 在该循环里用 run_until_complete 局部推进，
      不能嵌套 asyncio.run（会 RuntimeError）
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # 没有运行中的循环
        return asyncio.run(coro)
    # 有循环：在同一循环里执行（runner 的协程正在等我们，用 run_until_complete 会死锁，
    # 所以改用 run_coroutine_threadsafe 不行——同一线程。稳妥做法：临时新建线程跑。
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(lambda: asyncio.run(coro)).result(timeout=60)


def _update_task(task_id: str, **kw) -> None:
    """更新任务字段（每次独立 session，避免长事务锁库）。"""
    from lib.db import get_session_factory
    from lib.models import Task, TaskEvent
    from sqlalchemy import select

    async def _go():
        factory = get_session_factory()
        async with factory() as s:
            t = (await s.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
            if t is None:
                return
            if "step" in kw and kw["step"]:
                t.step = kw["step"]
            if "progress" in kw and kw["progress"] is not None:
                t.progress = max(0, min(100, int(kw["progress"])))
            if "checkpoint" in kw and kw["checkpoint"] is not None:
                import json as _j

                t.checkpoint = _j.dumps(kw["checkpoint"], ensure_ascii=False)
            if kw.get("event"):
                s.add(TaskEvent(task_id=task_id, message=str(kw["event"])))
            await s.commit()

    try:
        _run_async(_go())
        log.debug("任务 %s 更新成功：%s", task_id, {k: v for k, v in kw.items() if k != "checkpoint"})
    except Exception as e:  # noqa: BLE001
        log.warning("更新任务 %s 失败：%s", task_id, e, exc_info=True)

def _finish(task_id: str, status: str, result: str = "", error: str = "") -> None:
    from lib.db import get_session_factory
    from lib.models import Task, TaskEvent
    from sqlalchemy import select

    async def _go():
        factory = get_session_factory()
        async with factory() as s:
            t = (await s.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
            if t is None:
                return
            t.status = status
            if result:
                t.result = result
            if error:
                t.error = error[:2000]
            if status == "succeeded":
                t.progress = 100
            s.add(TaskEvent(task_id=task_id, message=f"任务{status}",
                            level="info" if status == "succeeded" else "warning"))
            await s.commit()

    try:
        _run_async(_go())
    except Exception as e:  # noqa: BLE001
        log.warning("结束任务 %s 失败：%s", task_id, e)


def _pause(task_id: str, result: dict) -> None:
    """阶段E：runner 返回 {"_paused": True, "paused_at": ...} → 任务置等待态（paused）。

    与 failed/cancelled 不同：已落盘的草稿/断点保留，作者点「继续」后
    （POST /api/tasks/{id}/continue）创建续跑任务从停点接着跑。
    """
    from lib.db import get_session_factory
    from lib.models import Task, TaskEvent
    from sqlalchemy import select

    async def _go():
        factory = get_session_factory()
        async with factory() as s:
            t = (await s.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
            if t is None:
                return
            t.status = "paused"
            t.result = _json_dumps(result)
            at = str(result.get("paused_at") or "?")
            s.add(TaskEvent(
                task_id=task_id,
                message=f"任务停在 {at} 步，等待作者确认后继续（断点草稿已保留）",
                level="warning",
            ))
            await s.commit()

    try:
        _run_async(_go())
    except Exception as e:  # noqa: BLE001
        log.warning("暂停任务 %s 失败：%s", task_id, e)


def _load_payload(task_id: str) -> dict | None:
    from lib.db import get_session_factory
    from lib.models import Task
    from sqlalchemy import select
    import json as _j

    async def _go():
        factory = get_session_factory()
        async with factory() as s:
            t = (await s.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
            if t is None or t.status != "pending":
                return None
            t.status = "running"
            await s.commit()
            try:
                return _j.loads(t.payload or "{}")
            except Exception:
                return {}

    try:
        return _run_async(_go())
    except Exception as e:  # noqa: BLE001
        log.warning("领取任务 %s 失败：%s", task_id, e)
        return None


# 任务 kind → runner 注册表
_RUNNERS: dict[str, Callable[[dict, HookSet], dict]] = {}


def register(kind: str, runner: Callable[[dict, HookSet], dict]) -> None:
    """注册指定任务类型的执行函数。"""
    _RUNNERS[kind] = runner


async def submit_async(kind: str, book_id: str, payload: dict, timeout_s: int = 900) -> dict:
    """**异步版** submit：可在 async 路由里直接 await（内部用当前事件循环）。

    登记任务并入队，立即返回。
    """
    from lib.db import get_session_factory
    from lib.models import Task, TaskEvent

    if kind not in _RUNNERS:
        return {"ok": False, "error": f"未注册的任务类型：{kind}"}

    factory = get_session_factory()
    async with factory() as s:
        t = Task(kind=kind, book_id=book_id,
                 payload=_json_dumps({**payload, "_timeout_s": timeout_s}),
                 status="pending", step="queued", progress=0)
        s.add(t)
        await s.flush()
        tid = t.id
        s.add(TaskEvent(task_id=tid, message=f"任务入队：{kind}"))
        await s.commit()

    try:
        _QUEUE.put_nowait(tid)
        return {"ok": True, "task_id": tid, "queued": True,
                "note": "已入队，后台执行；用 GET /api/tasks/{id} 查进度"}
    except queue.Full:
        _finish(tid, "failed", error="任务队列已满（最多 32 个），请稍后重试")
        return {"ok": False, "task_id": tid, "error": "任务队列已满，已标记失败"}


def submit(kind: str, book_id: str, payload: dict, timeout_s: int = 900) -> dict:
    """**同步版** submit：供非 async 上下文用（内部自己建事件循环）。"""
    from lib.db import get_session_factory
    from lib.models import Task, TaskEvent

    if kind not in _RUNNERS:
        return {"ok": False, "error": f"未注册的任务类型：{kind}"}

    async def _create():
        factory = get_session_factory()
        async with factory() as s:
            t = Task(kind=kind, book_id=book_id,
                     payload=_json_dumps({**payload, "_timeout_s": timeout_s}),
                     status="pending", step="queued", progress=0)
            s.add(t)
            await s.flush()
            tid = t.id
            s.add(TaskEvent(task_id=tid, message=f"任务入队：{kind}"))
            await s.commit()
            return tid

    try:
        tid = _run_async(_create())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"登记任务失败：{e}"}

    try:
        _QUEUE.put_nowait(tid)
        return {"ok": True, "task_id": tid, "queued": True,
                "note": "已入队，后台执行；用 GET /api/tasks/{id} 查进度"}
    except queue.Full:
        _finish(tid, "failed", error="任务队列已满（最多 32 个），请稍后重试")
        return {"ok": False, "task_id": tid, "error": "任务队列已满，已标记失败"}


def enqueue_existing(task_id: str) -> dict:
    """把**已存在**的 pending 任务 re-enqueue 进 worker 队列，不新建 Task。

    用途：resume/retry 已在路由里 commit 了新 Task，需要把它交给现有 worker 消费。
    - 任务不存在：返回错误，不炸
    - 非 pending：返回错误，不覆盖任务状态
    - 队列满：返回 ``{"ok": False, "error": "队列已满"}``，不改任务状态（仍 pending）
    """
    from lib.db import get_session_factory
    from lib.models import Task
    from sqlalchemy import select

    async def _probe():
        factory = get_session_factory()
        async with factory() as s:
            t = (await s.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
            return t.status if t is not None else None

    try:
        st = _run_async(_probe())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"读取任务失败：{e}"}
    if st is None:
        return {"ok": False, "error": "任务不存在"}
    if st != "pending":
        return {"ok": False, "error": f"任务状态 {st} 不是 pending，不能入队"}
    try:
        _QUEUE.put_nowait(task_id)
    except queue.Full:
        return {"ok": False, "error": "队列已满"}
    return {"ok": True, "task_id": task_id, "queued": True}


def _json_dumps(d: dict) -> str:
    import json as _j

    return _j.dumps(d, ensure_ascii=False)


def cancel(task_id: str) -> bool:
    """标记取消。队列里的会被 worker 跳过；运行中的由 runner 自查。"""
    with _LOCK:
        _CANCEL.add(task_id)
    _finish_if_pending(task_id)
    return True


def _finish_if_pending(task_id: str) -> None:
    from lib.db import get_session_factory
    from lib.models import Task
    from sqlalchemy import select

    async def _go():
        factory = get_session_factory()
        async with factory() as s:
            t = (await s.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
            if t is not None and t.status == "pending":
                t.status = "cancelled"
                t.error = "用户取消（入队后被取消，未执行）"
                await s.commit()

    try:
        _run_async(_go())
    except Exception:
        pass


def _is_cancelled(task_id: str) -> bool:
    with _LOCK:
        return task_id in _CANCEL


def _loop() -> None:
    global _RUNNING_TASK
    while True:
        try:
            tid = _QUEUE.get(timeout=2.0)
        except queue.Empty:
            continue
        if _is_cancelled(tid):
            with _LOCK:
                _CANCEL.discard(tid)
            _finish(tid, "cancelled", error="用户取消")
            _QUEUE.task_done()
            continue

        payload = _load_payload(tid)
        if payload is None:
            _QUEUE.task_done()
            continue

        # 找 kind
        kind = ""
        try:
            from lib.db import get_session_factory
            from lib.models import Task
            from sqlalchemy import select

            async def _k():
                factory = get_session_factory()
                async with factory() as s:
                    t = (await s.execute(select(Task).where(Task.id == tid))).scalar_one_or_none()
                    return t.kind if t else ""

            kind = _run_async(_k())
        except Exception:
            pass

        runner = _RUNNERS.get(kind)
        if runner is None:
            _finish(tid, "failed", error=f"未注册的 runner：{kind}")
            _QUEUE.task_done()
            continue

        _RUNNING_TASK = tid
        t0 = time.time()
        timeout_s = int(payload.get("_timeout_s", 900))
        hooks = HookSet(task_id=tid, _cancel_check=lambda t=tid: _is_cancelled(t))
        # 真超时：在用独立线程跑 runner，future.result(timeout) 到点强制放弃
        # （豆包审查 B-P0：原来只把 timeout_s 记日志，从不执行）
        import concurrent.futures

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1,
                                                     thread_name_prefix=f"run-{tid[:6]}")
        try:
            log.info("任务 %s 开始执行 kind=%s（上限 %ds）", tid, kind, timeout_s)
            fut = pool.submit(runner, payload, hooks)
            try:
                res = fut.result(timeout=timeout_s)
            except concurrent.futures.TimeoutError:
                # 不能强杀线程，但可以标记取消让 runner 自查后尽早退出
                with _LOCK:
                    _CANCEL.add(tid)
                _finish(tid, "failed",
                        error=f"任务超时（超过 {timeout_s} 秒），已标记失败，可重试")
                log.warning("任务 %s 超时（%ds），已标记失败", tid, timeout_s)
            else:
                if hooks.cancelled():
                    _finish(tid, "cancelled", error="用户取消")
                elif isinstance(res, dict) and res.get("_paused"):
                    _pause(tid, res)
                elif isinstance(res, dict) and res.get("_failed"):
                    _finish(tid, "failed", error=str(res.get("error") or "任务失败"))
                else:
                    _finish(tid, "succeeded", result=_json_dumps(res) if res else "")
        except Exception as e:  # noqa: BLE001
            log.warning("任务 %s 执行异常：%s", tid, e)
            _finish(tid, "failed", error=f"{type(e).__name__}: {e}")
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            dur = round(time.time() - t0, 1)
            log.info("任务 %s 结束，耗时 %.1fs（上限 %ds）", tid, dur, timeout_s)
            with _LOCK:
                _CANCEL.discard(tid)
            _RUNNING_TASK = ""
            _QUEUE.task_done()


def start_worker() -> None:
    """启动后台 worker 线程（幂等）。"""
    global _WORKER
    if _WORKER is not None and _WORKER.is_alive():
        return
    _WORKER = threading.Thread(target=_loop, name="task-worker", daemon=True)
    _WORKER.start()
    log.info("后台任务 worker 已启动（队列上限 %d）", _MAX_QUEUE)


def status() -> dict:
    """返回任务执行器状态（存活、队列、运行中任务、已注册类型）。"""
    return {"alive": bool(_WORKER and _WORKER.is_alive()),
            "queue_size": _QUEUE.qsize(),
            "running_task": _RUNNING_TASK,
            "registered_kinds": sorted(_RUNNERS)}
