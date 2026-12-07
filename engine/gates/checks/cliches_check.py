#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cliches_check.py —— 第35查：认知动词与陈词滥用（2026-11-27 新增）

## 为什么要有这一件

`ai_tone_check.py` 只查 8 条**结构性**规则（翻案腔/破折号/提示语冒号/序数词…），
**不查词汇层面的 AI 腔**。

2026-11-27 用改好的 writer.md 实测写作，产出里有：
> 「沈砚盯着那支朱笔，**眼神空洞**。**他想起**早晨在狱中听见的更夫敲梆声。」
> 「吴掌柜身子一僵，**汗珠顺着鬓角滚下来**」「**喉结滚动了一下**」

跑 ai_tone_check → **P0=0 P1=0，全过**。**守卫静默失效。**

## 实测基准（12 万字随机切片 × 五本神作）

| 对象 | 认知动词/万字 | 陈词/万字 |
|---|---|---|
| 冒姓琅琊 | **0.00** | 0.85 |
| 剑来 | 0.29 | 0.00 |
| 绍宋 | 0.10 | 0.00 |
| 那年那蝉 | 0.57 | 0.19 |
| 雪中悍刀行 | 0.48 | 0.48 |
| 参考样本 B | **0.00** | **0.00** |
| **writer 新规程实测产出** | **22.94** | **45.87** |

→ 神作上限 0.57，我们实测产出 22.94，**差 40 倍**；陈词差 54 倍。
分离度极高，可放心判。

## 判据

**认知动词**（规程明令禁止但无判据）：
`他/她/人名 + (0~3字) + 想起|明白|意识到|发现|注意到|感觉到|察觉到|恍然`
- > **2.0 /万字** → P1
- > **1.0 /万字** → P2

**陈词**（公式化身体反应）：
`眼神空洞|眼神复杂|眼神深邃|眼神闪烁|喉结滚动|喉结上下|嘴角勾起|嘴角上扬|
 瞳孔骤缩|瞳孔收缩|倒吸一口凉气|心头一凛|心中一沉|后背发凉|冷汗直流`
- > **3.0 /万字** → P1
- > **1.5 /万字** → P2

（阈值取神作上限的 2~3 倍，保证不误杀；神作实测最高仅 0.85/万字）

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

# 认知动词：主语 + 最多3字 + 认知动词
COG = re.compile(
    r"(他|她|沈砚|顾阿绫|吴掌柜|裴县令|徐昭)[^，。！？；、]{0,3}"
    r"(想起|明白|意识到|发现|注意到|感觉到|察觉到|恍然|醒悟|省悟)"
)
# 公式化身体反应（陈词）
CLICHE = re.compile(
    r"(眼神(?:空洞|复杂|深邃|闪烁|涣散)|喉结(?:滚动|上下|动了动)|嘴角(?:勾起|上扬|一勾)|"
     r"瞳孔(?:骤缩|收缩|一缩)|倒吸一口凉气|心头一凛|心中一沉|后背发凉|冷汗直流|"
     r"汗珠顺着[^，。]{0,8}滚下|冷汗涔涔|如遭雷击|像被[^，。]{0,6}击中)"
)

P1_COG, P2_COG = 2.0, 1.0
P1_CLI, P2_CLI = 3.0, 1.5
BASE_COG, BASE_CLI = 0.57, 0.85     # 神作上限


def han(s): return len(HAN.findall(s))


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

    text = f.read_text(encoding="utf-8", errors="replace")
    H = han(text)
    if H < 200:
        print(f"[P2] 正文仅 {H} 汉字，样本过小不判")
        print("P0: 0  P1: 0  P2: 0")
        return 0

    cogs = COG.findall(text)
    clis = CLICHE.findall(text)
    cog_pk = len(cogs) / H * 10000
    cli_pk = len(clis) / H * 10000

    # 2026-11-27 实测修正：短章用密度判会被小样本放大。
    # 970 字的短章里出现 1 处认知动词 = 10.31/万字，直接爆表；
    # 但那只是一处，人读起来并不明显。
    # → 加绝对数下限：正文 <2000 汉字时，某类出现 ≤2 处不判（只提示）。
    short = H < 2000
    cog_free = short and len(cogs) <= 2
    cli_free = short and len(clis) <= 2

    print(f"=== 认知动词与陈词 · {f.name} ===")
    print(f"汉字 {H}｜认知动词 {len(cogs)}（{cog_pk:.2f}/万字，神作上限 {BASE_COG}）"
          f"｜陈词 {len(clis)}（{cli_pk:.2f}/万字，神作上限 {BASE_CLI}）")
    if short:
        print(f"  （短章 {H} 字：密度会被小样本放大，各类 ≤2 处只提示不判）")

    p1 = p2 = False
    if cog_pk > P1_COG and not cog_free:
        print(f"[P1] 认知动词 {cog_pk:.2f}/万字 > {P1_COG}（神作上限 {BASE_COG}）")
        for m in COG.finditer(text):
            print(f"     …{text[max(0,m.start()-12):m.end()+12]}…")
        p1 = True
    elif cog_pk > P2_COG:
        if cog_free:
            print(f"[提示] 认知动词 {len(cogs)} 处（密度 {cog_pk:.2f}/万字，短章不判）")
            for m in COG.finditer(text):
                print(f"     …{text[max(0,m.start()-12):m.end()+12]}…")
        else:
            print(f"[P2] 认知动词 {cog_pk:.2f}/万字 > {P2_COG}，偏多")
            p2 = True

    if cli_pk > P1_CLI and not cli_free:
        print(f"[P1] 陈词 {cli_pk:.2f}/万字 > {P1_CLI}（神作上限 {BASE_CLI}）")
        for m in list(CLICHE.finditer(text))[:6]:
            print(f"     …{text[max(0,m.start()-12):m.end()+12]}…")
        p1 = True
    elif cli_pk > P2_CLI:
        if cli_free:
            print(f"[提示] 陈词 {len(clis)} 处（密度 {cli_pk:.2f}/万字，短章不判）")
            for m in list(CLICHE.finditer(text))[:6]:
                print(f"     …{text[max(0,m.start()-12):m.end()+12]}…")
        else:
            print(f"[P2] 陈词 {cli_pk:.2f}/万字 > {P2_CLI}，偏多")
            p2 = True

    if p1:
        print("     改法：认知动词外化为动作（\"他想起更夫敲梆\"→\"梆声还在耳膜里\"）；")
        print("           陈词换成具体生理细节（\"眼神空洞\"→\"他的眼没跟着笔动\"）")
        print("P0: 0  P1: 1  P2: 0")
        return 1
    if p2:
        print("P0: 0  P1: 0  P2: 1")
        return 0
    print("OK 在神作区间内")
    print("P0: 0  P1: 0  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
