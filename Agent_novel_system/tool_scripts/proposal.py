# -*- coding: utf-8 -*-
"""proposal.py — 入账提案（P1 · 2026-11-10）

为什么需要这一层：
  现在流水线跑完直接把结果写进生产目录和事实库。AI 抽错一条事实、
  生成了一个不合格章节，**就永久污染了后续所有章节的记忆**。
  参考 novel-studio 的做法：AI 产出先落「提案」，人工勾选采纳后才入账。

设计：
  提案落在 <书>/.proposals/<type>/<id>.json，带 status=pending。
  采纳才走正式的入库函数；拒绝就标记 rejected（保留审计）。
  默认**不阻断**流水线 —— 归档仍照常进行，只是额外产出一份提案供事后核对。
  严格模式下（--strict）可以要求提案全部处理完才允许写下一章。

类型：
  chapter  —— 章节正文（正文已落盘，提案只是"要不要正式归档"的建议记录）
  facts    —— 事实抽取（角色状态、伏笔状态、关系变化）
  summary  —— 摘要

用法（代码）：
    from proposal import ProposalStore
    st = ProposalStore(book)
    pid = st.propose("facts", {"character":"陈疾", ...}, note="第3章抽取")
    st.list_pending("facts")
    st.accept(pid) / st.reject(pid, "抽错了")
"""
from __future__ import annotations

import json
import sys
import uuid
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

KINDS = ("chapter", "facts", "summary")


class ProposalStore:
    def __init__(self, book: str):
        self.book = book
        self.root = bc.book_root(book) / ".proposals"
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, kind: str) -> Path:
        d = self.root / kind
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _path(self, kind: str, pid: str) -> Path:
        return self._dir(kind) / f"{pid}.json"

    # ---------------------------------------------------------- 写

    def propose(self, kind: str, payload: Dict[str, Any],
                note: str = "", chapter: Optional[int] = None) -> str:
        """登记一条待处理提案，返回 proposal id。"""
        if kind not in KINDS:
            raise ValueError(f"未知提案类型 {kind}（可选 {KINDS}）")
        pid = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        rec = {
            "id": pid,
            "kind": kind,
            "book": self.book,
            "chapter": chapter,
            "note": note,
            "status": "pending",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "payload": payload,
        }
        p = self._path(kind, pid)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(p)
        return pid

    def _update(self, kind: str, pid: str, **fields) -> Optional[Dict]:
        p = self._path(kind, pid)
        if not p.exists():
            return None
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        rec.update(fields)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(p)
        return rec

    def accept(self, kind: str, pid: str) -> Optional[Dict]:
        return self._update(kind, pid, status="accepted",
                            resolved_at=datetime.now().isoformat(timespec="seconds"))

    def reject(self, kind: str, pid: str, reason: str = "") -> Optional[Dict]:
        return self._update(kind, pid, status="rejected", reason=reason,
                            resolved_at=datetime.now().isoformat(timespec="seconds"))

    # ---------------------------------------------------------- 读

    def list(self, kind: str, status: Optional[str] = None) -> List[Dict]:
        out = []
        for p in sorted(self._dir(kind).glob("*.json")):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if status and rec.get("status") != status:
                continue
            out.append(rec)
        return out

    def list_pending(self, kind: Optional[str] = None) -> List[Dict]:
        kinds = [kind] if kind else list(KINDS)
        out = []
        for k in kinds:
            out.extend(self.list(k, "pending"))
        return sorted(out, key=lambda r: r.get("created_at", ""))

    def stats(self) -> Dict[str, int]:
        s = {"pending": 0, "accepted": 0, "rejected": 0}
        for k in KINDS:
            for r in self.list(k):
                st = r.get("status", "pending")
                if st in s:
                    s[st] += 1
        return s

    def prune(self, keep_days: int = 30) -> int:
        """清理超过 keep_days 天的已处理提案。返回删除数。"""
        from datetime import timedelta
        cutoff = datetime.now() - timedelta(days=keep_days)
        n = 0
        for k in KINDS:
            for p in self._dir(k).glob("*.json"):
                try:
                    rec = json.loads(p.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                if rec.get("status") == "pending":
                    continue
                try:
                    ts = datetime.fromisoformat(rec.get("resolved_at") or
                                                rec.get("created_at"))
                except (TypeError, ValueError):
                    continue
                if ts < cutoff:
                    p.unlink(missing_ok=True)
                    n += 1
        return n


# ---------------------------------------------------------------- CLI

def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="入账提案管理")
    ap.add_argument("cmd", choices=["list", "accept", "reject", "stats", "prune"])
    ap.add_argument("--book", required=True)
    ap.add_argument("--kind", choices=list(KINDS), default=None)
    ap.add_argument("--id", default=None)
    ap.add_argument("--reason", default="")
    args = ap.parse_args()

    st = ProposalStore(args.book)
    if args.cmd == "list":
        rows = st.list_pending(args.kind)
        if not rows:
            print("没有待处理提案")
        for r in rows:
            print(f"[{r['kind']}] {r['id']}  第{r.get('chapter')}章  {r.get('note','')}")
    elif args.cmd == "stats":
        print(st.stats())
    elif args.cmd == "prune":
        print(f"清理 {st.prune()} 条过期已处理提案")
    elif args.cmd in ("accept", "reject"):
        if not (args.kind and args.id):
            print("需要 --kind 与 --id")
            return 2
        fn = st.accept if args.cmd == "accept" else \
            (lambda k, i: st.reject(k, i, args.reason))
        print(fn(args.kind, args.id))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
