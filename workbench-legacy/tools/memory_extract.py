#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""memory_extract.py —— 从按章档案自动提取"全书记忆候选"（纯代码，不调 AI）。

设计原则（出资人铁律：不靠 AI 自觉）：
  AI/脚本出候选，人确认。绝不让脚本自动把候选当权威真源。
  数据源是 档案/第NN章.md 的「角色随章变化」表格——档案员已把"章后状态"
  写成结构化表格，这里用代码把它转成 {title,content,chapter} 候选条目。

流程：
  1. 默认：`--chapter N` 提取该章候选，打印给人看（JSON）。
  2. `--all`：提取所有档案章的候选，输出候选清单（不写盘）。
  3. `--merge`：把候选并入 canon/memory.json（按 title 去重，不覆盖人已改的同名条目）。
     合并前总是先打印将要写入的条目，人可先跑不带 --merge 看清楚。

用法：
  python memory_extract.py --book 我在南梁写死法 --all
  python memory_extract.py --book 我在南梁写死法 --chapter 1
  python memory_extract.py --book 我在南梁写死法 --all --merge
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"


def parse_dossier(path: pathlib.Path, chapter: int) -> list[dict]:
    """从「角色随章变化」表提取候选：每行 | 人 | 章前 | 章后 | 依据 |。"""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    m = re.search(r"##\s*角色随章变化\s*\n(.*?)(?=\n## |\Z)", text, re.S)
    if not m:
        return []
    section = m.group(1)
    out = []
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        who, before, after = cells[0], cells[1], cells[2]
        if who in ("人", "---", "") or set(who) <= set("-: "):
            continue
        if not after or after in ("无", "—", "-"):
            continue
        if "无档案" in after and len(after) < 12:
            continue
        out.append({
            "title": f"{who}·第{chapter}章状态",
            "content": after[:300],
            "chapter": chapter,
            "source": f"档案/第{chapter:02d}章.md",
        })
    return out


def load_memory(book: str) -> dict:
    p = BOOKS / book / "canon" / "memory.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"items": []}


def extract(book: str, chapters: list[int]) -> list[dict]:
    all_items = []
    for ch in chapters:
        p = BOOKS / book / "档案" / f"第{ch:02d}章.md"
        all_items.extend(parse_dossier(p, ch))
    return all_items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--merge", action="store_true", help="并入 canon/memory.json（按 title 去重）")
    a = ap.parse_args()

    if a.chapter:
        chapters = [a.chapter]
    elif a.all:
        dd = BOOKS / a.book / "档案"
        chapters = sorted(int(m.group(1)) for f in dd.glob("第*章*.md")
                          if (m := re.search(r"第(\d+)章", f.name)))
    else:
        ap.error("给 --chapter N 或 --all")

    cands = extract(a.book, chapters)
    print(f"从 {len(chapters)} 章档案提取到 {len(cands)} 条记忆候选（脚本出候选，需人确认）：\n")
    for c in cands:
        print(f"  [{c['title']}] {c['content'][:70]}…")

    if a.merge:
        mem = load_memory(a.book)
        items = list(mem.get("items", []))
        existing = {x.get("title") for x in items}
        added = 0
        for c in cands:
            if c["title"] not in existing:
                items.append({k: c[k] for k in ("title", "content", "chapter")})
                existing.add(c["title"])
                added += 1
        mem["items"] = items
        mem["updated"] = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        p = BOOKS / a.book / "canon" / "memory.json"
        p.write_text(json.dumps(mem, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        print(f"\n✓ 并入 {added} 条（跳过 {len(cands)-added} 条同标题），memory.json 现共 {len(items)} 条")
        print("  ⚠ 候选来自档案表格，是草稿不是权威；请在工作台「记忆」tab 逐条核对/修改。")
    else:
        print("\n（未写盘。加 --merge 才并入 memory.json）")


if __name__ == "__main__":
    main()
