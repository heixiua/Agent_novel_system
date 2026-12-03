#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""memory_verify.py —— 生成后"重复/矛盾"代码校验（纯代码，不调 AI）。

设计铁律（出资人反复强调，与 memory_guard 是同一个闭环的上下半环）：
  不能靠 AI 自觉。所以写完一章，用代码确定性地比对：
    - 新章有没有把"已发生的事实"当成新事件原样复述（重复）
    - 状态基线里的关键专名/数值有没有被改口（矛盾线索，交人工确认）
  输出是可复核的证据清单（哪句、和哪条已发生事实重合多少），不是"AI 觉得没问题"。

与现有工具的区别：
  - pipeline_clean.overlap 是**段间** 3-gram（防相邻段重复）
  - 本工具是**章间事实级**：新章 vs 之前所有已发生事实账（防把旧事当新事再写一遍）

用法：
  python memory_verify.py --book 我在南梁写死法 --chapter 2
  python memory_verify.py --book 我在南梁写死法 --chapter 2 --json
  python memory_verify.py --book 我在南梁写死法 --chapter 2 --threshold 0.5
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"

HAN = re.compile(r"[\u4e00-\u9fff]")


def norm(s: str) -> str:
    """归一化：去行号标注(L3)、去标点空白，只留汉字数字，供 3-gram 比对。"""
    s = re.sub(r"[（(]?L\d+[)）]?", "", s)      # 去 (L120-128)
    s = re.sub(r"[^\u4e00-\u9fff0-9]", "", s)
    return s


def grams(s: str, n=3):
    s = norm(s)
    return {s[i:i+n] for i in range(len(s)-n+1)}


def overlap(a: str, b: str, n=3) -> float:
    ga, gb = grams(a, n), grams(b, n)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


def sentences(text: str):
    # 按句末标点切，保留原文用于展示
    return [s.strip() for s in re.split(r"(?<=[。！？!?])", text) if s.strip()]


def find_chapter(bd: pathlib.Path, n: int) -> pathlib.Path | None:
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md", f"第{n:02d}章_新稿.md", f"第{n:02d}章.md"):
        p = bd / "chapters" / name
        if p.is_file():
            return p
    return None


def build(book: str, chapter: int, threshold=0.5, max_facts=40) -> dict:
    bd = BOOKS / book
    # 关键：基准取"本章之前"的已发生事实（chapter-1），不能取本章自己的——
    # 否则第N章复述第N章的事会被误判为重复。查的是"新章有没有把旧事当新事重写"。
    from memory_guard import build as mg_build
    guard = mg_build(book, max(1, chapter - 1), max_items=max_facts)
    facts = guard["no_repeat"]

    ch = find_chapter(bd, chapter)
    if not ch:
        return {"book": book, "chapter": chapter, "error": "找不到本章正文", "facts": facts,
                "repeats": [], "alerts": [], "checked": 0}
    text = ch.read_text(encoding="utf-8")
    sents = sentences(text)

    # ① 重复：新章每句 vs 每条已发生事实，取最高重合
    repeats = []
    near = []  # 边缘命中：概括句 vs 正文措辞天然不同，重合 0.3~阈值 的也列出来给人看
    for si, sent in enumerate(sents):
        if len(norm(sent)) < 8:
            continue
        best = (0.0, None)
        for f in facts:
            ov = overlap(sent, f["fact"])
            if ov > best[0]:
                best = (ov, f)
        if best[0] >= threshold:
            repeats.append({
                "sent_no": si, "text": sent[:90],
                "overlap": round(best[0], 2),
                "matches_fact": best[1]["fact"][:90],
                "who": best[1]["who"],
            })
        elif best[0] >= 0.30:
            near.append({
                "sent_no": si, "text": sent[:90],
                "overlap": round(best[0], 2),
                "matches_fact": best[1]["fact"][:90],
                "who": best[1]["who"],
            })
    repeats.sort(key=lambda x: -x["overlap"])
    near.sort(key=lambda x: -x["overlap"])

    # ② 矛盾线索：状态基线里的关键专名（在已发生事实/基线里出现的人名、特定物名）
    #    检查新章是否出现"身份倒退"关键词（如已说案销却仍在押、已故人物却在场说话）
    alerts = []
    for b in guard["baseline"]:
        cond = b.get("condition") or ""
        ident = b.get("identity") or ""
        # 已故人物却在本章有发言动作
        if "已故" in cond and re.search(re.escape(b["who"]) + r".{0,12}(说|道|笑道|问道)", text):
            alerts.append(f"{b['who']}：状态基线=已故，但本章有其发言（需人工核对是否回忆/幻觉）")
        # 已销案却仍押在狱
        if "案已销" in cond and ("押在" in text or "廊柱" in text):
            alerts.append(f"{b['who']}：基线=案已销，本章仍出现押/廊柱（需人工核对时间线）")
    # 数值硬伤：已发生事实里带明确数字的句子，数字在新章是否自相矛盾（简单共现提示）
    return {
        "book": book, "chapter": chapter, "file": ch.name,
        "threshold": threshold, "checked_sentences": len(sents), "facts": len(facts),
        "repeats": repeats, "near": near[:12], "alerts": alerts,
        "verdict": "疑似重复" if repeats else ("需人工核对" if alerts else ("有边缘重合(看near)" if near else "未发现明显重复/矛盾")),
    }


def to_markdown(res: dict) -> str:
    L = []
    L.append(f"【生成后代码校验 · 《{res['book']}》第{res['chapter']}章】")
    L.append(f"比对 {res.get('checked_sentences','?')} 句 × {res.get('facts','?')} 条已发生事实｜判定：{res.get('verdict','?')}\n")
    if res.get("repeats"):
        L.append(f"■ 疑似把已发生事实当新事件复述（{len(res['repeats'])} 处，3-gram 重合≥{res['threshold']}）：")
        for r in res["repeats"][:10]:
            L.append(f"  - [{r['who']}] 重合{r['overlap']}：{r['text']}")
            L.append(f"      ↔ 已发生：{r['matches_fact']}")
        L.append("")
    if res.get("alerts"):
        L.append("■ 矛盾线索（代码标出，人工定夺）：")
        for a in res["alerts"]:
            L.append(f"  - {a}")
        L.append("")
    if res.get("near"):
        L.append(f"■ 边缘重合（0.3~{res['threshold']}，概括句措辞不同所致，列出来供你扫一眼）：")
        for r in res["near"][:8]:
            L.append(f"  - [{r['who']}] {r['overlap']}：{r['text']}")
        L.append("")
    if not res.get("repeats") and not res.get("alerts"):
        L.append("✓ 未发现明显的章间事实重复或状态矛盾（边缘重合见上，是否算重复由人定）。")
    L.append("\n（代码只标证据，不自动改正文。判据绿≠好文章，仍需人抽读。）")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--threshold", type=float, default=0.45)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--inject", action="store_true")
    a = ap.parse_args()

    res = build(a.book, a.chapter, a.threshold)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(to_markdown(res))


if __name__ == "__main__":
    main()
