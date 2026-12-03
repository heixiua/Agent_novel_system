#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""style_guard.py —— 返稿文风守卫（通用，两本书都能用）。

用户2026-11-23硬需求：返稿可以由任何 agent（豆包/DSH/API）改，但**写作风格、手法必须一致，不能乱改**。
做法：拿"改前稿"和"改后稿"比文风指纹，漂移超阈值就拦。

检查维度（全部可机器判定，不依赖书专属意象）：
  1. 平均句长漂移：|改后-改前| > 4字 → 拦
  2. 短句占比(≤12字)漂移：|差| > 0.15 → 拦
  3. 文白比漂移：差 > 0.06 → 拦
  4. 对白占比漂移：差 > 0.18 → 拦
  5. 视角漂移：第一人称"我"突然大量出现（第三人称书）→ 拦
  6. AI味词新增：改后比改前多出"感到一阵/仿佛/不由得"等 → 拦

用法：
  python style_guard.py --before <原稿.md> --after <返稿.md>
  python style_guard.py --before <原稿.md> --after <返稿.md> --json
退出码：0=风格一致 / 1=漂移超标（拦） / 2=参数错
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

WENYAN = set("之乎者也矣焉哉其而曰乃")
AI_WORDS = ["感到一阵", "心中涌起", "眼里闪过", "心头一紧", "不由得", "仿佛", "嘴角勾起", "深深地", "一丝不易察觉"]
THRESH = {"sent_mean": 4.0, "short_ratio": 0.15, "wenbai": 0.06, "dialogue_ratio": 0.18}


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[。！？!?…]+", text) if s.strip()]


def fingerprint(text: str) -> dict:
    ss = sentences(text)
    lens = [len(s) for s in ss]
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]
    dlg = sum(1 for l in lines if l.count("「") or l.count("“"))
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    wen = sum(text.count(c) for c in WENYAN)
    return {
        "sent_mean": round(statistics.mean(lens), 1) if lens else 0,
        "short_ratio": round(sum(1 for x in lens if x < 12) / len(lens), 3) if lens else 0,
        "wenbai": round(wen / max(han, 1), 4),
        "dialogue_ratio": round(dlg / max(len(lines), 1), 3),
        "first_person": len(re.findall(r"(?<![你他她沈顾裴王吴])我", text)),
        "ai_words": sum(text.count(w) for w in AI_WORDS),
        "cjk": han,
        "lines": len(lines),
    }


def guard(before: str, after: str) -> tuple[list[dict], dict, dict]:
    b, a = fingerprint(before), fingerprint(after)
    issues = []
    for k, th in THRESH.items():
        diff = abs(a[k] - b[k])
        if diff > th:
            issues.append({"kind": f"文风漂移·{k}", "detail": f"改前{b[k]} → 改后{a[k]}（差{diff:.2f}>{th}）",
                           "hint": "返稿只改内容，不许改句长节奏/文白/对白比例"})
    # 视角：第一人称突增
    if b["cjk"] and b["first_person"] / b["cjk"] < 0.001 and a["first_person"] / max(a["cjk"], 1) > 0.003:
        issues.append({"kind": "视角漂移", "detail": f"改前第一人称{b['first_person']} → 改后{a['first_person']}",
                       "hint": "第三人称书不许突然出现大量'我'"})
    # AI味新增
    if a["ai_words"] > b["ai_words"]:
        issues.append({"kind": "AI味词增加", "detail": f"改前{b['ai_words']} → 改后{a['ai_words']}",
                       "hint": "返稿不许引入'感到一阵/仿佛/不由得'等AI腔"})
    # 字数只减不增（2026-11-23 豆包实测：返稿3268→3546字在灌水）
    # 2026-11-24 给"定点加词"留容差：语域/称呼类修复必须往台词里加字，
    # 一刀切 0 增长会让"必须加标志词"和"不许加一个字"互相打架（第4章连卡三次 +6 字）。
    # 容差 max(15 字, 0.5%)；灌水的真形态是整章膨胀几十上百字，仍旧照拦。
    # 2026-11-24 再加"合段豁免"：把碎段并成叙述块（readability/prose_quota 的 P1）
    # 必然要加连接词、主语、标点，纯 0.5% 容差会让"必须合段"和"不许增字"互相打架
    # （第1章 +85 字被拦，就是整章结构病返修被当成灌水）。
    # 判据：非空行数确实下降（合了段），容差放宽到 3%；增幅超 3% 仍拦。
    if a["cjk"] > b["cjk"]:
        delta = a["cjk"] - b["cjk"]
        # 2026-11-24 审核第四轮 R-14：原豁免只看"行数下降"，删掉任意一行再灌 70 字就能放行。
        # 收紧为：真合段必须是"行数明显下降"（≥5% 且 ≥3 行），才给 3% 容差；
        # 只删一两行就想要 3% 额度，一律按常规 0.5% 判。
        drop = b["lines"] - a["lines"]
        merged = drop >= max(3, int(round(b["lines"] * 0.05)))
        cap = 0.03 if merged else 0.005
        tol = max(15, int(round(b["cjk"] * cap)))
        if delta > tol:
            issues.append({"kind": "返稿灌水（字数增加）",
                           "detail": (f"改前{b['cjk']}字/{b['lines']}行 → 改后{a['cjk']}字/{a['lines']}行"
                                      f"（+{delta}，容差{tol}，{'合段豁免3%' if merged else '常规0.5%'}）"),
                           "hint": "返稿只许≤原稿字数（合段修复允许≤3%，前提是行数下降≥5%且≥3行；其余 ≤15字/0.5% 定点加词）；删解释/旁白/重复腾位置，不许新增内容"})
    return issues, b, a


def main() -> int:
    ap = argparse.ArgumentParser(description="返稿文风守卫")
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    bp, ap_ = Path(a.before), Path(a.after)
    if not bp.is_file() or not ap_.is_file():
        print("✗ 原稿或返稿文件不存在")
        return 2
    issues, b, aft = guard(bp.read_text(encoding="utf-8"), ap_.read_text(encoding="utf-8"))
    if a.json:
        print(json.dumps({"pass": not issues, "issues": issues, "before": b, "after": aft},
                         ensure_ascii=False, indent=1))
    else:
        print("=== 返稿文风守卫 ===")
        print(f"  句长 {b['sent_mean']}→{aft['sent_mean']}  短句 {b['short_ratio']}→{aft['short_ratio']}")
        print(f"  文白 {b['wenbai']}→{aft['wenbai']}  对白 {b['dialogue_ratio']}→{aft['dialogue_ratio']}")
        if not issues:
            print("  ✓ 风格一致，可交回人审")
        for i in issues:
            print(f"  [拦] {i['kind']}: {i['detail']}")
            print(f"        → {i['hint']}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
