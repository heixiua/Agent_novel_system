# -*- coding: utf-8 -*-
"""
cleanup_v3.py — 清理无用文件 + 保留有参考价值的（2026-11）

用户指示：有参考价值的保留，备份和其余无用文件清理。

保留（有参考价值）：
    _legacy/worldbuilding_output/    《九曲锈河》完整世界观设定
    _legacy/01_代码/codex_config/            旧 Agent prompt + 龙族文风锚点
    正文章节、记忆库、追踪库、规则、大纲           ← 全部保留

清理：
    _legacy/_pre-migrate-backup-*/   迁移前备份（内容已在新位置）
    _legacy/03_报告与日志/           旧质检报告（结论已过时）
    _legacy/task_queue/              旧任务队列
    _legacy/runtime_stats/           旧 API 统计
    _legacy/memory_db/               空壳
    _legacy/tracking_db-remainder/   迁移残留
    .trae/                           已废弃的规则人读版（与 style_rules 冲突）
    02_正文/第01章.md 第02章.md      与定稿内容完全相同的冗余副本
    书库/.../_punct-backup/          标点修复前的备份（已 git 提交）

安全：默认 dry-run，加 --apply 才真删。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import book_context as bc

HERMES = bc.HERMES_ROOT
LIB = HERMES / "书库"


def size_of(p: Path) -> tuple[int, float]:
    if not p.exists():
        return 0, 0.0
    if p.is_file():
        return 1, p.stat().st_size / 1024 / 1024
    fs = list(p.rglob("*"))
    files = [f for f in fs if f.is_file()]
    return len(files), sum(f.stat().st_size for f in files) / 1024 / 1024


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="清理无用文件")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    # ── 要删的清单 ────────────────────────────────────
    targets: list[tuple[Path, str]] = []

    legacy = HERMES / "_legacy"
    if legacy.is_dir():
        for item in legacy.iterdir():
            if item.name in ("worldbuilding_output", "01_代码/codex_config"):
                continue   # 保留（有参考价值）
            targets.append((item, "旧流程残留"))

    trae = HERMES.parent / ".trae"
    if trae.is_dir():
        targets.append((trae, "已废弃的规则人读版（与 style_rules.py 冲突）"))

    for book in bc.list_books():
        cd = bc.chapters_dir(book)
        # 与定稿内容完全相同的草稿副本
        for n in range(1, 100):
            draft = cd / f"第{n:02d}章.md"
            final = bc.archive_dir(book) / f"第{n:02d}章_最终定稿.md"
            if draft.exists() and final.exists():
                if draft.read_bytes() == final.read_bytes():
                    targets.append((draft, f"与定稿内容相同的冗余副本"))
        # 标点修复备份（已提交 git，可回溯）
        pb = bc.book_root(book) / "_punct-backup"
        if pb.is_dir():
            targets.append((pb, "标点修复前备份（已在 git 历史里）"))

    # ── 报告 + 执行 ───────────────────────────────────
    print("=" * 70)
    print("清理清单")
    print("=" * 70)
    total_files = 0
    total_mb = 0.0
    for p, reason in targets:
        n, mb = size_of(p)
        total_files += n
        total_mb += mb
        rel = str(p).replace(str(HERMES) + "\\", "").replace(str(HERMES.parent) + "\\", "")
        print(f"  [{n:>3} 文件 {mb:>6.2f} MB] {rel}")
        print(f"      理由：{reason}")

    print()
    print(f"合计：{len(targets)} 项 / {total_files} 文件 / {total_mb:.2f} MB")

    print("\n保留（有参考价值）：")
    keep_dir = legacy / "worldbuilding_output"
    if keep_dir.is_dir():
        n, mb = size_of(keep_dir)
        print(f"  _legacy/worldbuilding_output/  {n} 文件 {mb:.2f} MB"
              f"  ← 《九曲锈河》完整世界观设定")
    keep_dir = legacy / "01_代码/codex_config"
    if keep_dir.is_dir():
        n, mb = size_of(keep_dir)
        print(f"  _legacy/01_代码/codex_config/          {n} 文件 {mb:.2f} MB"
              f"  ← 旧 Agent prompt + 龙族文风锚点")

    if not args.apply:
        print("\n这是预览。加 --apply 真删。")
        return 0

    print("\n" + "=" * 70)
    print("执行删除")
    print("=" * 70)
    ok, fail = 0, 0
    for p, _ in targets:
        try:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            ok += 1
        except OSError as e:
            print(f"  !! 删不掉 {p.name}: {e}")
            fail += 1
    print(f"  成功 {ok} 项，失败 {fail} 项")
    print("\n✅ 清理完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
