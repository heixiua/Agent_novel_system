"""用量计量（usage metering）。

为什么要有这个：商业化的第一步不是支付，是**先知道谁用了多少**。
没有计量，订阅、按量、免费额度、成本核算全都无从谈起。

设计取舍（2026-12-03）：
- 落 JSONL 而不是先建表：单机/小规模写文件足够快，且便于人工核对；
  真正接支付前再迁 Postgres，不提前设计。
- 只记录、不拦截：`quota_enabled` 默认关。现在开了会挡住用户自己测试。
- 记录点在服务端 `_chat`，不在客户端：客户端可以被破解，服务端账本不会。
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from lib.config import settings

_LOCK = threading.Lock()


def _path() -> Path:
    p = settings.data_path / "usage"
    p.mkdir(parents=True, exist_ok=True)
    return p / "usage.jsonl"


def record(
    user_id: str,
    role: str,
    result: dict[str, Any],
    book_id: str = "",
    kind: str = "chat",
) -> None:
    """把一次模型调用的结果记一行。失败也要记（失败也消耗了时间/额度）。"""
    row = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "user_id": user_id or "",
        "book_id": book_id or "",
        "kind": kind,
        "role": role or "",
        "ok": bool(result.get("ok")),
        "model": result.get("model") or "",
        "tier": result.get("tier_used") or "",
        "prompt_tokens": int(result.get("prompt_tokens") or 0),
        "completion_tokens": int(result.get("completion_tokens") or 0),
        "estimated": bool(result.get("estimated")),
        "degraded": bool(result.get("degraded")),
        "error": (result.get("error") or "")[:200],
        "error_code": (result.get("error_code") or "")[:80],
        "auth_error": bool(result.get("auth_error")),
    }
    line = json.dumps(row, ensure_ascii=False)
    try:
        with _LOCK:
            with _path().open("a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
    except Exception:
        # 计量失败不能影响主流程
        pass


def _iter_rows(days: int):
    p = _path()
    if not p.is_file():
        return
    cutoff = (datetime.now() - timedelta(days=max(1, days))).isoformat(timespec="seconds")
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (row.get("at") or "") >= cutoff:
                yield row


def summary(user_id: str, days: int = 30) -> dict:
    """按模型 / 按天 / 按角色聚合。user_id 为空表示全部（管理员视角）。"""
    total = {"calls": 0, "ok": 0, "prompt_tokens": 0, "completion_tokens": 0, "degraded": 0}
    by_model: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    by_role: dict[str, dict] = {}

    for row in _iter_rows(days):
        if user_id and row.get("user_id") != user_id:
            continue
        pt = int(row.get("prompt_tokens") or 0)
        ct = int(row.get("completion_tokens") or 0)
        total["calls"] += 1
        total["ok"] += 1 if row.get("ok") else 0
        total["prompt_tokens"] += pt
        total["completion_tokens"] += ct
        total["degraded"] += 1 if row.get("degraded") else 0

        for bucket, key in (
            (by_model, row.get("model") or "unknown"),
            (by_day, (row.get("at") or "")[:10]),
            (by_role, row.get("role") or "unknown"),
        ):
            cur = bucket.setdefault(key, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0})
            cur["calls"] += 1
            cur["prompt_tokens"] += pt
            cur["completion_tokens"] += ct

    total["total_tokens"] = total["prompt_tokens"] + total["completion_tokens"]
    return {
        "ok": True,
        "days": days,
        "scope": user_id or "all",
        "total": total,
        "by_model": by_model,
        "by_day": dict(sorted(by_day.items())),
        "by_role": by_role,
    }


def month_tokens(user_id: str) -> int:
    """本自然月已用 token（配额判断用）。"""
    start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    n = 0
    for row in _iter_rows(31):
        if (row.get("at") or "") < start.isoformat(timespec="seconds"):
            continue
        if row.get("user_id") != user_id:
            continue
        n += int(row.get("prompt_tokens") or 0) + int(row.get("completion_tokens") or 0)
    return n


def month_tokens_by_user() -> dict[str, int]:
    """一次扫盘算出所有账号本月用量（管理员看板用，别按人去读文件）。"""
    start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cutoff = start.isoformat(timespec="seconds")
    out: dict[str, int] = {}
    for row in _iter_rows(31):
        if (row.get("at") or "") < cutoff:
            continue
        uid = row.get("user_id") or ""
        out[uid] = out.get(uid, 0) + int(row.get("prompt_tokens") or 0) + int(row.get("completion_tokens") or 0)
    return out


def quota_state(user_id: str, limit: int | None = None) -> dict:
    """当前额度状态。limit=None 时退回全局配置；limit=0 表示不限。"""
    used = month_tokens(user_id)
    if limit is None:
        limit = int(settings.free_monthly_tokens or 0) if settings.quota_enabled else 0
    return {
        "ok": True,
        "enabled": bool(limit),
        "used_tokens": used,
        "limit_tokens": limit,
        "remaining": max(0, limit - used) if limit else 0,
        "exceeded": bool(limit and used >= limit),
    }
