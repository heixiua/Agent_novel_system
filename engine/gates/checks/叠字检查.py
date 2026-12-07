#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""句内叠字病句检查（总控 2026-11-17）

起因：第8章「她**从那叠纸里从那叠纸底下**抽出一张」——
4字窗口紧邻重复，八查全绿、只有质检人眼抓到。

查什么（只查机器能判的，不重复 return_fix/expand_dup 的职责）：
  1. 同句内 **3字及以上窗口紧邻重复**（如「从那叠纸里从那叠纸底下」）
     —— 排除 1-2 字的正常叠词（一声一声/一笔一笔/看看）
  2. 同句内 同一 4 字窗口出现两次且间隔 ≤6 字（如「从那叠纸……从那叠纸」）
     —— 这是「补写残留」的典型形态
不查：跨句重复（expand_dup 已管）、整段复写（book_audit 已管）。

只报 P2（自然语言有例外，例如刻意排比），交人眼复核；不阻塞 gate。
用法：python 01_代码/tool_scripts/叠字检查.py --book 我在南梁写死法 [--chapter N|--all]
退出码恒为 0。
"""
from __future__ import annotations
import argparse
import hashlib
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
BOOKS = PATHS.library
CN = re.compile(r"[\u4e00-\u9fff]")


def sentences(text: str) -> list[tuple[int, str]]:
    """按句末标点切句，返回 (行号, 句子)"""
    out = []
    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        for sent in re.split(r"[。！？；]", s):
            sent = sent.strip()
            if len(sent) >= 8:
                out.append((ln, sent))
    return out


def adjacent_repeat(sent: str) -> list[str]:
    """4字及以上窗口紧邻重复：ABAB 型且 |A|>=4。
    3字窗口多为「一个字一个字」「拖几日拖几日」这类刻意反复，不报。"""
    hits = []
    for L in (6, 5, 4):
        for i in range(len(sent) - 2 * L + 1):
            a, b = sent[i:i + L], sent[i + L:i + 2 * L]
            if a != b:
                continue
            if not all(CN.match(c) for c in a):
                continue
            # 排除「一笔一笔」类：窗口内本身是叠词结构
            if a[0] == a[1] and a[2] == a[3] and L == 4:
                continue
            hits.append(a + b)
            break
        if hits:
            break
    return hits


def near_repeat(sent: str) -> list[str]:
    """同一 4字实词窗口在句内紧邻重现（间隔≤2字），且不含虚词。
    典型：从那叠纸里从那叠纸底下。
    排除：排比/反复（不敢再收你，也不敢再收／各有各的册，各有各的）。"""
    FUNC = set("也不是的了在有是个对着把这你他她我之其而")
    hits = []
    seen = set()
    for i in range(len(sent) - 3):
        w = sent[i:i + 4]
        if not all(CN.match(c) for c in w) or w in seen:
            continue
        if any(c in FUNC for c in w):
            continue
        j = sent.find(w, i + 4)
        if 0 <= j - (i + 4) <= 2:
            hits.append(sent[i:j + 4])
            seen.add(w)
    return hits


def candidates(bd: Path, n: int) -> list[Path]:
    """取稿候选，与 gate.chapter_path 同序（2026-11-26 修）：
    原先只认「chapters/第NN章.md」和「定稿归档/第NN章_最终定稿.md」，
    而现行布局是 chapters/第NN章/第NN章.md、书1 归档是 定稿归档/第NN章.md（无 _最终定稿 后缀），
    结果封版章一移进归档，本查就报 P1 CHAPTER_TEXT_MISSING —— 假红，不是正文的错。
    工作位优先、归档兜底（与 gate 一致，返修稿不会被归档旧稿顶掉）。
    """
    d = bd / "chapters"
    return [
        d / f"第{n:02d}章_最终定稿.md",
        d / f"第{n:02d}章.md",
        d / f"第{n:02d}章" / f"第{n:02d}章.md",
        d / f"第{n:02d}章" / "正文.md",
        d / f"第{n}章.md",
        d / "定稿归档" / f"第{n:02d}章_最终定稿.md",
        d / "定稿归档" / f"第{n:02d}章.md",
    ]


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()[:12].upper()


def check(book: str, chapters: list[int]) -> int:
    bd = BOOKS / book
    files = []
    missing_ch = []
    dups = {}                                # 章号 -> (读的那份, [其它副本])
    if chapters:
        for n in chapters:
            hit = None
            exist = [p for p in candidates(bd, n) if p.exists()]
            for p in candidates(bd, n):
                if p.exists():
                    hit = p
                    break
            if hit:
                files.append(hit)
                if len(exist) > 1:
                    dups[n] = (hit, [p for p in exist if p != hit])
            else:
                missing_ch.append(n)
    else:
        files = sorted((bd / "chapters" / "定稿归档").glob("第*章*.md")) + \
                sorted((bd / "chapters").glob("第*章*.md")) + \
                sorted((bd / "chapters").glob("第*章/第*章.md"))
    total = 0
    for p in files:
        rows = []
        for ln, sent in sentences(p.read_text(encoding="utf-8")):
            for h in adjacent_repeat(sent):
                rows.append((ln, "紧邻重复", h))
            for h in near_repeat(sent):
                rows.append((ln, "近距重复", h))
        print(f"=== 叠字检查 · {p.name} ===")
        if rows:
            for ln, kind, frag in rows[:12]:
                print(f"  L{ln} [{kind}] {frag}")
        else:
            print("  无")
        p1 = 0
        # 2026-11-26 B13 三阶：同一章存在多份副本（根部 + 章目录 + 归档）。
        # 闸门只读第一份，另一份被改就成了"看不见的稿"：改了也不生效、
        # 或者两份越走越远。副本不一致=P1（人必须先决定哪份是真稿）；
        # 副本一致=P2（冗余，删一份即可）。
        for n, (used, others) in dups.items():
            if used != p:
                continue
            for o in others:
                same = _md5(o) == _md5(p)
                if same:
                    print(f"  [P2] CHAPTER_COPY_DUP {o.relative_to(bd).as_posix()} 与闸门取稿同内容"
                          f"（冗余副本，改动只认取稿那份）")
                else:
                    p1 += 1
                    print(f"  [P1] CHAPTER_COPY_DIVERGED {o.relative_to(bd).as_posix()} 与取稿"
                          f"{p.relative_to(bd).as_posix()} 内容不同 —— 闸门读的是后者，先定哪份是真稿")
        print(f"P1: {p1}  P2: {len(rows) + sum(len(v[1]) for v in dups.values())}（只报P2；刻意排比以人眼为准）")
        total += len(rows) + sum(len(v[1]) for v in dups.values())
    if missing_ch:
        from _chapter_guard import missing
        return missing(book, missing_ch[0], f"本次共 {len(missing_ch)} 章找不到：{missing_ch}")
    print(f"\n合计 P2: {total}　exit=0（不阻塞 gate）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="句内叠字病句检查（只报P2）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append", default=[])
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    return check(a.book, [] if a.all else (a.chapter or [8]))


if __name__ == "__main__":
    sys.exit(main())
