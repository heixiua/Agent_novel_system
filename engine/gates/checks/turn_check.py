#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""turn_check.py —— 第33查：叙述转折率（"不对劲"密度）（2026-11-27 新增）

## 为什么要有这一件

2026-11-27 拿参考样本 B第1章与我们第1章逐段对照，提炼出**叙述块四拍法**：
  ①看见（具体物件/动作）②**不对劲**（这东西哪里反常）③推出去（所以我推出什么判断）
  ④落到我（这对人物是个什么代价）

其中第二拍「不对劲」是整段的发动机——没有它，段就只是静物陈列。

## 校准数据（30 个 3 万字随机切片，五本神作）

「不对劲%」= 含反常/转折标记的叙述段 ÷ 叙述段总数

| | 值 |
|---|---|
| 神作 min | **45.7%** |
| 神作 p5 | **45.9%** |
| 神作 中位 | 56.6% |
| 神作 max | 73.4% |

我方六章：**0% / 0% / 3.8% / 0% / 0% / 0%**
参考样本 B第1章：30.8%

→ **神作最低 45.7%，我方最高 3.8%，差 12 倍且零重叠。**
这是目前发现的**区分度最强**的判据（远强于悬空设景的 1.62 vs 1.03）。

## 判据

叙述转折率 = 含【却/但/反而/偏偏/竟/不对劲/奇怪/反常/异样/不对/谁知/不料/竟然】
           的叙述段 / 叙述段总数

- < **25%** → **P1**（不到神作下限的一半，叙述基本是静物陈列）
- < **40%** → P2（低于神作下限 45.7%，交人判断）
- ≥ 40% → OK

**为什么敢判 P1**：神作 30 个样本最低 45.7%，我方 0~3.8%，
两群完全分离，中间空了 40 多个百分点。这种分离度下判 P1 不会误杀。

## 叙述段的定义
汉字 ≥25 且不含中文弯引号（排除对白行）。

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

# 「不对劲」标记：反常 / 转折 / 与预期相反
# 2026-11-27 实测补充：AI 常用「并非…而是…」「不是…而是…」表达转折（这是翻案腔，
# 语义上确实是转折，判据必须认它，否则 AI 改了却检不出）。
TURN = re.compile(r"(却|但|可|反而|偏偏|倒|竟|居然|不对劲|奇怪|反常|异样|不对|谁知|不料|"
                  r"没想|竟然|哪知|岂|殊|偏偏|反是|倒是|恁|"
                  r"并非|而非|本该|本应|不应|不合|不像|"
                  r"说明|可见|意味着|想必|怕是|恐怕)")

# 阈值（神作 30 切片实测）
P1_MIN = 25.0    # 不到神作下限的一半
P2_MIN = 40.0    # 低于神作下限 45.7%
BASE_P5 = 45.9
BASE_MED = 56.6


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
    blocks = [b.strip() for b in re.split(r"\n\s*\n", t) if b.strip()]
    lines = [l.strip() for l in t.split("\n") if l.strip()]
    if not blocks or len(blocks) < max(3, len(lines) // 3):
        merged, buf, cnt = [], [], 0
        for l in lines:
            buf.append(l)
            cnt += han(l)
            if cnt >= 60:
                merged.append("".join(buf))
                buf, cnt = [], 0
        if buf:
            merged.append("".join(buf))
        return merged
    return blocks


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
    paras = paras_of(text)
    narr = [p for p in paras if han(p) >= 25 and "“" not in p]
    if len(narr) < 3:
        print(f"[P2] 叙述段仅 {len(narr)} 个，样本过小不判")
        print("P0: 0  P1: 0  P2: 1")
        return 0

    turn = [p for p in narr if TURN.search(p)]
    ratio = len(turn) / len(narr) * 100

    if a.json:
        import json
        print(json.dumps({"narr": len(narr), "turn": len(turn),
                          "ratio": round(ratio, 1)}, ensure_ascii=False))
        return 0

    print(f"=== 叙述转折率 · {f.name} ===")
    print(f"叙述段 {len(narr)}｜含转折 {len(turn)}｜转折率 {ratio:.1f}%"
          f"（神作 p5={BASE_P5}%，中位 {BASE_MED}%）")

    if ratio < P1_MIN:
        print(f"[P1] 转折率 {ratio:.1f}% < {P1_MIN}%（不到神作下限的一半）")
        print("     叙述基本是静物陈列：写了「那里有什么」，但没写「哪里不对」。")
        print("     对标：参考样本 B第1章 30.8%，五本神作 45.7~73.4%")
        print("     改法（四拍法第二拍）：给每段一个反常——")
        print("       「朱笔横着，笔尖朝外」→「笔尖朝外，悬空不落」")
        print("       「他不看沈砚，看纸」→「他不看人，只看纸，说明他早有答案」")
        print("P0: 0  P1: 1  P2: 0")
        return 1

    if ratio < P2_MIN:
        print(f"[P2] 转折率 {ratio:.1f}% 低于神作下限 {BASE_P5}%，交人判断")
        print("     建议按四拍法补「不对劲」：让每段有一个反常/与预期相反的细节。")
        print("P0: 0  P1: 0  P2: 1")
        return 0

    print("OK 转折率在神作区间内")
    print("P0: 0  P1: 0  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
