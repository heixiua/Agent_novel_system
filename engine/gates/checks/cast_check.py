#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cast_check.py —— 在场名单章号一致性检查（2026-11-24 新增）。

问题：`canon/chapter_cast.md` 每次生成都会覆盖，只保留一章的名单。
写第 N 章前若忘了重跑 gen_chapter_cast.py --chapter N，作家手里拿的是
上一章的名单，会照着错误的名单写（该出场的人没写、不该出场的人写了）。

本检查做三件事：
1. 文件在不在（缺 → P1）。
2. 头部「第N章」与本次要审的章号是否一致（不一致 → P1，指名该重跑）。
3. 名单里的人数与该章 continuity 的 cast 是否对得上（对不上 → P2，只提示）。

协议：stdout 打 [P1]/[P2]，gate 用 parse_counts 统计。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
ENGINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ENGINE))
import book_context as bc  # noqa: E402

RE_HEAD = re.compile(r"第\s*(\d+)\s*章")


def read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def is_archived(root: Path, ch: int) -> bool:
    """按 gate.chapter_path 同口径判「已归档」：工作位优先。

    2026-11-25 修（C13）：原实现只看 chapters/定稿归档——工作位（根目录）有稿时
    （正在写、返修中、刚交稿未封版）也判成已归档，名单错位从 P1 降成 P2，
    恰好把首章最该拦的时候放水。现在：
      根目录有稿   → False（未归档，名单错位必须 P1）
      根目录无稿、归档有稿 → True（已封版历史章，降 P2）
      两处都没有   → False
    与 gate.chapter_path / scheduler.chapter_md5_of 取稿顺序一致。
    """
    # 2026-11-26 C37 收口：统一取稿入口能看见「章目录」工作稿，先问它
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
        from chapter_locator import locate as _locate
        _hit = _locate(root, int(ch))
        if _hit is not None:
            return "定稿归档" in _hit.parts
    except Exception:  # noqa: BLE001
        pass
    work = root / "chapters"
    for nm in (f"第{ch:02d}章.md", f"第{ch:02d}章_最终定稿.md"):
        if (work / nm).is_file():
            return False
    d = work / "定稿归档"
    for nm in (f"第{ch:02d}章_最终定稿.md", f"第{ch:02d}章.md"):
        if (d / nm).exists():
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    root = bc.book_root(a.book)
    cast_md = root / "canon" / "chapter_cast.md"
    hist = root / "canon" / f"chapter_cast_第{a.chapter:02d}章.md"
    issues = []

    # 优先读该章历史档（gen_chapter_cast.py --all 回填）。有历史档 = 该章名单确实生成过。
    src, same_ch = None, True
    if hist.is_file():
        src = hist
    elif cast_md.is_file():
        src = cast_md
    else:
        issues.append({"level": "P1", "kind": "在场名单缺失",
                       "detail": "canon/chapter_cast.md 不存在",
                       "hint": f"跑 gen_chapter_cast.py --book {a.book} --chapter {a.chapter}"})

    if src is None:
        pass
    else:
        text = src.read_text(encoding="utf-8")
        if src == cast_md:
            head = text.strip().splitlines()[0] if text.strip() else ""
            m = RE_HEAD.search(head)
            if not m:
                issues.append({"level": "P1", "kind": "名单章号不可读",
                               "detail": f"首行无「第N章」：{head[:60]}", "hint": "重跑生成器"})
            else:
                cast_ch = int(m.group(1))
                same_ch = cast_ch == a.chapter
                if not same_ch:
                    lv = "P2" if is_archived(root, a.chapter) else "P1"
                    issues.append({"level": lv, "kind": "名单章号错位",
                                   "detail": f"只有 chapter_cast.md（第{cast_ch}章），没有第{a.chapter}章历史档"
                                             + ("；该章已归档，按历史遗留降级" if lv == "P2" else ""),
                                   "hint": f"跑 gen_chapter_cast.py --book {a.book} --chapter {a.chapter} 生成该章名单"})

        # 人数 vs continuity cast —— 只在该章名单确实存在时比
        if same_ch:
            listed = len(re.findall(r"^\|\s*[^\|]+\|\s*[ABC]\s*\|", text, re.M))
            cc_p = root / "canon" / "chapter_continuity.json"
            if cc_p.is_file():
                try:
                    cc = json.loads(read(cc_p))
                    cast = (cc.get("chapters", {}).get(str(a.chapter), {}) or {}).get("cast") or []
                    if cast and listed != len(cast):
                        issues.append({"level": "P2", "kind": "名单人数不符",
                                       "detail": f"cast_check 数出 {listed} 人，continuity 登记 {len(cast)} 人",
                                       "hint": "核对 chapter_continuity.json 的 cast 是否漏登"})
                except Exception:
                    pass

    p1 = sum(1 for i in issues if i.get("level") == "P1")
    p2 = sum(1 for i in issues if i.get("level") == "P2")
    if a.json:
        print(json.dumps({"book": a.book, "chapter": a.chapter, "p0": 0, "p1": p1, "p2": p2,
                          "issues": issues}, ensure_ascii=False, indent=1))
    else:
        print(f"=== 在场名单一致性 · {a.book} 第{a.chapter}章 ===")
        if not issues:
            print("  ✓ 名单章号与本章一致")
        for i in issues:
            print(f"  [{i['level']}] {i['kind']}：{i['detail']}")
            print(f"        → {i['hint']}")
    print(f"P0=0 P1={p1} P2={p2}")
    return 1 if p1 else 0


if __name__ == "__main__":
    sys.exit(main())
