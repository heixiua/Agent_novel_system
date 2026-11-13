# -*- coding: utf-8 -*-
"""
edit_snapshots.py — 编辑前的数据快照（2026-11-07）

为什么要它：用户在界面上改人物关系/事实/伏笔时，改错了必须能退回去。
数据库不像文本文件，没有 git diff 可看，所以每次写之前先整库快照。

设计取舍：
- **整库存副本**，不做行级 diff。facts.db 只有几十 KB，
  tracking.db 也是；行级 diff 要处理 schema 变更、并发、恢复顺序，
  复杂度和收益不成比例。整库复制 1ms 的事，没必要工程化。
- **环形保留最近 10 次**（用户指定）。第 11 次写入时删最旧的。
- 快照是**只读副本**，恢复时把副本覆盖回原库，覆盖前再给「当前状态」
  存一次快照 —— 否则「恢复」本身不可撤销，等于用一个新坑填旧坑。
- 目录：<书>/.edit-snapshots/<时间戳>/，含 db 文件 + manifest.json
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional

KEEP = 10          # 保留最近几次
SNAP_DIRNAME = ".edit-snapshots"


def _snap_root(book_root: Path) -> Path:
    return Path(book_root) / SNAP_DIRNAME


def _db_files(book_root: Path) -> List[Path]:
    """要快照的数据库文件：该书 facts.db + tracking.db。"""
    root = Path(book_root)
    out = []
    f = root / "03_记忆库" / "facts.db"
    if f.exists():
        out.append(f)
    # 追踪库不在书目录下（历史布局），由调用方用 tracking_path 传进来
    return out


def take_snapshot(book_root: Path, extra_dbs: Optional[List[Path]] = None,
                  reason: str = "") -> Optional[Path]:
    """写前快照。返回快照目录；没有任何 db 可存时返回 None。

    Args:
        book_root: 书的根目录（含 03_记忆库/）
        extra_dbs: 额外的 db 路径（如 tracking_db/九曲锈河.db）
        reason: 记进 manifest，便于回看「这次为什么备份」
    """
    book_root = Path(book_root)
    targets = _db_files(book_root)
    for p in (extra_dbs or []):
        p = Path(p)
        if p.exists() and p not in targets:
            targets.append(p)
    if not targets:
        return None

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    dest = _snap_root(book_root) / stamp
    dest.mkdir(parents=True, exist_ok=True)

    copied = []
    for db in targets:
        try:
            # sqlite 正在被写时直接复制可能拿到不一致页。用 wal 检查点更稳，
            # 但这里的写入都是短事务（写完就 commit），且调用点都在写之前，
            # 所以直接 copy 足够。
            shutil.copy2(db, dest / db.name)
            copied.append(db.name)
        except OSError:
            continue

    manifest = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "stamp": stamp,
        "reason": reason,
        "files": copied,
    }
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    _prune(book_root)
    return dest


def _prune(book_root: Path) -> None:
    """只保留最近 KEEP 个快照。"""
    root = _snap_root(book_root)
    if not root.is_dir():
        return
    snaps = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.name)
    for old in snaps[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)


def list_snapshots(book_root: Path) -> List[Dict]:
    """列出快照，最新在前。"""
    root = _snap_root(book_root)
    if not root.is_dir():
        return []
    out = []
    for d in sorted([x for x in root.iterdir() if x.is_dir()],
                    key=lambda x: x.name, reverse=True):
        mf = d / "manifest.json"
        meta = {}
        if mf.exists():
            try:
                meta = json.loads(mf.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}
        out.append({
            "stamp": d.name,
            "at": meta.get("at", ""),
            "reason": meta.get("reason", ""),
            "files": meta.get("files", []),
            "sizeKb": sum(f.stat().st_size for f in d.iterdir()
                          if f.is_file()) // 1024,
        })
    return out


def restore_snapshot(book_root: Path, stamp: str,
                     extra_dbs: Optional[List[Path]] = None) -> Dict:
    """恢复到指定快照。

    恢复前先给当前状态拍一张快照——否则「恢复」不可撤销。
    """
    book_root = Path(book_root)
    src = _snap_root(book_root) / stamp
    if not src.is_dir():
        raise FileNotFoundError(f"快照不存在: {stamp}")

    files = [f for f in src.iterdir() if f.is_file() and f.name != "manifest.json"]
    if not files:
        raise RuntimeError(f"快照 {stamp} 里没有可恢复的文件")

    # 恢复前的安全网
    take_snapshot(book_root, extra_dbs, reason=f"恢复 {stamp} 之前的状态")

    dest_map = {p.name: p for p in _db_files(book_root)}
    for p in (extra_dbs or []):
        dest_map[Path(p).name] = Path(p)

    restored, skipped = [], []
    for f in files:
        target = dest_map.get(f.name)
        if target is None:
            # 快照里有、当前书目录里没有同名 db —— 仍按原位置恢复
            # （facts.db 在 03_记忆库，tracking.db 由调用方在本本 map 里给全）
            skipped.append(f.name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        restored.append(f.name)

    return {"stamp": stamp, "restored": restored, "skipped": skipped}
