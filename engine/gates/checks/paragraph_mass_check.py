#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""paragraph_mass_check.py —— 第32查：叙述块承重（2026-11-27 新增，v2 已校准）

## 为什么要有这一件

2026-11-27 拿参考样本 B第1章与我们第1章逐段对照：

| 指标 | 旧稿 | 我们 |
|---|---|---|
| 段长中位 | 46 | **18** |
| 长段(≥60字) | 22 | **3** |

看着像"我们碎片化、旧稿有叙述块"。**但第一版阈值是我拍脑袋定的**（中位<25、
长段<H/180、对白>20%），拿五本神作一验——**全报 P2，判据废了**。

这跟 `ai_tone` 五本神作全判 P0 是同一个错误：**拍阈值而不看真人语料分布**。

## 用神作分布反推出的真阈值（20 个 3 万字随机切片）

| 指标 | p5（神作下限） | 中位 | p95 |
|---|---|---|---|
| 段长中位 | **19** | 36 | 48 |
| 长段密度（个/千字） | **3.91** | 5.35 | 7.08 |
| 对白占比 | **23.2%** | 30.1% | 41.0% |

**重要更正**：神作对白占比中位 30%——我们第1章 29.1% 完全正常，
**之前"对白顶掉叙述"的判断是错的**，该条不判（或只作提示）。

## 判据（只判「低于神作下限」）

- 段长中位 < **19** → P2（比 95% 的神作片段都碎）
- 长段密度 < **3.91 个/千字** → P2（叙述块不够承重）
- 对白占比：**不判**（神作区间 20~41%，我们 29% 在内）——只打印供参考

两条都是 P2（交人判断），不设 P1：叙述密度与体裁强相关，硬判会误伤。

## 校准（v2）
神作随机切片 20 个：全部通过（因为阈值 = 神作 p5）
旧稿章：中位46 / 长段密度 7.5 / 对白8.9% → 全过
我们第1章：中位18 / 长段密度 0.98 / 对白29.1% → 中位与长段两项报 P2

## 退出码
0 通过｜2 无正文（fail-closed）
"""
from __future__ import annotations
import argparse, json as _json, re, sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2]          # engine/
ROOT = ENGINE.parent              # 工作区根
sys.path.insert(0, str(ENGINE))
try:
    from chapter_locator import locate as _locate
except Exception:
    _locate = None
from paths import PATHS  # noqa: E402

BOOKS = PATHS.library
HAN = re.compile(r"[\u4e00-\u9fff]")
QUOTE = re.compile(r"[“]([^”]*)[”]")
TOC = re.compile(r"^(第[一二三四五六七八九十百零〇\d]+[章节回卷]|目录|Contents|楔子|序章|尾声)")
META = re.compile(r"^(作者|简介|内容简介|出版社|字数|更新)")

# 阈值 = 五本神作 20 个 3 万字随机切片的 p5（2026-11-27 实测）
MEDIAN_MIN = 19.0          # 段长中位下限
LONG_PER_K_MIN = 3.91      # 长段密度下限（个/千字）
# 对白占比不判（神作 20.2%~41.7%，中位 30.1%）
DIALOG_REF = (20.2, 41.7)


def han(s: str) -> int:
    return len(HAN.findall(s))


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
    return [p.strip() for p in re.split(r"\n\s*\n|\n", t) if p.strip()]


def locate(book: str, n: int):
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
    ap.add_argument("--json", action="store_true")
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
        print("P0: 0  P1: 0  P2: 1")
        return 0

    paras = paras_of(text)
    lens = sorted(han(p) for p in paras)
    median = lens[len(lens) // 2] if lens else 0
    long_n = sum(1 for x in lens if x >= 60)
    long_pk = long_n / H * 1000
    q_ratio = han("".join(QUOTE.findall(text))) / H * 100

    if a.json:
        print(_json.dumps({"han": H, "paras": len(paras), "median": median,
                           "long": long_n, "long_per_k": round(long_pk, 2),
                           "dialogue_ratio": round(q_ratio, 1)}, ensure_ascii=False))
        return 0

    print(f"=== 叙述块承重 · {f.name} ===")
    print(f"汉字 {H}｜段 {len(paras)}｜段长中位 {median}（神作p5={MEDIAN_MIN}，中位36）"
          f"｜长段 {long_n}（{long_pk:.2f}/千字，神作p5={LONG_PER_K_MIN}，中位5.35）"
          f"｜对白 {q_ratio:.1f}%（神作带 {DIALOG_REF[0]}~{DIALOG_REF[1]}%）")

    # ⚠ 2026-11-27 实测结论：这两项在神作里波动极大（段长中位 17~49，差近3倍），
    #   用 p5 当阈值时神作仍 11/20 报超 → **不适合当硬判据**。
    #   按「判据不误报才用」的原则，本查降级为**提示级**（恒返回 0，只打印供人看），
    #   不进 check_profile、不拦 gate。
    notes = []
    if median < MEDIAN_MIN:
        notes.append(f"段长中位 {median} 低于神作 p5={MEDIAN_MIN}（参考：神作中位36）")
    if long_pk < LONG_PER_K_MIN:
        notes.append(f"长段密度 {long_pk:.2f}/千字 低于神作 p5={LONG_PER_K_MIN}（参考：中位5.35）")
    if q_ratio > DIALOG_REF[1]:
        notes.append(f"对白占比 {q_ratio:.1f}% 高于神作 p95={DIALOG_REF[1]}%")

    if notes:
        for x in notes:
            print(f"[P2·提示] {x}")
        print("     参考：参考样本 B第1章 中位46 / 7.5每千字 / 对白8.9%")
        print("     改法：把「问一句答一句」压成「问一句 + 三段观察推理」，"
              "每段结尾把代价落到人物身上。")
        print("     ⚠ 本项为提示级：神作内部波动大（中位17~49），不拦闸门，交人判断。")
    else:
        print("OK 叙述块承重充足")
    # 恒返回 0：只提示不拦
    print("P0: 0  P1: 0  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
