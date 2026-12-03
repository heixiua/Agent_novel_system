#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从本书定稿抽取真实散文样本 → bible/style_samples.md。
对标 Sudowrite：注入真实段落，不是"冷硬简洁"这类形容词。可重复运行，人工可删改。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parent
BOOK = ENGINE.parent / "02_书库" / "我在南梁写死法"
ARC = BOOK / "chapters" / "定稿归档"
OUT = BOOK / "bible" / "style_samples.md"
AI_WORDS = ["感到一阵", "心中涌起", "眼里闪过", "不由得", "仿佛", "嘴角勾起", "深深地", "一丝"]
OBJECTS = ["纸", "笔", "砚", "墨", "袖", "砖", "灯", "茶", "门", "手", "钱", "账", "绳", "刀", "布", "窗", "案", "炭", "灰"]


def sentences(s):
    return [x.strip() for x in re.split(r"[。！？]", s) if x.strip()]


def score_para(p):
    if any(w in p for w in AI_WORDS) or not (30 <= len(p) <= 150):
        return -1
    n = sum(p.count(c) for c in OBJECTS)
    ss = sentences(p)
    short = sum(1 for s in ss if len(s) < 12)
    lens = [len(s) for s in ss]
    variety = (max(lens) - min(lens)) if len(lens) >= 2 else 0
    return n * 2 + short + min(variety // 5, 4)


def main():
    if not ARC.is_dir():
        print(f"无定稿目录 {ARC}")
        return 2
    cands = []
    for f in sorted(ARC.glob("第*章*.md")):
        for para in f.read_text(encoding="utf-8").splitlines():
            p = para.strip()
            if p.startswith("#") or p == "---":
                continue
            sc = score_para(p)
            if sc >= 4:
                cands.append((sc, f.stem, p))
    cands.sort(reverse=True, key=lambda x: x[0])
    seen = set()
    picked = []
    for sc, chap, p in cands:
        if p[:20] in seen:
            continue
        seen.add(p[:20])
        picked.append((sc, chap, p))
        if len(picked) >= 15:
            break
    out = ["# 声纹样本 · 真实散文（照句子学，不是照形容词学）", "",
           "> 由 style_samples.py 从定稿自动抽取。写作时注入 2-3 段作句长/节奏锚点。",
           "> 人工可删改：留下真正代表本书手感的，删掉不满意的。", ""]
    for i, (sc, chap, p) in enumerate(picked, 1):
        lens = [len(s) for s in sentences(p)]
        out += [f"## sample_{i:02d} · {chap}（分{sc}）", "", p, "",
                f"> 句长：{lens}｜短句 {sum(1 for x in lens if x<12)}/{len(lens)}", ""]
    if not picked:
        out.append("（未抽到候选，请人工从定稿挑 5-10 段）")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(out), encoding="utf-8")
    print(f"已写 {len(picked)} 段 → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
