# -*- coding: utf-8 -*-
"""novel_search_lib.py — 跨章检索（2026-11-11）

## 解决什么问题

`novel_check` 只查单章。查不到：
  · 第 40 章的人设和第 3 章矛盾
  · 主角的能力在第 25 章突然变强没有解释
  · 时间线错乱

质检/打磨/调研会话要判断「前文怎么写的」时，没有工具帮它检索 ——
只能靠会话记忆，而 40 章的正文根本装不进上下文。

## 提供什么

  search_chapters(book, query, scope, limit)
    在正文/大纲/角色卡里搜关键词，返回命中段落 + 章号

  find_mentions(book, name)
    某个角色/物品在所有章节里出现的位置（做一致性对比用）

  timeline(book)
    按章号列出每章的时间锚点与关键事件（查时间线错乱）

## 设计取舍

纯字符串匹配 + 上下文切片，**不做语义检索**。
理由：语义检索要向量库（重、慢、不可解释）。
关键词检索虽然漏召，但：
  · 结果可解释（能指出第几章第几段）
  · 零依赖、秒级
  · 会话可以自己换关键词重试
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass


def _chapter_files(book: str) -> List[tuple]:
    """返回 [(章号, Path)]，按章号升序。含草稿与定稿归档。"""
    out = []
    cd = bc.chapters_dir(book)
    if cd.is_dir():
        for f in cd.glob("第*章*.md"):
            m = re.search(r"第(\d{1,3})章", f.stem)
            if m:
                out.append((int(m.group(1)), f))
    ad = bc.archive_dir(book)
    if ad.is_dir():
        for f in ad.glob("第*章*.md"):
            m = re.search(r"第(\d{1,3})章", f.stem)
            if m and not any(n == int(m.group(1)) for n, _ in out):
                out.append((int(m.group(1)), f))
    return sorted(set(out), key=lambda x: x[0])


def _snippets(text: str, query: str, ctx: int = 40) -> List[str]:
    """在 text 里找 query，返回带上下文的片段。"""
    hits = []
    for m in re.finditer(re.escape(query), text):
        a = max(0, m.start() - ctx)
        b = min(len(text), m.end() + ctx)
        seg = text[a:b].replace("\n", " ").strip()
        hits.append(("…" if a > 0 else "") + seg + ("…" if b < len(text) else ""))
    return hits


def search_chapters(book: str, query: str,
                    scope: str = "all", limit: int = 20) -> Dict[str, Any]:
    """跨章检索。

    scope:
      chapters  只搜正文
      outline   只搜大纲（世界观/总纲/卷纲/卷弧/细纲）
      all       都搜
    """
    if not query or not query.strip():
        return {"ok": False, "error": "query 必填"}

    results: List[dict] = []

    # ---- 正文 ----
    if scope in ("chapters", "all"):
        for num, p in _chapter_files(book):
            try:
                t = p.read_text(encoding="utf-8")
            except OSError:
                continue
            ss = _snippets(t, query)
            if ss:
                results.append({
                    "where": f"第{num}章",
                    "file": p.name,
                    "count": len(ss),
                    "samples": ss[:3],
                })

    # ---- 大纲 ----
    if scope in ("outline", "all"):
        od = bc.outline_dir(book)
        if od.is_dir():
            for p in sorted(od.glob("*.md")):
                try:
                    t = p.read_text(encoding="utf-8")
                except OSError:
                    continue
                ss = _snippets(t, query)
                if ss:
                    results.append({
                        "where": "大纲",
                        "file": p.name,
                        "count": len(ss),
                        "samples": ss[:2],
                    })

    # ---- 角色卡 / 伏笔 / 物品 ----
    if scope in ("all", "meta"):
        import json
        for name, p in [
            ("角色卡", bc.book_root(book) / "characters.json"),
            ("伏笔", bc.book_root(book) / "foreshadow.json"),
            ("物品", bc.book_root(book) / "items.json"),
        ]:
            if not p.exists():
                continue
            try:
                raw = p.read_text(encoding="utf-8")
            except OSError:
                continue
            if query in raw:
                ss = _snippets(raw, query, ctx=30)
                results.append({
                    "where": name, "file": p.name,
                    "count": len(ss), "samples": ss[:2],
                })

    total = sum(r["count"] for r in results)
    return {
        "ok": True,
        "book": book,
        "query": query,
        "scope": scope,
        "total_hits": total,
        "where_count": len(results),
        "results": results[:limit],
        "note": "纯关键词匹配，不是语义检索。没搜到可以换关键词再试。",
    }


def find_mentions(book: str, name: str) -> Dict[str, Any]:
    """某角色/物品在所有章节出现的章号列表。

    做一致性对比用：先看它出现过哪几章，再挑关键章读。
    """
    if not name:
        return {"ok": False, "error": "name 必填"}
    hits = []
    for num, p in _chapter_files(book):
        try:
            t = p.read_text(encoding="utf-8")
        except OSError:
            continue
        c = t.count(name)
        if c:
            hits.append({"chapter": num, "count": c, "file": p.name})
    return {
        "ok": True,
        "book": book,
        "name": name,
        "appears_in": len(hits),
        "total": sum(h["count"] for h in hits),
        "chapters": hits,
    }


# 时间锚点：数字+时间单位，或"第二天/三天后"这类
RE_TIME = re.compile(
    r"(?:\d+\s*(?:秒|分钟|小时|天|日|周|月|年)前?"
    r"|(?:次|第二|第三|第四|第五|几)天"
    r"|(?:过了|又过了)\s*\d+\s*(?:天|日|小时)"
    r"|凌晨|清晨|上午|中午|下午|傍晚|夜里|半夜|深夜)"
)


def timeline(book: str, limit: int = 5) -> Dict[str, Any]:
    """按章列出时间锚点，供查时间线错乱。"""
    items = []
    for num, p in _chapter_files(book):
        try:
            t = p.read_text(encoding="utf-8")
        except OSError:
            continue
        anchors = list(dict.fromkeys(RE_TIME.findall(t)))[:limit]
        # 首行当标题
        title = next((ln.strip("# ").strip() for ln in t.splitlines()
                      if ln.strip()), "")[:30]
        items.append({"chapter": num, "title": title, "anchors": anchors})
    return {
        "ok": True,
        "book": book,
        "chapters": len(items),
        "items": items,
        "note": "时间锚点用正则抓的，可能漏。用来快速扫"
                "「第10章说三天后，第11章又回到当天」这类明显错乱。",
    }


# ─────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────

def _main() -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(description="跨章检索")
    ap.add_argument("cmd", choices=["search", "mentions", "timeline"])
    ap.add_argument("--book", default=None)
    ap.add_argument("--query", default=None)
    ap.add_argument("--name", default=None)
    ap.add_argument("--scope", default="all",
                    choices=["chapters", "outline", "all", "meta"])
    args = ap.parse_args()

    book = args.book or bc.active_book()
    if not book:
        print(json.dumps({"ok": False, "error": "书库为空"}, ensure_ascii=False))
        return 1

    if args.cmd == "search":
        r = search_chapters(book, args.query or "", args.scope)
    elif args.cmd == "mentions":
        r = find_mentions(book, args.name or "")
    else:
        r = timeline(book)

    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
