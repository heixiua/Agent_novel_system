#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""para_split_check.py —— 第34查：段落切分过碎（2026-11-27 新增）

## 为什么要有这一件

2026-11-27 实测发现：我们第1章"叙述转折率 0%""悬空设景 1.62倍"，
两个看似不同的病，**同一个根因：段落切得太碎**。

对照实测（每本取 70~150 章）：
| 书 | 叙述段/千字 | 叙述段长中位 |
|---|---|---|
| 冒姓琅琊（对标） | **2.79** | **84** |
| 剑来 | 3.03 | 85 |
| 绍宋 | 5.08 | 92 |
| 雪中悍刀行 | 3.06 | 118 |

汇总（434 章）：**min 0.92 / p5 1.32 / 中位 3.53 / max 9.13**（个/千字）

**我们第1章：32 段 / 3063 字 = 10.45 个/千字 —— 超过神作最大值 9.13。**
段长中位只有 18 字（神作 84~118）。

**每段只有 18 字，四拍（看见/不对劲/推出去/落到我）根本放不下。**
所以真正该做的不是"教怎么写好句子"，而是**先合并段落**。

## 判据

叙述段密度 = 含≥25汉字且无对白的段落数 ÷ (汉字/1000)

- > **9.0**（超过神作最大值 9.13 附近）→ **P1**：切得太碎
- > **7.0** → P2：偏碎
- ≤ 7.0 → OK

另附「叙述段长中位」参考（神作 84~118）：
- < 30 → 提示（段太短，装不下推理）

## 已验证的修复效果（只合并段落、不改一个字）
| | 合并前 | 合并后 |
|---|---|---|
| 叙述段 | 33 | 30 |
| 段长中位 | 18 | **88** |
| 转折率 | 54.5% | **60.0%** |
| 悬空设景 | 0.88 倍 | **0.44 倍** |

→ 合并不改文字，两项判据都变好。**这是"免费的提升"。**

## 退出码
0 通过｜1 有P1｜2 无正文（fail-closed）
"""
from __future__ import annotations
import argparse, re, sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1]
ROOT = HERE.parents[2]
sys.path.insert(0, str(ENGINE))
try:
    from chapter_locator import locate as _locate
except Exception:
    _locate = None

BOOKS = PATHS.library
HAN = re.compile(r"[\u4e00-\u9fff]")
TOC = re.compile(r"^(第[一二三四五六七八九十百零〇\d]+[章节回卷]|目录|Contents|楔子|序章|尾声)")
META = re.compile(r"^(作者|简介|内容简介|出版社|字数|更新)")

# 神作 434 章实测
DENSITY_MAX = 9.13      # 神作最大值
DENSITY_MID = 3.53      # 神作中位
MEDIAN_MIN = 30         # 段长中位下限（神作 84~118，30 已相当宽松）

P1_DENSITY = 9.0
P2_DENSITY = 7.0


def han(s): return len(HAN.findall(s))


def clean(text: str) -> str:
    out = []
    for l in text.split("\n"):
        s = l.lstrip("\ufeff").strip()
        if not s:
            out.append("")
            continue
        if TOC.match(s) or META.match(s):
            continue
        out.append(l)
    return "\n".join(out)


def paras_of(t: str):
    blocks = [b.strip() for b in re.split(r"\n\s*\n", t) if b.strip()]
    lines = [l.strip() for l in t.split("\n") if l.strip()]
    if not blocks or len(blocks) < max(3, len(lines) // 3):
        merged, buf, cnt = [], [], 0
        for l in lines:
            buf.append(l); cnt += han(l)
            if cnt >= 60:
                merged.append("".join(buf)); buf, cnt = [], 0
        if buf:
            merged.append("".join(buf))
        return merged
    return blocks


def locate(book, n):
    if _locate:
        try:
            f = _locate(book, n)
            if f:
                return Path(f)
        except Exception:
            pass
    d = BOOKS / book / "chapters"
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = d / name
        if p.is_file():
            return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book")
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--file")
    a = ap.parse_args()

    f = Path(a.file) if a.file else (locate(a.book, a.chapter) if a.book and a.chapter else None)
    if not f or not f.is_file():
        print("[P0] 找不到正文文件（fail-closed）")
        print("P0: 1  P1: 0  P2: 0")
        return 2

    text = clean(f.read_text(encoding="utf-8", errors="replace"))
    H = han(text)
    if H < 500:
        print(f"[P2] 正文仅 {H} 汉字，样本过小不判")
        print("P0: 0  P1: 0  P2: 0")
        return 0

    paras = paras_of(text)
    narr = [p for p in paras if han(p) >= 25 and "“" not in p]
    if len(narr) < 3:
        print(f"[P2] 叙述段仅 {len(narr)} 个，样本过小不判")
        print("P0: 0  P1: 0  P2: 0")
        return 0

    density = len(narr) / H * 1000
    lens = sorted(han(p) for p in narr)
    median = lens[len(lens) // 2]

    print(f"=== 段落切分 · {f.name} ===")
    print(f"汉字 {H}｜叙述段 {len(narr)}｜密度 {density:.2f} 个/千字"
          f"（神作 {DENSITY_MAX} 为上限，中位 {DENSITY_MID}）"
          f"｜段长中位 {median}（神作 84~118）")

    if density > P1_DENSITY:
        print(f"[P1] 叙述段密度 {density:.2f} > {P1_DENSITY}（已超过神作最大值 {DENSITY_MAX}）")
        print("     段落切得太碎：每段装不下「看见→不对劲→推出去→落到我」四拍。")
        print(f"     对标：冒姓琅琊 2.79 个/千字、段长中位 84；我们 {density:.2f}、中位 {median}")
        print("     改法：把相邻的短叙述段**合并成块**（不删字、只重排段落边界），")
        print("           遇到对白段就断开。实测合并后转折率 +5.5pt、悬空设景减半。")
        print("P0: 0  P1: 1  P2: 0")
        return 1

    if density > P2_DENSITY:
        print(f"[P2] 叙述段密度 {density:.2f} > {P2_DENSITY}，偏碎")
        if median < MEDIAN_MIN:
            print(f"     段长中位 {median} < {MEDIAN_MIN}，建议合并相邻短段")
        print("P0: 0  P1: 0  P2: 1")
        return 0

    print("OK 段落切分正常")
    if median < MEDIAN_MIN:
        print(f"[提示] 段长中位 {median} 偏短（神作 84~118），可考虑合并")
    print("P0: 0  P1: 0  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
