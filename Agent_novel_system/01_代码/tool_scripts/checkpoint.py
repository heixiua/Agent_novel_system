# -*- coding: utf-8 -*-
"""checkpoint.py — Step 级断点恢复（P1 · 2026-11-10）

问题：
  一章要跑 6 步（细纲→正文→质检→润色→归档→追踪），单步可能几分钟到十几分钟。
  跑到第 5 步崩了/超时/断网，现在只能从头再来 —— 前面几步的 API 花费全白烧。

做法（参考 ainovel-cli 的 Step 级 checkpoint）：
  每步成功后立刻落一条 checkpoint（原子写：tmp + replace）。
  重跑同一个 --chapter 时，已完成且产物仍然存在的步骤直接跳过。
  「产物存在」是必要条件：checkpoint 说做完了但文件被删了，那还是要重做。

存储：<书>/.checkpoints/ch{NN}.json
  {"chapter": 3, "steps": {"outline": {"at": "...", "artifact": "..."}, ...}}
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

STEPS = ("outline", "write", "check", "polish", "archive", "track")


class Checkpoint:
    def __init__(self, book: str, chapter: int):
        self.book = book
        self.chapter = chapter
        self.dir = bc.book_root(book) / ".checkpoints"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / f"ch{chapter:02d}.json"
        self.data: Dict[str, Any] = {"chapter": chapter, "steps": {}}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("steps"), dict):
                self.data = d
        except (json.JSONDecodeError, OSError):
            pass

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(self.path)

    # ---------------------------------------------------------- 记录

    def done(self, step: str, artifact: Optional[Path] = None) -> None:
        """标记某步完成。artifact 是它的产物路径（用于判断是否真做完）。"""
        self.data["steps"][step] = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "artifact": str(artifact) if artifact else "",
        }
        self._save()

    def fail(self, step: str, error: str) -> None:
        self.data["steps"].setdefault(step, {})
        self.data["steps"][step].update({
            "failed_at": datetime.now().isoformat(timespec="seconds"),
            "error": error[:300],
        })
        self._save()

    # ---------------------------------------------------------- 查询

    def is_done(self, step: str, require_artifact: bool = True) -> bool:
        """该步是否已完成。require_artifact=True 时还要求产物文件存在。

        为什么必须验产物：checkpoint 只是"当时做完了"的记录。
        用户可能手工删了正文、或换世界观重出了细纲 —— 这时不能盲目跳过。
        """
        rec = self.data["steps"].get(step)
        if not rec or not rec.get("at"):
            return False
        if not require_artifact:
            return True
        art = rec.get("artifact")
        if not art:
            return True          # 没记产物路径，只能信 checkpoint
        try:
            return Path(art).exists()
        except OSError:
            return False

    def next_pending(self) -> Optional[str]:
        for s in STEPS:
            if not self.is_done(s):
                return s
        return None

    def summary(self) -> str:
        marks = []
        for s in STEPS:
            marks.append(("✅" if self.is_done(s) else "⬜") + s)
        return " ".join(marks)

    def reset(self, step: Optional[str] = None) -> None:
        if step:
            self.data["steps"].pop(step, None)
        else:
            self.data["steps"] = {}
        self._save()


def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="断点状态查看/重置")
    ap.add_argument("cmd", choices=["show", "reset"])
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--step", default=None)
    args = ap.parse_args()

    cp = Checkpoint(args.book, args.chapter)
    if args.cmd == "show":
        print(f"第{args.chapter}章: {cp.summary()}")
        print("下一步:", cp.next_pending() or "（全部完成）")
    else:
        cp.reset(args.step)
        print(f"已重置{'步骤 ' + args.step if args.step else '全部'}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
