# -*- coding: utf-8 -*-
"""
章节重复度检查：抓「同一套骨架换个人名再写一遍」。

为什么需要它
------------
第 1、2 章实报：开头/结尾套式、整句复用、8-gram 复用率 14.9%，
但 `ai_tone_check`（查腔调）、`style_consistency_check`（查黑名单）、
`world_check`（查设定）**没有一条能发现**——它们都只看单章内部，
没有任何工具做跨章比对。于是作家把上章骨架搬过来，全链路绿灯。

规则
----
P0 ending_template   结尾段与任一前章结尾段 LCS>=10 字 且 覆盖>=40%
                      （40% 而非 60%：结尾段只有 30-60 字，套式通常是
                       「同前缀 + 换一个短语 + 同尾句」，公共部分约一半）
P0 sentence_reuse    整句 >=12 中文字，与任一前章完全相同
P1 ngram_reuse       与前一章 10-gram 复用率 >= 8%
P1 ending_echo       结尾最后一句与任一前章结尾 4-gram 覆盖 >=35%（弱版套式）

用法
----
    python 01_代码/tool_scripts/chapter_dup_check.py check --book "书名" --chapter 2
    python 01_代码/tool_scripts/chapter_dup_check.py book  --book "书名"
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

NGRAM_N = 10
NGRAM_P1 = 0.08
ENDING_LCS_MIN = 10
ENDING_LCS_RATIO = 0.40
ENDING_ECHO_RATIO = 0.35
SENT_MIN = 12


def _norm(s: str) -> str:
    return re.sub(r"[^\u4e00-\u9fff]", "", s)


def _body(text: str) -> str:
    lines = [l.strip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l and not l.startswith("#"))


def _sentences(text: str) -> List[str]:
    out = []
    for para in _body(text).split("\n"):
        for s in re.split(r"[。！？；]", para):
            s = _norm(s)
            if len(s) >= SENT_MIN:
                out.append(s)
    return out


def _last_para(text: str) -> str:
    """结尾段归一化。只取最后一句会漏判——
    「他不知道…替别人开始记账了。而账，迟早要有人认。」
    与「他不知道…替别人认了一笔…。而账，迟早要有人认。」
    同形的是前一句，末句只有 9 字，单句比对抓不到。"""
    body = _body(text)
    for para in reversed(body.split("\n")):
        x = _norm(para)
        if x:
            return x[-60:]
    return ""


def _ngrams(text: str, n: int = NGRAM_N) -> set:
    x = _norm(_body(text))
    return {x[i:i + n] for i in range(max(0, len(x) - n + 1))}


def _lcs(a: str, b: str) -> int:
    """最长公共子串长度（中文句子 100 字内，DP 足够）。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _grams_cover(a: str, b: str, n: int = 4) -> float:
    """a 的 n-gram 有多大比例出现在 b 中。"""
    if len(a) < n:
        return 0.0
    ga = {a[i:i + n] for i in range(len(a) - n + 1)}
    gb = {b[i:i + n] for i in range(len(b) - n + 1)}
    if not ga:
        return 0.0
    return len(ga & gb) / len(ga)


def check_chapter(book: str, chapter: int, text: Optional[str] = None,
                  lookback: int = 3) -> Dict[str, Any]:
    """把第 chapter 章与前 lookback 章逐项比对。只看本地文件。"""
    import book_context as bc

    if not text or not text.strip():
        fmap = _chapter_files(book)
        p = fmap.get(chapter)
        if p is None:
            # 2026-11-25 修：原 return 缺 p0_count/p1_count，_main 读键直接 KeyError 崩，
            # gate 里表现为 BLOCK + 崩溃噪声（无稿空跑时连崩）。补齐键并显式 ok=False。
            return {"ok": False, "error": f"找不到第{chapter:02d}章正文",
                    "book": book, "chapter": chapter,
                    "compared_with": [], "p0_count": 0, "p1_count": 0, "issues": []}
        text = p.read_text(encoding="utf-8")

    prevs: List[Tuple[int, str]] = []
    fmap_all = _chapter_files(book)
    for n in range(max(1, chapter - lookback), chapter):
        p = fmap_all.get(n)
        if p is not None:
            prevs.append((n, p.read_text(encoding="utf-8")))

    if not prevs:
        return {"ok": True, "book": book, "chapter": chapter,
                "compared_with": [], "p0_count": 0, "p1_count": 0,
                "issues": [], "note": "首章，无可比对象"}

    issues: List[Dict[str, Any]] = []

    my_sents = set(_sentences(text))
    my_last = _last_para(text)
    my_grams = _ngrams(text)

    for n, ptxt in prevs:
        # ── P0 整句复用 ──
        reused = sorted(my_sents & set(_sentences(ptxt)))
        if reused:
            issues.append({
                "level": "P0", "cat": "dup.sentence_reuse",
                "detail": (f"与第{n}章整句相同 {len(reused)} 句："
                           + "／".join(s[:18] for s in reused[:3])),
            })

        # ── P0 结尾套式 ──
        p_last = _last_para(ptxt)
        if my_last and p_last:
            l = _lcs(my_last, p_last)
            ratio = l / max(1, len(my_last))
            if l >= ENDING_LCS_MIN and ratio >= ENDING_LCS_RATIO:
                issues.append({
                    "level": "P0", "cat": "dup.ending_template",
                    "detail": (f"结尾与第{n}章同套式（公共 {l} 字 / 覆盖 {ratio*100:.0f}%）："
                               f"『{my_last[-40:]}』"),
                })
            elif _grams_cover(my_last, p_last) >= ENDING_ECHO_RATIO:
                issues.append({
                    "level": "P1", "cat": "dup.ending_echo",
                    "detail": f"结尾与第{n}章有回声（4-gram 覆盖 "
                              f"{_grams_cover(my_last, p_last)*100:.0f}%）：『{my_last[-40:]}』",
                })

        # ── P1 n-gram 复用率 ──
        pg = _ngrams(ptxt)
        if my_grams and pg:
            rate = len(my_grams & pg) / len(my_grams)
            if rate >= NGRAM_P1:
                issues.append({
                    "level": "P1", "cat": "dup.ngram_reuse",
                    "detail": (f"与第{n}章 {NGRAM_N}-gram 复用率 {rate*100:.1f}%"
                               f"（阈值 {NGRAM_P1*100:.0f}%），骨架疑似照搬"),
                })

    p0 = [i for i in issues if i["level"] == "P0"]
    return {
        "ok": True,
        "book": book,
        "chapter": chapter,
        "compared_with": [n for n, _ in prevs],
        "p0_count": len(p0),
        "p1_count": len([i for i in issues if i["level"] == "P1"]),
        "issues": issues,
        "note": "跨章骨架比对；查不出「像不像同一本书」，只查有没有搬上一章的壳。",
    }


def prev_facts(text: str, top_sents: int = 3) -> Dict[str, Any]:
    """从上一章正文抽出「事实」，供下一章承接用。

    只返回事实与「禁止复用」清单，**不返回可供模仿的散文**。
    这是修复「作家照着上章范文复写」的关键：给他约束，不给他范文。
    """
    body = _body(text)
    paras = [p for p in body.split("\n") if _norm(p)]

    # 结尾段（最后一段非空）
    last_para = _norm(paras[-1]) if paras else ""

    # 最高信息量的句子：取最长的几句，作为「本章已用过的句子」清单
    sents = _sentences(text)
    sents_sorted = sorted(set(sents), key=len, reverse=True)[:top_sents]

    # 结尾段里可复用的「终止符」（最容易被照抄的那一小截）
    tail = last_para[-12:] if len(last_para) >= 12 else last_para

    return {
        "ending_tail": tail,
        "ending_para": last_para[-60:],
        "longest_sentences": sents_sorted,
        "chars": len(_norm(body)),
    }


def _chapter_files(book: str):
    """列出该书所有章节文件（章号→路径）。
    定稿后顶层工作稿会被删（共识 v1.2），故顶层无则回退 定稿归档/。
    兼容 第NN章.md 与 第NN章_最终定稿.md 两种命名；排除 发布包 / .bak。
    """
    import book_context as bc

    out: Dict[int, Path] = {}
    for d in (bc.chapters_dir(book), bc.archive_dir(book)):
        try:
            if not d.is_dir():
                continue
        except Exception:
            continue
        for p in sorted(d.glob("第*章*.md")):
            if "发布包" in p.name or p.suffix != ".md":
                continue
            m = re.match(r"第(\d+)章", p.stem)
            if m:
                n = int(m.group(1))
                # 顶层优先（工作稿最新）；已有则不覆盖
                out.setdefault(n, p)
    return out


def check_book(book: str) -> Dict[str, Any]:
    import book_context as bc

    files = _chapter_files(book)
    nums = sorted(files.keys())
    rows = []
    for n in nums:
        r = check_chapter(book, n, lookback=2)
        if r.get("p0_count") or r.get("p1_count"):
            rows.append({"chapter": n, "p0": r["p0_count"], "p1": r["p1_count"],
                         "issues": r["issues"]})
    return {"ok": True, "book": book, "chapters": nums,
            "problem_chapters": rows,
            "p0_total": sum(r["p0"] for r in rows),
            "p1_total": sum(r["p1"] for r in rows)}


def _main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "book"])
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, default=0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    import json
    if a.cmd == "check":
        if a.chapter <= 0:
            print("--chapter 必填")
            return 2
        r = check_chapter(a.book, a.chapter)
    else:
        r = check_book(a.book)

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        if a.cmd == "check":
            print(f"第{a.chapter}章 P0={r['p0_count']} P1={r['p1_count']} "
                  f"（对比 {r.get('compared_with')}）")
            for i in r.get("issues", []):
                print(f"  [{i['level']}] {i['cat']}: {i['detail']}")
        else:
            print(f"{a.book}: 共 {len(r['chapters'])} 章，"
                  f"P0={r['p0_total']} P1={r['p1_total']}")
            for row in r["problem_chapters"]:
                print(f"  第{row['chapter']}章 P0={row['p0']} P1={row['p1']}")
                for i in row["issues"]:
                    print(f"    [{i['level']}] {i['cat']}: {i['detail']}")
    # 原写法 `r.get("p0_count") or r.get("p0_total")` 有坑：p0_count 为 0 时
    # `0 or None` 取到 None，`None == 0` 为假 → 明明零问题也返回 1。
    p0 = r.get("p0_count")
    if p0 is None:
        p0 = r.get("p0_total") or 0
    return 0 if p0 == 0 else 1


if __name__ == "__main__":
    sys.exit(_main())
