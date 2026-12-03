# -*- coding: utf-8 -*-
"""对话推进诊断（C41，2026-11-26）

不是闸门，是尺子：测「一章的对话里，有多少是在把已经说过的事再说一遍」。
为什么不做成 P1/P2 检查器：语义重复有正当例外（施压、复诵判词、当堂记档），
机器判死会误杀。这里只出数，给人/质检一句话结论用。

与既有工具的分工（2026-11-26 查重结论，别当两把重复的轮子用）：
  · `gates/checks/expand_dup_check.py`（在闸门里）：按「同一实体＋同一动作出现≥2 次」判
    扩写凑字数。它管"叙事层把同一动作写两遍"。
  · `gates/checks/chapter_dup_check.py`（在闸门里）：跨章比对骨架/句尾套式。
  · **本工具**：只提「引号内的对话」，按两条对话的最长公共子串判「甲说过的，乙又述一遍」。
    实测第1章：expand 判 P1=0（绿），本工具却报 6 处互述 —— 它抓的是**对白互述**，
    expand 抓的是**叙述动作重复**，两者盲区不同，故不是重复造轮子；但也因此**不进闸门**，
    只作诊断尺（并入 expand 需要先证明不会误杀施压/复诵判词）。

三个指标：
  1. 对话条数（“…”内的句子）
  2. 重述对：两条对话的最长公共子串 ≥ MIN_LCS —— 同一件事被说了两遍
  3. 关键词复现：文中反复出现的事实词（数字＋三日前/账/工钱/字…）次数

用法：
    python 01_引擎\\talk_progress.py --book 我在南梁写死法 --chapter 1
    python 01_引擎\\talk_progress.py --book 我在南梁写死法 --chapter 2 --min-lcs 6
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "gates"))
import gate as G  # noqa: E402

QUOTE = re.compile(r"“([^”]{2,120})”")
FACT_WORDS = ("三日前", "今日", "明日", "七日", "账", "工钱", "名录", "字", "抖", "纸号", "保状", "指使", "图利")


def lcs(a: str, b: str) -> str:
    if not a or not b:
        return ""
    best, m, n = "", len(a), len(b)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    end = 0
    for i in range(1, m + 1):
        ai = a[i - 1]
        for j in range(1, n + 1):
            if ai == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
                if dp[i][j] > len(best):
                    best = a[i - dp[i][j]:i]
                    end = i
    return best


def norm(s: str) -> str:
    return re.sub(r"[^\u4e00-\u9fff0-9]", "", s)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--min-lcs", type=int, default=6)
    a = ap.parse_args()

    p = G.chapter_path(a.book, a.chapter)
    if not p:
        print(f"[无正文] {a.book} 第{a.chapter}章——先有稿再谈对话")
        return 2
    text = p.read_text(encoding="utf-8")
    qs = [(m.start(), norm(m.group(1))) for m in QUOTE.finditer(text)]
    lines = text.splitlines()
    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    print(f"[对话推进] {p.name}｜{len(text)} 字节｜对话 {len(qs)} 条")
    pairs = []
    for i in range(len(qs)):
        for j in range(i + 1, len(qs)):
            c = lcs(qs[i][1], qs[j][1])
            if len(c) >= a.min_lcs:
                pairs.append((line_of(qs[i][0]), line_of(qs[j][0]), c))
    if pairs:
        print(f"  重述对（同一段文字被说两遍，LCS≥{a.min_lcs}）：{len(pairs)} 处")
        for l1, l2, c in pairs[:10]:
            print(f"   · L{l1} ↔ L{l2}　「{c}」")
    else:
        print(f"  重述对：0（无 ≥{a.min_lcs} 字的重复句）")
    print("  事实词复现：", end="")
    print("　".join(f"{w}×{text.count(w)}" for w in FACT_WORDS if text.count(w) >= 3))
    # 一句结论，供人直接抄进质检报告
    dens = len(pairs) / max(1, len(qs))
    print(f"  判读：重述密度 {dens:.2f}（每 {1/dens:.1f} 条对话有 1 处重述）" if pairs
          else "  判读：未检出对话重述")
    return 0


if __name__ == "__main__":
    sys.exit(main())
