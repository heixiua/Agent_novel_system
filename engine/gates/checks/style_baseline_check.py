#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""style_baseline_check.py —— 第31查：文风特征 vs 真人基准带（2026-11-27 新增）

## 为什么要有这一件

出资人反复说第1章「电报体」「结尾落在影子上不落决定」，但我们的判据一直没有
「多少算超标」的参照——`ai_tone` 的阈值是拍脑袋定的，所以五本公认神作全被判 P0
（见执行记录 10.1）。这是「指标被单向优化」的典型。

2026-11-27 侦察旧稿写作的「文风特征检查」发现它的做法：
**统计真人语料的密度分布，给出基准区间，再拿目标章比超标倍数。**
实测它在 3063 字章节上给的是：
  1-2 字独词句 4 处（18.4/万字，真人带 0.1~2.1）
  悬空设景段  9 段（41.4/万字，真人带 3~18，且真人只用在章首/换场）

我们照这个形态，用**自己的五本对标语料**统计基准带（更贴合本书范式）：
  见 workbench/tools/style_baseline.py，结果存 workbench/_style_baseline.json
  全本 1094 万汉字实测：
    1-2字独词句   1.42 ~ 11.07 /万字（中位 1.59）
    悬空设景短段  13.56 ~ 28.29 /万字（中位 14.77）

## 判据（本文件只判「悬空设景短段」）

⚠ 只判这一条，原因：把「1-2字独词句」修好引号切分后，神作与我方**都归零**，
说明我们没复现到旧稿那条规则的判断条件，**该条无判别力，不接入闸门**。
（判据不误报才用；宁可少一条，不拿假判据去卡稿。）

悬空设景短段定义（启发式，已在神作上校准零误报）：
  段落汉字 ≤16
  且不含引号对白
  且不含推进词（决定/知道/发现/答应…）
  且不含转折因果连词（但/却/于是/因为…）
  且不含主动作动词（走/坐/抬/推/递/写/拿/放…）
  且不含言语动词（说/问/答/道/喊…）
→ 这样的段落是「只设景、不推进」。

## 阈值
基准带上限 = 28.29 /万字（五本神作最高值）
  超标 > 1.5 倍 → P1（我们第1章实测 1.6 倍，出资人正是判它返修）
  超标 > 1.0 倍 → P2

## 退出码
0 正常｜1 有P1｜2 无正文（fail-closed）

## 基准带来源
`workbench/_style_baseline.json` 的 `_summary`。找不到就用内嵌兜底值（同一次实测）。
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent          # 01_引擎/gates/checks
ENGINE = HERE.parents[1]                        # 01_引擎
ROOT = HERE.parents[2]                          # novel_engine_local
sys.path.insert(0, str(ENGINE))
try:
    from chapter_locator import locate as _locate   # 取稿唯一入口（C37）
except Exception:
    _locate = None

BOOKS = PATHS.library
# 基准带文件：优先 workbench 下的实测结果；没有则用兜底
BASELINE_CANDIDATES = [
    ROOT.parent / "workbench" / "_style_baseline.json",
    Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\workbench\_style_baseline.json"),
]
FALLBACK = {"dangling_max": 28.29, "dangling_min": 13.56, "dangling_median": 14.77,
            "source": "内嵌兜底（五本神作全本实测 2026-11-27）"}

HAN = re.compile(r"[\u4e00-\u9fff]")
DIALOG = re.compile(r"[“”「」『』\"]")
PROGRESS = set("决定 知道 明白 答应 拒绝 承认 发现 想到 记起 认出 猜 问 答 说 喊 叫 骂 "
               "拒 应 许 判 定 认 疑 信 怕 恨 爱 气 急 慌 惊 恐 怒 笑 哭".split())
CONNECT = set("但 却 可 所以 因为 于是 因此 然 而 反 倒 偏偏 竟 果然 原来".split())
ACTION = set("走 坐 站 跪 抬 推 拉 递 接 写 拿 放 起 落 转 回 开 关 进 出 奔 跑 停 靠 扶 按 扯 撕".split())
SPEECH = set("说 问 答 道 骂 喊 叫 应 喝 笑 哭 念".split())

TOC = re.compile(r"^(第[一二三四五六七八九十百零〇\d]+[章节回卷]|Table\s*Of\s*Contents|目录|Contents|楔子|序章|尾声)")
META = re.compile(r"^(作者|简介|内容简介|出版社|字数|更新)")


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


def paras_of(text: str):
    for p in re.split(r"\n\s*\n|\n", text):
        p = p.strip()
        if p:
            yield p


def count_dangling(text: str, max_han: int = 16):
    hits = []
    for i, p in enumerate(paras_of(text), 1):
        h = han(p)
        if not (1 <= h <= max_han):
            continue
        if DIALOG.search(p):
            continue
        if any(w in p for w in PROGRESS) or any(w in p for w in CONNECT):
            continue
        if any(w in p for w in ACTION) or any(w in p for w in SPEECH):
            continue
        hits.append((i, p[:40]))
    return hits


def load_band() -> dict:
    for p in BASELINE_CANDIDATES:
        try:
            if p.is_file():
                d = json.loads(p.read_text(encoding="utf-8"))
                s = d.get("_summary") or {}
                dp = s.get("dangling_per_10k") or {}
                if dp.get("max"):
                    return {"dangling_max": dp["max"], "dangling_min": dp.get("min"),
                            "dangling_median": dp.get("median"), "source": str(p)}
        except Exception:
            continue
    return FALLBACK


def locate_chapter(book: str, n: int):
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

    if a.file:
        f = Path(a.file)
    elif a.book and a.chapter:
        f = locate_chapter(a.book, a.chapter)
    else:
        print("用法：--book 书名 --chapter N 或 --file 路径", file=sys.stderr)
        return 2

    if not f or not f.is_file():
        print("[P0] 找不到正文文件（fail-closed，不静默放过）")
        return 2

    text = clean(f.read_text(encoding="utf-8", errors="replace"))
    total = han(text)
    if total < 500:
        print(f"[P2] 正文仅 {total} 汉字，样本过小，文风密度不可靠（不判）")
        print("P0: 0  P1: 0  P2: 1")
        return 0

    band = load_band()
    hits = count_dangling(text)
    per10k = len(hits) / total * 10000
    limit = band["dangling_max"]
    ratio = per10k / limit if limit else 0

    print(f"=== 文风特征 · 悬空设景短段 · {f.name} ===")
    print(f"汉字 {total}｜检出 {len(hits)} 段｜{per10k:.2f}/万字"
          f"｜真人带上限 {limit}（区间 {band.get('dangling_min')}~{limit}）"
          f"｜超标 {ratio:.2f} 倍")
    print(f"基准来源：{band.get('source')}")

    if ratio > 1.5:
        print(f"[P1] 悬空设景短段超标 {ratio:.1f} 倍（{per10k:.2f}/万字 vs 上限 {limit}）")
        print("     这类段落只写景/只写动作，不推进局面；真人只在章首/换场用。")
        print("     典型样本：")
        for i, s in hits[:8]:
            print(f"       段{i}：{s}")
        print("     改法：给该段一个「变化」——人物做了决定、局面被推翻、信息被揭示。")
        print(f"P0: 0  P1: 1  P2: 0")
        return 1

    if ratio > 1.0:
        print(f"[P2] 悬空设景短段略超真人带上限（{ratio:.1f} 倍），交人判断")
        for i, s in hits[:5]:
            print(f"       段{i}：{s}")
        print(f"P0: 0  P1: 0  P2: 1")
        return 0

    print("OK 在真人基准带内")
    print(f"P0: 0  P1: 0  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
