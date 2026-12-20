"""生成请求幂等缓存（借鉴 Nove TaskCache + text_hash、我方 workbench-legacy O16）。

设计（T1：代码级闭环，不靠 AI/前端自觉）：
- key = sha256(书 + 章 + 指令 + 模型 + 装配上下文全文)。同样请求重复提交→同一 key。
- 命中 succeeded → 回放首次结果（带 idempotent_replay:true），**不重复调 LLM 烧钱**。
- 命中 pending/running → 返回 already_running + task_id，不重复建任务。
- 命中 failed → 回放失败结果（重试要显式换 key 或走任务重试）。
- 落 storage/idempotency.json，重启不丢；bounded 2000 条，超出丢最旧。
- per-key 线程锁：同一 key 串行（单进程 uvicorn 下防并发双提交）；不同 key 互不影响。

只缓存"生成类"结果，不缓存会话聊天（聊天非确定性、且已有会话历史）。
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from lib.config import settings

_IDEM_PATH = settings.data_path / "idempotency.json"
_LOCK = threading.RLock()
_KEY_LOCKS: dict[str, threading.Lock] = {}
_CACHE: dict[str, dict] | None = None


def _load() -> dict[str, dict]:
    global _CACHE
    with _LOCK:
        if _CACHE is None:
            if _IDEM_PATH.is_file():
                try:
                    _CACHE = json.loads(_IDEM_PATH.read_text(encoding="utf-8-sig"))
                except (json.JSONDecodeError, OSError):
                    _CACHE = {}
            else:
                _CACHE = {}
        return _CACHE


def _flush(store: dict[str, dict]) -> None:
    """原子写：临时文件 + replace，防半截 JSON。"""
    _IDEM_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _IDEM_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    tmp.replace(_IDEM_PATH)


def compute_key(book_id: str, number: int, instruction: str, model: str, context: dict) -> str:
    """确定性 key = 内容 hash（Nove text_hash 思路）。"""
    parts = context.get("parts") or []
    ctx_text = "\n".join(f"{p.get('label', '')}={p.get('text', '')}" for p in parts)
    raw = json.dumps(
        {
            "book": book_id,
            "ch": number,
            "instr": instruction or "",
            "model": model or "",
            "ctx": ctx_text,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def key_lock(key: str) -> threading.Lock:
    """按幂等键返回进程内互斥锁（懒创建）。"""
    with _LOCK:
        if key not in _KEY_LOCKS:
            _KEY_LOCKS[key] = threading.Lock()
        return _KEY_LOCKS[key]


# running 超过这个时长视为 stale（请求被切断/进程崩溃遗留），允许重试
STALE_MINUTES = 12


def _is_stale(rec: dict) -> bool:
    ts = rec.get("ts", "")
    if not ts:
        return True
    try:
        t = datetime.fromisoformat(ts)
        return datetime.now() - t > timedelta(minutes=STALE_MINUTES)
    except Exception:
        return True


def sweep_stale() -> int:
    """把超时的 running/pending 标为 failed 释放幂等键。返回清理条数。

    调用时机：服务启动 + 每次 check 时顺带扫（惰性）。
    """
    with _LOCK:
        store = _load()
        changed = False
        n = 0
        for key, rec in list(store.items()):
            if rec.get("status") in ("running", "pending") and _is_stale(rec):
                store[key] = {
                    **rec,
                    "status": "failed",
                    "error": "任务超时（请求中断或进程重启），已释放，可重试",
                    "ts": datetime.now().isoformat(timespec="seconds"),
                }
                changed = True
                n += 1
        if changed:
            _flush(store)
        return n


def check(key: str) -> dict | None:
    """命中返回记录（含 status/result/error/task_id），未命中 None。"""
    if not key:
        return None
    with _LOCK:
        rec = _load().get(key)
        return dict(rec) if isinstance(rec, dict) else None


def replay(key: str) -> dict | None:
    """把命中记录转成接口返回；未命中 None。

    返回 {replay: bool, status, task_id, result|error}。调用方据此决定是否短路。
    """
    # 惰性清理：每次回放时扫一次 stale running（请求中断后不再永久卡死）
    sweep_stale()
    rec = check(key)
    if not rec:
        return None
    status = rec.get("status", "")
    if status == "succeeded":
        return {
            "idempotent_replay": True,
            "status": "succeeded",
            "task_id": rec.get("task_id", ""),
            "result": rec.get("result") or {},
        }
    if status in ("pending", "running"):
        return {
            "idempotent_replay": True,
            "status": "already_running",
            "task_id": rec.get("task_id", ""),
            "note": "同样请求正在执行中，未重复提交",
        }
    # failed 不短路：让调用方重新生成（失败/超时本来就该允许重试）
    # 只有 succeeded 回放结果、running 防重复提交；failed 一律放行
    return None


def remember(key: str, status: str, task_id: str, result: dict | None = None, error: str = "") -> None:
    """记录结果（bounded 2000，超出丢最旧）。"""
    if not key:
        return
    with _LOCK:
        store = _load()
        store[key] = {
            "status": status,
            "task_id": task_id,
            "result": result or {},
            "error": error[:800],
            "ts": datetime.now().isoformat(timespec="seconds"),
        }
        if len(store) > 2000:
            oldest = sorted(store, key=lambda k: store[k].get("ts", ""))[: len(store) - 2000]
            for k in oldest:
                store.pop(k, None)
        _flush(store)


def reset_for_test() -> None:
    """仅测试用：清空内存缓存并删除文件。"""
    global _CACHE
    with _LOCK:
        _CACHE = {}
        if _IDEM_PATH.is_file():
            _IDEM_PATH.unlink()
