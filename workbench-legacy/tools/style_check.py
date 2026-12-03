# -*- coding: utf-8 -*-
"""文风特征检查（照马良写作的形态）：每万字密度 + 真人基准带对比 + 超标倍数。

与 style_baseline.py 的分工：
  style_baseline.py —— 只统计语料，产出 _style_baseline.json（真人基准带）
  style_check.py    —— 拿基准带去检查某一章，输出逐段问题 + 超标倍数

用法：
  python style_check.py --book 我在南梁写死法 --chapter 1
  python style_check.py --file 某章.md
  python style_check.py --file x.md --json

判据口径：
  1-2字独词句  真人 0.57~11.2/万字（中位1.76）
  悬空设景短段  真人 12.6~22.86/万字（中位17.71）
  叙述块承重（2026-11-30 新增，出资人指令）：段长中位<25 判 P2（缺长段，读者来不及站住）；
    长段(≥60字)数 < 章汉字/150 判 P2。
    基准来自 `_compare_maliang_ch1.md`：马良第1章段长中位46/长段22/对白8.9%；
    我们第1章中位18/长段3/对白29.1%。这是"电报体"病根，此前 style_check 只查悬空设景，
    查不出"长段里有没有推理"——本判据补上这一面。
  超标判定：> 真人上限 × 1.5 判 P1；> 上限 判 P2
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
BASELINE = HERE.parent / "_style_baseline.json"
ROOT = HERE.parents[1]
CHAPTERS = ROOT / "novel_engine_local" / "02_书库"
sys.path.insert(0, str(HERE))
from style_baseline import (analyze, split_paras, split_sentences, clean_text,
                            han_count, strip_quotes, PROGRESS, CONNECT, DIALOG, ACTION, SPEECH)

# 兜底基准带（未跑 baseline 时用实测中位数）
DEFAULT_BAND = {"short_per_10k": {"min": 0.57, "max": 11.2, "median": 1.76},
                "dangling_per_10k": {"min": 12.6, "max": 22.86, "median": 17.71},
                # 叙述块承重：马良第1章实测（_compare_maliang_ch1.md）
                "para_len_median_min": 25, "long_para_min_ratio": 1/150}


def load_band():
    try:
        d = json.loads(BASELINE.read_text(encoding="utf-8"))
        return d.get("_summary") or DEFAULT_BAND
    except Exception:
        return DEFAULT_BAND


def locate(book: str, n: int):
    d = CHAPTERS / book / "chapters"
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = d / name
        if p.is_file():
            return p
    return None


def short_word_spans(text: str):
    """返回 1-2 字独词句的 (句子, 所在段号)。对白整体算一句，不误判。"""
    out = []
    paras = list(split_paras(clean_text(text)))
    for pi, p in enumerate(paras, 1):
        for s in split_sentences(p):
            h = han_count(strip_quotes(s))
            if 1 <= h <= 2:
                out.append({"para": pi, "sent": s.strip()})
    return paras, out


def dangling_spans(paras):
    out = []
    for pi, p in enumerate(paras, 1):
        h = han_count(p)
        if not (1 <= h <= 16):
            continue
        if DIALOG.search(p): continue
        if any(w in p for w in PROGRESS): continue
        if any(w in p for w in CONNECT): continue
        if any(w in p for w in ACTION): continue
        if any(w in p for w in SPEECH): continue
        out.append({"para": pi, "text": p.strip()[:40]})
    return out


def narrative_weight(paras):
    """叙述块承重：段长中位 + 长段(≥60汉字)数。
    口径对齐 `_compare_maliang_ch1.md`（马良第1章52段/中位46/长段22）：按全部段落统计，
    与原文对照表的数字一致。同时给出"纯叙述段"中位供细看。"""
    import statistics
    lens_all, lens_narr = [], []
    for p in paras:
        h = han_count(p)
        if h > 0:
            lens_all.append(h)
            if not DIALOG.search(p):   # 纯叙述段（细看用）
                lens_narr.append(h)
    if not lens_all:
        return {"median": 0, "long_count": 0, "para_count": 0, "long_ratio": 0, "narr_median": 0}
    median = statistics.median(lens_all)
    long_count = sum(1 for h in lens_all if h >= 60)
    narr_median = statistics.median(lens_narr) if lens_narr else 0
    return {"median": round(median, 1), "long_count": long_count,
            "para_count": len(lens_all), "long_ratio": round(long_count / len(lens_all), 3),
            "narr_median": round(narr_median, 1)}


def check(text: str, band=None, topn=10):
    band = band or load_band()
    r = analyze(text)
    if not r.get("han"):
        return {"ok": False, "error": "空文本或纯标点"}
    paras, sw = short_word_spans(text)
    dg = dangling_spans(paras)

    sw_lim = band["short_per_10k"]["max"]
    dg_lim = band["dangling_per_10k"]["max"]
    sw_ratio = r["short_per_10k"] / sw_lim if sw_lim else 0
    dg_ratio = r["dangling_per_10k"] / dg_lim if dg_lim else 0

    issues = []
    if sw_ratio > 1.5:
        issues.append({"level": "P1", "rule": "1-2字独词句",
                       "detail": f"{r['short_per_10k']}/万字，真人上限{sw_lim}，超标{sw_ratio:.1f}倍"})
    elif sw_ratio > 1:
        issues.append({"level": "P2", "rule": "1-2字独词句",
                       "detail": f"{r['short_per_10k']}/万字，略超真人上限{sw_lim}（{sw_ratio:.1f}倍）"})
    if dg_ratio > 1.5:
        issues.append({"level": "P1", "rule": "悬空设景短段",
                       "detail": f"{r['dangling_per_10k']}/万字，真人上限{dg_lim}，超标{dg_ratio:.1f}倍"})
    elif dg_ratio > 1:
        issues.append({"level": "P2", "rule": "悬空设景短段",
                       "detail": f"{r['dangling_per_10k']}/万字，略超真人上限{dg_lim}（{dg_ratio:.1f}倍）"})

    # 叙述块承重（2026-11-30 新增，补"长段里有没有推理"这一面）
    nw = narrative_weight(paras)
    med_min = band.get("para_len_median_min", 25)
    long_need = max(1, int(r["han"] * band.get("long_para_min_ratio", 1/150)))
    if nw["para_count"] >= 5:
        if nw["median"] < med_min:
            issues.append({"level": "P2", "rule": "叙述块承重",
                           "detail": f"段长中位{nw['median']} < {med_min}（缺长段，读者来不及站住；马良第1章中位46）"})
        if nw["long_count"] < long_need:
            issues.append({"level": "P2", "rule": "叙述块承重",
                           "detail": f"长段(≥60字)仅{nw['long_count']}个，应≥{long_need}（章汉字/150；马良第1章22个）"})
        # 密度上限（2026-11-30 试写倒逼）：长段太多/段太长，节奏会闷。
        # 马良第1章中位46、长段占比0.423；超过中位60或占比0.6 提示缺长短交错。
        if nw["median"] > 60 or nw["long_ratio"] > 0.6:
            issues.append({"level": "P2", "rule": "段落节奏",
                           "detail": f"段长中位{nw['median']}/长段占比{nw['long_ratio']} 偏高（马良中位46/占比0.42）——长短交错不足，读着闷，建议拆出短段或对白"})

    return {
        "ok": True,
        "han": r["han"], "paras": r["paras"],
        "short": {"count": r["short_words"], "per_10k": r["short_per_10k"],
                  "base_max": sw_lim, "ratio": round(sw_ratio, 1),
                  "samples": sw[:topn]},
        "dangling": {"count": r["dangling"], "per_10k": r["dangling_per_10k"],
                     "base_max": dg_lim, "ratio": round(dg_ratio, 1),
                     "samples": dg[:topn]},
        "narrative_weight": nw,
        "issues": issues,
        "verdict": "有超标" if any(i["level"] == "P1" for i in issues) else ("轻微" if issues else "正常"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book"); ap.add_argument("--chapter", type=int)
    ap.add_argument("--file")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    p = pathlib.Path(a.file) if a.file else (locate(a.book, a.chapter) if a.book and a.chapter else None)
    if not p or not p.is_file():
        print("找不到章节文件"); sys.exit(2)
    text = p.read_text(encoding="utf-8", errors="replace")
    res = check(text)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1)); return

    if not res.get("ok"):
        print(res.get("error")); sys.exit(1)
    b = load_band()
    print(f"=== 文风特征检查 · {p.name} ===")
    print(f"汉字 {res['han']} · {res['paras']} 段")
    print(f"\n1-2字独词句  {res['short']['count']} 处（{res['short']['per_10k']}/万字，"
          f"真人带 {b['short_per_10k']['min']}~{b['short_per_10k']['max']}）"
          f"  → 超标 {res['short']['ratio']} 倍")
    for s in res["short"]["samples"]:
        print(f"    段{s['para']}：{s['sent']}")
    print(f"\n悬空设景短段  {res['dangling']['count']} 段（{res['dangling']['per_10k']}/万字，"
          f"真人带 {b['dangling_per_10k']['min']}~{b['dangling_per_10k']['max']}）"
          f"  → 超标 {res['dangling']['ratio']} 倍")
    for d in res["dangling"]["samples"]:
        print(f"    段{d['para']}：{d['text']}")
    nw = res["narrative_weight"]
    print(f"\n叙述块承重  段长中位{nw['median']}（马良46/阈值25）· 长段(≥60字){nw['long_count']}个"
          f"（叙述段{nw['para_count']}个，长段占比{nw['long_ratio']}）")
    print(f"\n判定：{res['verdict']}")
    for i in res["issues"]:
        print(f"  [{i['level']}] {i['rule']} —— {i['detail']}")


if __name__ == "__main__":
    main()
