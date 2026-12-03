#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/bulk_read.py —— 分层读章（防爆上下文）。

书1实测：8章全量 58K tokens → 分层 11.7K。API 无状态，每次只装需要的层。
四种模式：
  common  : 只读共识/口径/人物/范式（开任何章都要的基础层）
  chapter : common + 指定章的连续性锚点 + 上一章末（接笔点）
  text    : 只读指定章正文全文（供质检通读）
  one     : 指定章的一切（common + 该章正文 + 锚点），单次最全

输出到 stdout，可 pipe 给 prompt_builder 或直接看。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"

COMMON_FILES = ["canon/口径表.md", "canon/共识.json", "canon/style_bind.json",
                "canon/characters.json", "canon/foreshadow.json"]


def rd(p: Path, limit: int = 0) -> str:
    if not p.is_file():
        return ""
    t = p.read_text(encoding="utf-8")
    return t[:limit] if limit else t


def common_pack(book_dir: Path, n: int = 0) -> str:
    """基础层。characters.json 不走原文直读 —— 走 character_state 按章视图（C32）。

    直读会把所有人「第6章末」的知情/后果一起塞给正在写第2章的人（他知道得太早）。
    """
    parts = []
    for rel in COMMON_FILES:
        if rel == "canon/characters.json":
            try:
                sys.path.insert(0, str(HERE))
                import character_state as cs
                view = cs.view_text(book_dir.name, n or 1)
                parts.append(f"===== canon/characters.json（按第{n or 1}章开工时点取数）=====\n"
                             f"# 静态层照写；滚动状态只到第{(n or 1) - 1}章末，未记录即未记录，不回落到未来章。\n"
                             f"{view}")
            except Exception as e:  # noqa: BLE001
                parts.append(f"===== canon/characters.json（按章视图失败：{type(e).__name__}: {e}）=====\n"
                             f"# 注入已拒绝原文直读；先修 character_state.py 再开写\n")
            continue
        t = rd(book_dir / rel)
        if t:
            parts.append(f"===== {rel} =====\n{t}")
    return "\n\n".join(parts)


def chapter_anchor(book_dir: Path, n: int) -> str:
    """连续性锚点：从 narrative_momentum 或 chapter_continuity 取本章。"""
    for rel in ["materials/narrative_momentum.json", "canon/chapter_continuity.json"]:
        p = book_dir / rel
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            ch = (d.get("chapters") or {}).get(str(n)) or {}
            if ch:
                keys = ("turn", "status", "hook", "date", "place", "cast", "summary")
                return f"===== {rel} 第{n}章 =====\n" + "\n".join(
                    f"{k}: {ch[k]}" for k in keys if k in ch)
        except Exception:
            pass
    return ""


def prev_tail(book_dir: Path, n: int, lines: int = 12) -> str:
    """上一章末尾（接笔点）。两本书定稿命名不同，都试。"""
    # 2026-11-26 C37：先问统一取稿入口（章目录稿也算稿）
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parent))
        from chapter_locator import locate as _locate
        _hit = None
        _hit = _locate(book_dir, int(n - 1))
    except Exception:  # noqa: BLE001
        _hit = None
    p = _hit if _hit is not None else (book_dir / "chapters" / "定稿归档" / f"第{n-1:02d}章.md")
    if p.is_file():
        last = [l for l in rd(p).splitlines() if l.strip()][-lines:]
        return f"===== 第{n-1}章末{lines}行（接笔点）=====\n" + "\n".join(last)
    return ""


def chapter_text(book_dir: Path, n: int) -> str:
    """本章工作稿（或定稿）。"""
    # 2026-11-26 C37：先问统一取稿入口（章目录稿也算稿）
    _hit = None
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parent))
        from chapter_locator import locate as _locate
        _hit = _locate(book_dir, int(n))
    except Exception:  # noqa: BLE001
        _hit = None
    if _hit is not None and _hit.is_file():
        tag = "定稿" if "定稿归档" in _hit.parts else "正文"
        return f"===== 第{n}章{tag} =====\n{rd(_hit)}"
    for suffix in ("", "_最终定稿"):
        p = book_dir / "chapters" / f"第{n:02d}章{suffix}.md"
        if p.is_file():
            return f"===== 第{n}章正文 =====\n{rd(p)}"
        p2 = book_dir / "chapters" / "定稿归档" / f"第{n:02d}章{suffix}.md"
        if p2.is_file():
            return f"===== 第{n}章正文（定稿）=====\n{rd(p2)}"
    return ""


def chapter_summary(book_dir: Path, n: int) -> str:
    """章级摘要层（三级记忆的第一级）：从 continuity/momentum 取 summary，200字内。"""
    for rel in ("canon/chapter_continuity.json", "materials/narrative_momentum.json"):
        p = book_dir / rel
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            ch = (d.get("chapters") or {}).get(str(n)) or {}
            s = ch.get("summary") or " ".join(str(ch.get(k, "")) for k in ("turn", "status", "hook"))
            if s:
                return f"===== 第{n}章摘要（记忆层）=====\n{s[:400]}"
        except Exception:
            pass
    return ""


def pack_budget(book_dir: Path, n: int, budget: int) -> str:
    """按 token 预算 ranked 打包上下文（对标 Novel-OS 的 context pack）。

    优先级（从高到低，超预算时先砍低优先）：
      P0 契约层：口径表 + 本章任务卡/锚点（绝不能砍）
      P1 记忆层：最近3章摘要 + 上章末接笔点
      P2 正文章：前文全文（最贵，先砍）
      P3 背景层：人物/伏笔/写作知识（可压缩）
    参数 budget 是字符预算（约 budget/2 tokens）。
    """
    tiers = []
    # P0 契约
    p0 = common_pack(book_dir, n)
    tiers.append(("P0契约", p0))
    if n:
        p0b = chapter_anchor(book_dir, n)
        if p0b:
            tiers.append(("P0本章锚点", p0b))
    # P1 记忆：最近3章摘要 + 上章末
    mem = []
    for k in range(max(1, n - 2), n) if n else []:
        s = chapter_summary(book_dir, k)
        if s:
            mem.append(s)
    if n and n > 1:
        mem.append(prev_tail(book_dir, n, 8))
    if mem:
        tiers.append(("P1记忆", "\n".join(mem)))
    # P2 正文（从上章倒推，能装多少装多少）
    if n and n > 1:
        t = chapter_text(book_dir, n - 1)
        if t:
            tiers.append(("P2前文", t))
    out, used = [], 0
    for label, content in tiers:
        if used + len(content) <= budget:
            out.append(f"[{label}]\n{content}")
            used += len(content)
        elif label.startswith("P0"):
            # P0 超预算也强塞（契约不可砍）
            out.append(f"[{label}·超预算强制]\n{content[:budget - used]}")
            used = budget
            break
    result = "\n\n".join(out)
    print(f"[budget] P0-P3分层打包 used={used}/{budget} 字符 ≈ {used//2} tokens, "
          f"装入 {len(out)} 层（砍掉低优先级）", file=sys.stderr)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="分层读章（防爆上下文）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--mode", choices=["common", "chapter", "text", "one", "budget"], default="common")
    ap.add_argument("--chapter", type=int, default=0)
    ap.add_argument("--budget", type=int, default=24000, help="budget模式的字符预算（约/2 tokens）")
    a = ap.parse_args()
    book_dir = BOOKS / a.book
    if not book_dir.is_dir():
        print(f"✗ 无书库: {book_dir}")
        return 2
    if a.mode == "budget":
        out = pack_budget(book_dir, a.chapter, a.budget)
    else:
        parts = []
        if a.mode in ("common", "chapter", "one"):
            parts.append(common_pack(book_dir, a.chapter))
        if a.mode in ("chapter", "one") and a.chapter:
            parts.append(chapter_anchor(book_dir, a.chapter))
            parts.append(prev_tail(book_dir, a.chapter))
        if a.mode in ("text", "one") and a.chapter:
            parts.append(chapter_text(book_dir, a.chapter))
        out = "\n\n".join(p for p in parts if p)
    print(out)
    print(f"\n[bulk_read] {a.book} mode={a.mode} ch={a.chapter} → {len(out)} 字符 ≈ {len(out)//2} tokens", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
