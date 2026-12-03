#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""write_and_check.py —— 端到端：按规程写一场 → 跑全部新判据 → 人抽读

## 意义
前几轮分别验证过：规程（writer.md）、任务卡（含位置身份）、5 条判据。
**但从没做过一次"按新规程写完，5 条判据一起过"的端到端验证。**

这个工具就是干这个：一次调 AI 写作，然后立刻用 5 个检查器验收，
把不合格项和具体位置打出来。

用法：
  python write_and_check.py --book 我在南梁写死法 --task 任务卡.txt --words 1200
  python write_and_check.py --book 我在南梁写死法 --task 任务卡.txt --words 1200 --apply
"""
from __future__ import annotations
import argparse, pathlib, re, subprocess, sys, time
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
CHECKS = ENG / "gates" / "checks"
OUT = WB / "_e2e_output.md"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"

# 5 条新判据（全以真人语料为基准）
CHECKS_LIST = [
    ("style_baseline_check.py", "第31查 悬空设景", "28.29/万字 真人上限"),
    ("turn_check.py", "第33查 叙述转折率", "≥45.9% 神作 p5"),
    ("para_split_check.py", "第34查 段落密度", "≤9.0 个/千字"),
    ("cliches_check.py", "第35查 认知动词+陈词", "认知≤0.57 陈词≤0.85 /万字"),
    ("paragraph_mass_check.py", "第32查 叙述块承重", "提示级，不拦"),
]


def call(messages, retries=2, max_tokens=4000):
    env = ac.load_env()
    keys = [env[k] for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2",
                             "AGNES_API_KEY3", "AGNES_API_KEY4") if env.get(k)]
    last = ""
    for k in keys:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k, messages, 0.85, max_tokens, timeout=300)
            if r.get("ok"):
                return r["text"]
            last = r.get("error", "")
            time.sleep(0.6)
    return None


def run_check(fn, path):
    p = CHECKS / fn
    if not p.is_file():
        return None
    r = subprocess.run([sys.executable, "-X", "utf8", str(p), "--file", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--task", required=True, help="任务卡文件路径")
    ap.add_argument("--words", type=int, default=1200)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    tp = pathlib.Path(a.task)
    if not tp.is_file():
        print(f"找不到任务卡: {tp}"); sys.exit(2)
    task = tp.read_text(encoding="utf-8")
    writer = (BOOKS / a.book / ".." / ".." / "01_引擎" / "roles" / "prompts" / "writer.md")
    writer = (ENG / "roles" / "prompts" / "writer.md")
    if not writer.is_file():
        print(f"找不到 writer.md"); sys.exit(2)
    sys_prompt = writer.read_text(encoding="utf-8")

    user = task + f"\n\n请写完这一场，约 {a.words} 汉字。只输出正文，不要解释。"

    print(f"=== 按 writer.md 规程写作（约 {a.words} 字）===")
    t0 = time.time()
    out = call([{"role": "system", "content": sys_prompt},
                {"role": "user", "content": user}], max_tokens=int(a.words * 2.2))
    if not out:
        print("写作失败"); sys.exit(1)
    out = out.strip()
    if out.startswith("```"):
        out = out.split("\n", 1)[-1].rsplit("```", 1)[0]
    out = out.strip()
    OUT.write_text(out, encoding="utf-8", newline="\n")
    han = len(re.findall(r"[\u4e00-\u9fff]", out))
    print(f"→ {han} 汉字，{time.time()-t0:.1f}s，已存 {OUT.name}\n")

    print("=== 5 条判据验收 ===")
    results = []
    for fn, label, base in CHECKS_LIST:
        o = run_check(fn, OUT)
        if o is None:
            print(f"  {label}: 检查器缺失"); continue
        p1 = "P1: 1" in o
        p2 = "P2: 1" in o
        verdict = "P1（拦）" if p1 else ("P2" if p2 else "OK")
        line = next((l for l in o.split("\n") if "｜" in l), "")
        results.append((label, verdict, line.strip(), o))
        mark = "✗" if p1 else ("!" if p2 else "✓")
        print(f"  {mark} {label}: {verdict}")
        if line.strip():
            print(f"      {line.strip()}")

    blocked = [r for r in results if r[1].startswith("P1")]
    print(f"\n=== 结论：{len(results)-len(blocked)}/{len(results)} 通过"
          f"{'，' + str(len(blocked)) + ' 项被拦' if blocked else '，全部通过'} ===")
    if blocked:
        for label, _, _, o in blocked:
            print(f"\n--- {label} 详情 ---")
            for l in o.split("\n"):
                if l.strip().startswith("[P1]") or l.strip().startswith("     "):
                    print("  " + l.strip())

    print("\n=== 人抽读（必须看，判据绿≠能读）===")
    paras = [p for p in re.split(r"\n\s*\n", out) if p.strip()]
    for i, p in enumerate(paras[:6], 1):
        print(f"\n  [{i}] {p[:150]}")

    if a.apply:
        print("\n⚠ --apply 需要人工确认后再用 revise_chapter.py --apply，本工具不自动覆盖。")

    print(f"\n产物：{OUT}")


if __name__ == "__main__":
    main()
