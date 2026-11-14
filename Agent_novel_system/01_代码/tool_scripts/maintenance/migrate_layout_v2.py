# -*- coding: utf-8 -*-
"""
migrate_layout_v2.py — 目录重构（2026-11，用户提出「书库不该和旧文件混一起」）

目标结构（每本书完全自包含，删书=删一个目录）：
    repo/
    ├── 书库/九曲锈河/
    │   ├── 00_元数据/  01_大纲与规划/  02_正文/  03_记忆库/
    │   ├── 04_规则/   05_追踪库/（← 新，从 tracking_db 搬进来）
    │   └── .agent/  .logs/  .edit-snapshots/
    ├── 01_代码/tool_scripts/
    └── _legacy/          ← 旧文件全部归档（task_queue/01_代码/codex_config/…）

安全措施：
    1. 全量备份到 _legacy/_pre-migrate-backup-<时间戳>/
    2. 只搬不动内容；tracking_db 里的 db 按书名认领
    3. 可重复执行（已搬过的跳过）
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import book_context as bc

HERMES = bc.HERMES_ROOT
BOOKS = bc.LIBRARY_DIR
LEGACY = HERMES / "_legacy"
BACKUP = LEGACY / f"_pre-migrate-backup-{datetime.now():%Y%m%d-%H%M%S}"

# 要归档的旧目录（不再使用或已被替代）
LEGACY_DIRS = [
    "03_报告与日志",      # 旧报告，新流程写进书目录
    "01_代码/codex_config",       # 旧 agent prompt 配置
    "task_queue",         # 旧任务队列（插件已用 JobRunner 替代）
    "worldbuilding_output",  # 旧世界观工坊输出
    "runtime_stats",      # 旧 API 调用统计
    "memory_db",          # 已迁到 书库/<书>/03_记忆库
]


def backup(path: Path) -> None:
    """搬之前先备份（整个目录复制，不删原件）。"""
    if not path.exists():
        return
    dest = BACKUP / path.name
    if dest.exists():
        return
    BACKUP.mkdir(parents=True, exist_ok=True)
    if path.is_dir():
        shutil.copytree(path, dest, dirs_exist_ok=True)
    else:
        shutil.copy2(path, dest)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 60)
    print("目录重构 v2：书库自包含 + 旧文件归档")
    print("=" * 60)

    # ── 第 0 步：全量备份 ──────────────────────────────
    print("\n[0] 备份到:", BACKUP.name)
    for d in LEGACY_DIRS:
        backup(HERMES / d)
    if (HERMES / "tracking_db").exists():
        backup(HERMES / "tracking_db")
    print("    完成")

    # ── 第 1 步：tracking_db 收进各书目录 ──────────────
    print("\n[1] 把 tracking_db/*.db 收进 书库/<书>/05_追踪库/")
    old_tracking = HERMES / "tracking_db"
    moved_db = []
    if old_tracking.is_dir():
        for db in sorted(old_tracking.glob("*.db")):
            book_name = db.stem
            if not (BOOKS / book_name).is_dir():
                print(f"    跳过 {db.name}（书库/{book_name} 不存在）")
                continue
            dest_dir = BOOKS / book_name / "05_追踪库"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / db.name
            if dest.exists():
                print(f"    跳过 {db.name}（目标已存在）")
                continue
            shutil.move(str(db), str(dest))
            moved_db.append(f"{book_name}/{db.name}")
            print(f"    {db.name} → 书库/{book_name}/05_追踪库/")

        # 剩下的（sqlite 附属文件 / 空目录）一并归档
        leftover = list(old_tracking.glob("*")) if old_tracking.is_dir() else []
        if leftover:
            arch = LEGACY / "tracking_db-remainder"
            arch.mkdir(parents=True, exist_ok=True)
            for f in leftover:
                shutil.move(str(f), str(arch / f.name))
                print(f"    残留 {f.name} → _legacy/tracking_db-remainder/")
        if old_tracking.is_dir() and not any(old_tracking.iterdir()):
            old_tracking.rmdir()
            print("    删除空目录 tracking_db/")

    # ── 第 2 步：旧目录归档 ────────────────────────────
    print("\n[2] 旧目录归档到 _legacy/")
    LEGACY.mkdir(parents=True, exist_ok=True)
    for d in LEGACY_DIRS:
        src = HERMES / d
        if not src.exists():
            continue
        dest = LEGACY / d
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        shutil.move(str(src), str(dest))
        print(f"    {d} → _legacy/{d}")

    # ── 第 3 步：检查结果 ──────────────────────────────
    print("\n[3] 重构后结构:")
    for item in sorted(HERMES.iterdir()):
        if item.name.startswith("__"):
            continue
        mark = "目录" if item.is_dir() else "文件"
        print(f"    [{mark}] {item.name}")

    print("\n[4] 每本书内部:")
    for b in bc.list_books():
        print(f"    书库/{b}/")
        for sub in sorted((BOOKS / b).iterdir()):
            if sub.is_dir():
                n = len(list(sub.rglob("*")))
                print(f"      {sub.name}/  ({n} 项)")

    print("\n✅ 目录重构完成")
    print(f"   备份在: {BACKUP}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
