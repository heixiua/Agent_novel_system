"""基础设施 · 读写与审计

统一的 JSON 读写、HTTP 收发、备份、审计日志。
"""
from __future__ import annotations
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from infra.paths import ARCHIVE, AUDIT

# --------------------------------------------------------------------------- 幂等键（O16）
# 设计：写操作带 idempotency_key，重复提交直接回放首次结果，不重复落盘。
# 落盘到 AUDIT 同目录，重启不丢；内存镜像加速命中。仅对显式带 key 的调用生效。
_IDEM_PATH = AUDIT.parent / "idempotency.json"
_IDEM: dict = None


def _idem_load() -> dict:
    global _IDEM
    if _IDEM is None:
        _IDEM = jload(_IDEM_PATH, {}) if _IDEM_PATH.is_file() else {}
    return _IDEM


def check_idempotent(key: str):
    """命中返回首次结果（回放），未命中返回 None。"""
    if not key:
        return None
    rec = _idem_load().get(key)
    return rec.get("result") if isinstance(rec, dict) else None


def remember_idempotent(key: str, result) -> None:
    """记录写操作结果，供重复提交回放。bounded: 最多保留 2000 条，超出丢最旧。"""
    if not key:
        return
    store = _idem_load()
    store[key] = {"result": result, "ts": datetime.now().isoformat(timespec="seconds")}
    if len(store) > 2000:
        for old in sorted(store, key=lambda k: store[k].get("ts", ""))[:len(store) - 2000]:
            store.pop(old, None)
    _IDEM_PATH.parent.mkdir(parents=True, exist_ok=True)
    jdump(_IDEM_PATH, store)


# --------------------------------------------------------------------------- JSON
def jload(p: Path | str, default=None):
    """读 JSON，容忍 UTF-8 BOM（PowerShell 写的文件常带 BOM）。"""
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except Exception:
        return default if default is not None else {}


def jdump(p: Path | str, obj) -> None:
    """写 JSON，统一无 BOM + 缩进 1。"""
    Path(p).write_text(
        json.dumps(obj, ensure_ascii=False, indent=1),
        encoding="utf-8", newline="\n",
    )


# --------------------------------------------------------------------------- HTTP
def send_json(h, code: int, obj) -> None:
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    h.wfile.write(body)


def read_body(h) -> dict:
    """读请求体 JSON，容忍 BOM。"""
    try:
        n = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8-sig"))
    except Exception:
        return {}


# --------------------------------------------------------------------------- 文件
def md5_of(p: Path) -> str:
    try:
        return hashlib.md5(Path(p).read_bytes()).hexdigest()
    except Exception:
        return ""


def backup_current(book: str, n: int, f: Path) -> Path | None:
    """保存前备份现有文件到 98_归档/工作稿备份/<book>/。"""
    if not f.is_file():
        return None
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = ARCHIVE / book / f"{f.stem}.{ts}.bak{f.suffix}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(f, dst)
    return dst


def audit_save(book: str, n: int, target: str, new_md5: str, note: str = "") -> None:
    """写审计日志（JSONL，一行一条）。"""
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "book": book, "chapter": n, "target": target,
        "md5": new_md5, "note": note,
    }
    with AUDIT.open("a", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
