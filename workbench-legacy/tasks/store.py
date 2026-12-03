"""任务与运行记录 · SQLite 存储（地基第二块）

为什么需要：
  现在长任务（生成/审查/全书跑）是黑盒——不知道跑到哪、卡在哪、断了能不能续。
  参考项目 BizNovelStudio 用 Prisma/DB 存流程状态，内容仍归文件。
  我们的原则同样：**内容归文件（可读可改可 git），状态归 DB（并发/查询/断点续跑）**。

设计要点：
  1. 一张 tasks 表存任务主体（类型/状态/进度/输入输出引用）
  2. 一张 task_events 表存事件流（每一步做了什么，可回放）
  3. 状态机：pending → running → (succeeded | failed | cancelled | paused)
  4. 不存正文！只存"引用"（书/章号/文件路径），正文永远在文件里
"""
from __future__ import annotations
import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "app.db"

# 合法状态与转移
STATES = ("pending", "running", "paused", "succeeded", "failed", "cancelled")
TERMINAL = ("succeeded", "failed", "cancelled")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,            -- generate/review/pipeline/extract/...
    book          TEXT NOT NULL DEFAULT '',
    chapter       INTEGER,
    title         TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL DEFAULT 'pending',
    progress      REAL NOT NULL DEFAULT 0,  -- 0..1
    step          TEXT NOT NULL DEFAULT '', -- 当前步骤描述
    input_json    TEXT NOT NULL DEFAULT '{}',
    result_json   TEXT NOT NULL DEFAULT '{}',
    error         TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL,
    started_at    REAL,
    finished_at   REAL,
    parent_id     TEXT,                     -- 子任务（分组任务用）
    resume_of     TEXT                      -- 断点续跑：指向原任务
);
CREATE INDEX IF NOT EXISTS idx_tasks_state   ON tasks(state);
CREATE INDEX IF NOT EXISTS idx_tasks_book    ON tasks(book, chapter);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);

CREATE TABLE IF NOT EXISTS task_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    TEXT NOT NULL,
    ts         REAL NOT NULL,
    level      TEXT NOT NULL DEFAULT 'info', -- info/warn/error
    event      TEXT NOT NULL,                -- started/step/progress/output/finished/failed
    message    TEXT NOT NULL DEFAULT '',
    data_json  TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_events_task ON task_events(task_id, id);
"""


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def init_db() -> None:
    with _conn() as c:
        c.executescript(_SCHEMA)


def _now() -> float:
    return time.time()


# --------------------------------------------------------------------------- 任务
def create_task(kind: str, *, book: str = "", chapter: int | None = None,
                title: str = "", input_data: dict | None = None,
                parent_id: str | None = None, resume_of: str | None = None) -> str:
    tid = uuid.uuid4().hex[:16]
    ts = _now()
    with _conn() as c:
        c.execute(
            """INSERT INTO tasks(id,kind,book,chapter,title,state,progress,step,
                                 input_json,created_at,updated_at,parent_id,resume_of)
               VALUES(?,?,?,?,?,'pending',0,'',?,?,?,?,?)""",
            (tid, kind, book, chapter, title,
             json.dumps(input_data or {}, ensure_ascii=False),
             ts, ts, parent_id, resume_of),
        )
        c.execute(
            "INSERT INTO task_events(task_id,ts,event,message) VALUES(?,?,?,?)",
            (tid, ts, "created", f"任务已创建：{kind}"),
        )
    return tid


def start_task(tid: str) -> None:
    ts = _now()
    with _conn() as c:
        c.execute("UPDATE tasks SET state='running',started_at=?,updated_at=? WHERE id=?",
                  (ts, ts, tid))
        c.execute("INSERT INTO task_events(task_id,ts,event,message) VALUES(?,?,'started','开始执行')",
                  (tid, ts))


def update_progress(tid: str, progress: float, step: str = "") -> None:
    p = max(0.0, min(1.0, float(progress)))
    ts = _now()
    with _conn() as c:
        if step:
            c.execute("UPDATE tasks SET progress=?,step=?,updated_at=? WHERE id=?", (p, step, ts, tid))
        else:
            c.execute("UPDATE tasks SET progress=?,updated_at=? WHERE id=?", (p, ts, tid))
        c.execute("INSERT INTO task_events(task_id,ts,event,message) VALUES(?,?,'progress',?)",
                  (tid, ts, f"{p:.0%} {step}".strip()))


def log_event(tid: str, event: str, message: str = "",
              level: str = "info", data: dict | None = None) -> None:
    ts = _now()
    with _conn() as c:
        c.execute(
            """INSERT INTO task_events(task_id,ts,level,event,message,data_json)
               VALUES(?,?,?,?,?,?)""",
            (tid, ts, level, event, message, json.dumps(data or {}, ensure_ascii=False)),
        )


def finish_task(tid: str, state: str = "succeeded",
                result: dict | None = None, error: str = "") -> None:
    assert state in TERMINAL, f"非法终态：{state}"
    ts = _now()
    with _conn() as c:
        c.execute(
            """UPDATE tasks SET state=?,progress=1.0,finished_at=?,updated_at=?,
                                result_json=?,error=? WHERE id=?""",
            (state, ts, ts, json.dumps(result or {}, ensure_ascii=False), error[:2000], tid),
        )
        c.execute(
            "INSERT INTO task_events(task_id,ts,level,event,message) VALUES(?,?,?,?,?)",
            (tid, ts, "error" if state == "failed" else "info", "finished",
             f"结束：{state}" + (f"｜{error[:200]}" if error else "")),
        )


def pause_task(tid: str, reason: str = "") -> None:
    ts = _now()
    with _conn() as c:
        c.execute("UPDATE tasks SET state='paused',updated_at=? WHERE id=?", (ts, tid))
        c.execute("INSERT INTO task_events(task_id,ts,event,message) VALUES(?,?,'paused',?)",
                  (tid, ts, reason or "已暂停"))


# --------------------------------------------------------------------------- 断点续跑
RESUMABLE = ("paused", "failed", "cancelled")


def can_resume(tid):
    """判断任务能否续跑，返回 (能否, 原因)。"""
    t = get_task(tid)
    if not t:
        return False, "任务不存在"
    if t["state"] not in RESUMABLE:
        return False, f"当前状态 {t['state']} 不可续跑（只支持 paused/failed/cancelled）"
    with _conn() as c:
        n = c.execute("SELECT COUNT(*) n FROM tasks WHERE resume_of=?", (tid,)).fetchone()["n"]
    if n:
        return False, f"该任务已有 {n} 个续跑分支，请从最新的那个继续"
    return True, ""


def resume_task(tid):
    """从暂停/失败的任务续跑：创建新任务，继承输入与断点，链回原任务。"""
    ok, why = can_resume(tid)
    if not ok:
        raise ValueError(why)
    old = get_task(tid)
    inp = dict(old.get("input") or {})
    inp["_resumed_from"] = tid
    inp["_resume_at_progress"] = old.get("progress", 0)
    inp["_resume_at_step"] = old.get("step", "")
    new_id = create_task(
        old["kind"], book=old.get("book") or "",
        chapter=old.get("chapter"), title=(old.get("title") or "") + "（续跑）",
        input_data=inp, resume_of=tid,
    )
    log_event(tid, "resumed", f"已续跑 → 新任务 {new_id}", data={"new_task": new_id})
    log_event(new_id, "resume_start",
              f"从 {tid} 续跑（原进度 {old.get('progress', 0):.0%} {old.get('step', '')}）",
              data={"from_task": tid})
    return new_id


def retry_task(tid):
    """重跑失败任务：进度归零重新开始。"""
    ok, why = can_resume(tid)
    if not ok:
        raise ValueError(why)
    old = get_task(tid)
    inp = dict(old.get("input") or {})
    inp["_retry_of"] = tid
    new_id = create_task(
        old["kind"], book=old.get("book") or "",
        chapter=old.get("chapter"), title=(old.get("title") or "") + "（重跑）",
        input_data=inp, resume_of=tid,
    )
    log_event(tid, "retried", f"已重跑 → 新任务 {new_id}", data={"new_task": new_id})
    log_event(new_id, "retry_start", f"从 {tid} 重新开始（进度归零）",
              data={"from_task": tid})
    return new_id


def resume_chain(tid):
    """追溯一个任务的续跑链（从最初到最新）。"""
    chain = []
    cur = tid
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        t = get_task(cur)
        if not t:
            break
        chain.append({"id": t["id"], "state": t["state"], "progress": t["progress"],
                      "title": t["title"], "created_at": t["created_at"]})
        cur = t.get("resume_of")
    return list(reversed(chain))


# --------------------------------------------------------------------------- 查询
def get_task(tid: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["input"] = json.loads(d.pop("input_json") or "{}")
        d["result"] = json.loads(d.pop("result_json") or "{}")
        return d


def list_tasks(*, state: str | None = None, book: str | None = None,
               kind: str | None = None, limit: int = 50) -> list[dict]:
    q = "SELECT * FROM tasks WHERE 1=1"
    args: list[Any] = []
    if state:
        q += " AND state=?"; args.append(state)
    if book:
        q += " AND book=?"; args.append(book)
    if kind:
        q += " AND kind=?"; args.append(kind)
    q += " ORDER BY created_at DESC LIMIT ?"; args.append(limit)
    with _conn() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


def get_events(tid: str, limit: int = 500) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM task_events WHERE task_id=? ORDER BY id LIMIT ?", (tid, limit)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["data"] = json.loads(d.pop("data_json") or "{}")
            out.append(d)
        return out


def stats() -> dict:
    """给 UI / 状态栏用的汇总。"""
    with _conn() as c:
        rows = c.execute("SELECT state, COUNT(*) n FROM tasks GROUP BY state").fetchall()
        by_state = {r["state"]: r["n"] for r in rows}
        total = sum(by_state.values())
        recent = c.execute(
            "SELECT id,kind,book,chapter,title,state,progress,step,updated_at "
            "FROM tasks ORDER BY updated_at DESC LIMIT 10"
        ).fetchall()
    return {"total": total, "by_state": by_state,
            "running": by_state.get("running", 0),
            "failed": by_state.get("failed", 0),
            "recent": [dict(r) for r in recent]}


# --------------------------------------------------------------------------- 便捷上下文
class TaskContext:
    """with 语句用：自动 start → 结束 finish。"""

    def __init__(self, kind: str, **kw):
        self.tid = create_task(kind, **kw)
        self.result: dict = {}

    def __enter__(self):
        start_task(self.tid)
        return self

    def progress(self, p: float, step: str = ""):
        update_progress(self.tid, p, step)

    def log(self, event: str, message: str = "", level: str = "info", data: dict | None = None):
        log_event(self.tid, event, message, level, data)

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            finish_task(self.tid, "succeeded", self.result)
        else:
            finish_task(self.tid, "failed", error=f"{exc_type.__name__}: {exc}")
        return False   # 不吞异常


if __name__ == "__main__":
    import io, sys
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    init_db()
    print(f"DB 已初始化：{DB_PATH}")
    # 自测
    with TaskContext("selftest", book="测试", title="自测任务") as t:
        t.progress(0.5, "走到一半")
        t.log("output", "产出了一些东西")
        t.result = {"ok": True}
    print("自测任务:", t.tid)
    print("状态:", get_task(t.tid)["state"])
    print("事件数:", len(get_events(t.tid)))
    print("统计:", json.dumps(stats(), ensure_ascii=False)[:200])
