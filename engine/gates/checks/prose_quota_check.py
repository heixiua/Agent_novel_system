#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""戏检 —— 语感卡可数项检查（与十三查并列，不吃十三查编号）

为什么做：语感卡里的「叙述块 ≥5 处 / 台词句占比 12–50% / 平均句长」写在 md 里没人执行，
作家照旧一句一段也能交，收工全绿。这一查只报差距，不判作品好坏。

2026-11-18 补两条（来源：番茄官方低质治理口径 + 中文 AI 文本检测研究）：
  · 情节片段化：连续 5 段以上全是引号段 —— 平台口径「故事情节片段化」的可数化
  · 人称密度：AI 文本靠人称代词维持句式，人称词频显著偏高（研究实证特征）

用法：
  python prose_quota_check.py --book 除名碑 --chapter 1 --chapter 2 --chapter 3 --chapter 4
输出：每章一行主数 + 明细；P1 只用于「结构性塌陷」（叙述块 <3 处 / 台词占比 >65%），其余 P2。
"""
import argparse, json, pathlib, re, sys

SYS = pathlib.Path(__file__).resolve().parents[3]   # checks/ → gates/ → engine/ → 工作区根
_ENGINE = pathlib.Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402
CJK = re.compile(r"[\u4e00-\u9fa5]")
SENT = re.compile(r"[^。！？…]+[。！？…]?")
QUOTE = re.compile(r"“[^”]*”")
PRON = ("他们", "她们", "我们", "你们", "他", "她", "我", "你")

def body_lines(text):
    out = []
    for l in text.splitlines():
        s = l.strip()
        if not s or s.startswith("#") or s.startswith("写作元信息") or s.startswith(">"):
            continue
        out.append(s)
    return out

def check(text):
    lines = body_lines(text)
    paras = [l for l in lines if l]
    narr = [p for p in paras if not QUOTE.search(p)]
    dlg = [p for p in paras if QUOTE.search(p)]
    han = len(CJK.findall("".join(paras)))
    blocks = [p for p in narr if len(CJK.findall(p)) >= 60]
    sents = [s for s in SENT.findall("".join(paras)) if CJK.search(s)]
    n_sent = len(sents) or 1
    # 切句会把一对引号拆到两句里（“三两三钱。 / ”师父…），所以逐句只看有没有引号字符
    dlg_sent = sum(1 for s in sents if "“" in s or "”" in s)
    avg_len = han / n_sent
    long_sent = sum(1 for s in sents if len(CJK.findall(s)) >= 35)
    long_para = sum(1 for p in paras if len(CJK.findall(p)) > 200)
    q_groups = len(QUOTE.findall("|".join(paras)))
    # 与语感卡 §六 同口径：引号组数 ÷ 句数
    dlg_ratio_std = q_groups / n_sent
    # 连续对白段最长 run（平台口径「情节片段化」的可数化）
    max_run = run = 0
    for p in paras:
        if QUOTE.search(p):
            run += 1
            max_run = max(max_run, run)
        else:
            run = 0
    # 人称密度：AI 文本人称词频偏高（研究实证特征）
    pron = sum(s.count(w) for s in paras for w in PRON)
    pron_ratio = pron / han if han else 0
    return dict(
        han=han, para=len(paras), narr=len(narr), dlg=len(dlg),
        blocks=len(blocks), sents=n_sent, dlg_sent=dlg_sent,
        dlg_ratio=dlg_ratio_std, dlg_ratio_raw=dlg_sent / n_sent,
        avg_len=avg_len,
        long_sent=long_sent, long_para=long_para, q_groups=q_groups,
        per_k_long=long_sent / (han / 1000) if han else 0,
        max_dlg_run=max_run, pron_ratio=pron_ratio,
    )

def judge(m):
    p1, p2 = [], []
    dlg_para_ratio = m["dlg"] / m["para"] if m["para"] else 0
    # 段级「一句一段」判据：第十四查原版只算句、不算段，第2章 82/94 段是对白照样过
    if dlg_para_ratio > 0.75:
        p1.append(f"PARA 对白段占 {dlg_para_ratio:.0%}（>75%，整章一句一段＝分镜脚本）")
    elif dlg_para_ratio > 0.60:
        p2.append(f"PARA 对白段占 {dlg_para_ratio:.0%}（>60%）")
    if m["blocks"] < 3:
        p1.append(f"NARR 叙述块仅 {m['blocks']} 处（<3，整章一句一段＝分镜脚本）")
    elif m["blocks"] < 5:
        p2.append(f"NARR 叙述块 {m['blocks']} 处（<5，语感卡要求 ≥5 处 60 字段）")
    if m["dlg_ratio"] > 0.65:
        p1.append(f"DLG 台词句占比 {m['dlg_ratio']:.0%}（>65%，情节靠嘴推进＝剧本化）")
    elif m["dlg_ratio"] > 0.50:
        p2.append(f"DLG 台词句占比 {m['dlg_ratio']:.0%}（>50%）")
    elif m["dlg_ratio"] < 0.12:
        p2.append(f"DLG 台词句占比 {m['dlg_ratio']:.0%}（<12%，转述腔：对白被抽成「他说」）")
    if not (11 <= m["avg_len"] <= 18):
        p2.append(f"SENT 平均句长 {m['avg_len']:.1f} 字（实测区间 11–18）")
    if m["per_k_long"] > 3:
        p2.append(f"SENT ≥35 字长句 {m['per_k_long']:.1f} 句/千字（应 ≤3）")
    if m["long_para"]:
        p2.append(f"PARA {m['long_para']} 段超 200 字")
    # 情节片段化（番茄口径「故事情节片段化」的可数化）
    # 阈值按四章实测校准：常态 10–17 段，第2章 29 段是唯一异常 → 20 报 P2、25 报 P1
    if m["max_dlg_run"] >= 25:
        p1.append(f"FRAG 连续对白 {m['max_dlg_run']} 段不断（≥25，情节被切成对话碎片）")
    elif m["max_dlg_run"] >= 20:
        p2.append(f"FRAG 连续对白 {m['max_dlg_run']} 段不断（≥20）")
    # 人称密度（AI 文本人称词频偏高）：四章实测 2–6%，>12% 才报
    if m["pron_ratio"] > 0.12:
        p2.append(f"PRON 人称密度 {m['pron_ratio']:.0%}（>12%，靠人称维持句式的 AI 味）")
    return p1, p2

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append", required=True)
    a = ap.parse_args()
    root = PATHS.library / a.book / "chapters"
    fdir = root / "定稿归档"
    tp1 = tp2 = 0
    for n in a.chapter:
        # 2026-11-24 修（同 F-01）：工作位优先、归档兜底。
        # 原实现先查归档，返修/重写在 chapters/ 里写的稿子根本读不到，
        # 结论永远来自旧稿（第1章重写后它仍报"叙述块1/3039字"就是这个原因）。
        p = None
        # 2026-11-26 C37 收口：先走统一取稿入口（章目录稿也能看见）
        try:
            import sys as _s
            import pathlib as _pl
            _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
            from chapter_locator import locate as _locate
            p = _locate(a.book, int(n))
        except Exception:  # noqa: BLE001
            p = None
        if p is None:
            p = root / f"第{n:02d}章.md"
        if not p.exists():
            p = root / f"第{n:02d}章_最终定稿.md"
        if not p.exists():
            p = fdir / f"第{n:02d}章.md"
        if not p.exists():
            p = fdir / f"第{n:02d}章_最终定稿.md"
        if not p.exists():
            if len(a.chapter) == 1:
                from _chapter_guard import missing
                return missing(a.book, n, "prose_quota 工作位与归档四个路径均无稿")
            print(f"第{n:02d}章  [缺文件]"); continue
        m = check(p.read_text(encoding="utf-8"))
        p1, p2 = judge(m)
        tp1 += len(p1); tp2 += len(p2)
        flag = "P1:" + str(len(p1)) if p1 else ("P2:" + str(len(p2)) if p2 else "ok")
        print(f"第{n:02d}章  {flag} | 汉字{m['han']} 段{m['para']}（叙述{m['narr']}/对话{m['dlg']}）"
              f" 叙述块{m['blocks']} 台词句{m['dlg_ratio']:.0%} 均句{m['avg_len']:.1f} 引号{m['q_groups']}组"
              f" 连白{m['max_dlg_run']}段 人称{m['pron_ratio']:.0%}")
        for x in p1:
            print("   [P1] " + x)
        for x in p2:
            print("   [P2] " + x)
    print(f"\n合计 P1={tp1} P2={tp2}")
    return 1 if tp1 else 0

if __name__ == "__main__":
    sys.exit(main())
