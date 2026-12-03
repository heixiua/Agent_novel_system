"""任务与运行记录（/api/tasks/*）

职责：任务列表、详情、事件流、断点续跑、重跑、续跑链。
"""
from __future__ import annotations
import importlib
import sys

from infra.io_utils import send_json
from infra.paths import STATIC


def _store():
    """延迟加载 tasks.store（避免循环导入 + 支持热重载）。"""
    sys.path.insert(0, str(STATIC))
    import tasks.store as s
    importlib.reload(s)
    s.init_db()
    return s


def handle(h, parts, method: str, query: dict) -> bool:
    if len(parts) < 2 or parts[0] != "api" or parts[1] != "tasks":
        return False
    try:
        S = _store()
    except Exception as e:
        send_json(h, 500, {"ok": False, "error": f"tasks 模块加载失败：{e}"})
        return True

    # /api/tasks/<id>/resume|retry  (POST)
    if len(parts) == 4 and parts[3] in ("resume", "retry"):
        if method != "POST":
            send_json(h, 405, {"ok": False, "error": "需 POST"}); return True
        tid = parts[2]
        try:
            nid = S.resume_task(tid) if parts[3] == "resume" else S.retry_task(tid)
            send_json(h, 200, {"ok": True, "new_task": nid,
                               "chain": S.resume_chain(nid)})
        except ValueError as e:
            send_json(h, 400, {"ok": False, "error": str(e)})
        return True

    # /api/tasks/<id>/events  /chain  (GET)
    if len(parts) == 4 and parts[3] in ("events", "chain"):
        tid = parts[2]
        if parts[3] == "events":
            send_json(h, 200, {"ok": True, "events": S.get_events(tid)})
        else:
            send_json(h, 200, {"ok": True, "chain": S.resume_chain(tid)})
        return True

    # /api/tasks/<id>  (GET)
    if len(parts) == 3:
        t = S.get_task(parts[2])
        if not t:
            send_json(h, 404, {"ok": False, "error": "任务不存在"}); return True
        send_json(h, 200, {"ok": True, "task": t, "events": S.get_events(parts[2], 200)})
        return True

    # /api/tasks  (GET 列表+统计)
    if len(parts) == 2:
        state = (query.get("state") or [None])[0]
        book = (query.get("book") or [None])[0]
        kind = (query.get("kind") or [None])[0]
        limit = int((query.get("limit") or ["50"])[0])
        send_json(h, 200, {"ok": True, "stats": S.stats(),
                           "tasks": S.list_tasks(state=state, book=book,
                                                 kind=kind, limit=limit)})
        return True

    return False
