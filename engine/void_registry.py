#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""void_registry.py —— 作废登记（机器可读的「这东西已经废了」唯一口径）。

为什么需要：
    旧稿污染靠人记，人记不住。style_samples 抽自已删稿、chapter_continuity 留着
    已作废 1-6 章的事实账、items.json 是旧稿道具——这些都被检查器当真源读。
    把「作废」变成文件里的一个状态：注入前查、闸门里查，谁都不用「自觉」。

契约（三条，不可松）：
    1. 任何「把文件／一段内容／一章旧稿判死」的动作，必须同时写本表；写动作由
       代码完成，不由人脑记。
    2. 注入／检查读到命中项，直接拒用并报错，不许「先用了再说」。
    3. 作废章可以重写复活；复活前该章号必须留在本表，用来挡住旧账被拿回来。

用法：
    python 01_引擎\\void_registry.py --book 我在南梁写死法 --list
    python 01_引擎\\void_registry.py --book 我在南梁写死法 --chapter 3 --reason "旧稿重写"
    python 01_引擎\\void_registry.py --book 我在南梁写死法 --file bible/style_samples.md \
        --mode paused --reason "样本抽自已作废稿" --restore "新第1章定稿后重抽"
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None

ENGINE = Path(__file__).resolve().parents[1]
BOOKS = ENGINE / "02_书库"
NAME = "_void_registry.json"

MODES = ("paused", "cleared", "retired")   # 停用 / 部分清空 / 整体退役


def reg_path(book: str) -> Path:
    return BOOKS / book / "canon" / NAME


def load(book: str) -> dict:
    p = reg_path(book)
    if not p.is_file():
        return {"book": book, "created": datetime.now().strftime("%Y-%m-%d"),
                "_说明": "作废登记：chapters=已判死的章号；files=已停用/清空/退役的文件。",
                "chapters": {}, "files": {}}
    d = json.loads(p.read_text(encoding="utf-8"))
    d.setdefault("chapters", {})
    d.setdefault("files", {})
    return d


def save(book: str, d: dict) -> Path:
    p = reg_path(book)
    p.parent.mkdir(parents=True, exist_ok=True)
    d["book"] = book
    d["updated_at"] = datetime.now(tz=None).strftime("%Y-%m-%d %H:%M:%S")
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    # 每次写都留审计，证明「谁在什么时候把什么判死」
    ev = BOOKS / book / "evidence"
    if ev.is_dir():
        (ev / f"void_{datetime.now():%Y%m%d_%H%M%S}.json").write_text(
            json.dumps({"action": "save", "snapshot_keys": {
                "chapters": sorted(d["chapters"]), "files": sorted(d["files"])}},
                ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def is_void_chapter(book: str, ch: int) -> bool:
    return str(int(ch)) in load(book)["chapters"]


def file_mode(book: str, rel: str) -> str | None:
    """返回 paused/cleared/retired 或 None。rel 用书内相对路径（正斜杠）。"""
    d = load(book)["files"]
    for k, v in d.items():
        if k.replace("\\", "/").strip("./") == rel.replace("\\", "/").strip("./"):
            return v.get("mode")
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="作废登记（机器可读）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--file")
    ap.add_argument("--mode", choices=MODES)
    ap.add_argument("--reason", default="")
    ap.add_argument("--restore", default="")
    a = ap.parse_args()

    d = load(a.book)
    if a.list or not (a.chapter or a.file):
        print(f"=== {a.book} 作废登记（{d.get('updated_at', '未写')}）===")
        print("已判死章号：", ", ".join(sorted(d["chapters"], key=int)) or "无")
        for k, v in sorted(d["files"].items()):
            print(f"  [{v.get('mode')}] {k}  ← {v.get('reason', '')}"
                  f"{'（恢复条件：' + v['restore'] + '）' if v.get('restore') else ''}")
        return 0

    if a.chapter:
        d["chapters"][str(a.chapter)] = {
            "reason": a.reason or "未写原因",
            "voided_at": datetime.now().strftime("%Y-%m-%d"),
        }
        print(f"已登记：第{a.chapter}章作废（{d['chapters'][str(a.chapter)]['reason']}）")
    if a.file:
        if not a.mode:
            sys.exit("登记文件必须给 --mode（paused/cleared/retired）")
        d["files"][a.file.replace("\\", "/")] = {
            "mode": a.mode,
            "reason": a.reason or "未写原因",
            "restore": a.restore,
            "voided_at": datetime.now().strftime("%Y-%m-%d"),
        }
        print(f"已登记：{a.file} = {a.mode}")
    p = save(a.book, d)
    print(f"写入 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
