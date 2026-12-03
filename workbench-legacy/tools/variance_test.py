# -*- coding: utf-8 -*-
"""variance_test.py —— 方差测试：同一规程同一任务跑 N 次，看判据波动

## 为什么要这个
2026-11-27 发现：同一份 writer.md + 同一份任务卡，三次跑出
转折率 OK(42.9%) / P2 / P1 三种结果。
说明**单次测试的方差极大**，此前"改一版跑一次就下结论"的做法不可靠。

结构性判据（段落密度/悬空设景/陈词）应该稳定；
创造性判据（转折率）预计波动大——本工具就是量化这个。

用法：
  python variance_test.py --book 我在南梁写死法 --task 任务卡.md --runs 3 --words 1100
"""
from __future__ import annotations
import argparse, pathlib, re, statistics, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
CHECKS = ENG / "gates" / "checks"
OUTDIR = WB / "_variance"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"


def call(messages, retries=2, max_tokens=3000):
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


def extract(out, key):
    """从检查器输出里抽数值"""
    if not out:
        return None
    if key == "turn":
        m = re.search(r"转折率 ([\d.]+)%", out)
    elif key == "split":
        m = re.search(r"密度 ([\d.]+) 个", out)
    elif key == "style":
        m = re.search(r"超标 ([\d.]+) 倍", out)
    elif key == "cliches":
        m = re.search(r"陈词 \d+（([\d.]+)/万字", out)
    else:
        return None
    return float(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--words", type=int, default=1100)
    a = ap.parse_args()

    tp = pathlib.Path(a.task)
    if not tp.is_file():
        print("找不到任务卡"); sys.exit(2)
    task = tp.read_text(encoding="utf-8")
    writer = ENG / "roles" / "prompts" / "writer.md"
    sys_prompt = writer.read_text(encoding="utf-8")
    OUTDIR.mkdir(exist_ok=True)

    rows = []
    for i in range(1, a.runs + 1):
        print(f"\n--- 第 {i}/{a.runs} 次 ---")
        out = call([{"role": "system", "content": sys_prompt},
                    {"role": "user", "content": task + f"\n\n约 {a.words} 汉字。只输出正文。"}],
                   max_tokens=int(a.words * 2.2))
        if not out:
            print("  失败"); continue
        out = out.strip()
        if out.startswith("```"):
            out = out.split("\n", 1)[-1].rsplit("```", 1)[0]
        f = OUTDIR / f"run{i}.md"
        f.write_text(out, encoding="utf-8", newline="\n")
        han = len(re.findall(r"[\u4e00-\u9fff]", out))

        vals = {}
        for fn, key in [("turn_check.py", "turn"),
                        ("para_split_check.py", "split"),
                        ("style_baseline_check.py", "style"),
                        ("cliches_check.py", "cliches")]:
            o = run_check(fn, f)
            vals[key] = extract(o, key)
            if o:
                vals[key + "_p1"] = "P1: 1" in o
                vals[key + "_p2"] = "P2: 1" in o
        rows.append({"run": i, "han": han, **vals})
        print(f"  {han}字｜转折{vals.get('turn')}%｜密度{vals.get('split')}"
              f"｜悬空{vals.get('style')}倍｜陈词{vals.get('cliches')}/万字")

    if not rows:
        print("\n全部失败"); return

    print(f"\n=== {len(rows)} 次汇总 ===")
    print(f"{'判据':<12}{'最小':>8}{'中位':>8}{'最大':>8}{'极差':>8}{'P1次数':>7}")
    for key, label in [("turn", "转折率%"), ("split", "段落密度"),
                       ("style", "悬空倍数"), ("cliches", "陈词/万字")]:
        vs = [r[key] for r in rows if r.get(key) is not None]
        if not vs:
            continue
        p1n = sum(1 for r in rows if r.get(key + "_p1"))
        print(f"{label:<12}{min(vs):>8.2f}{statistics.median(vs):>8.2f}"
              f"{max(vs):>8.2f}{max(vs)-min(vs):>8.2f}{p1n:>7}")

    print("\n=== 结论 ===")
    turns = [r["turn"] for r in rows if r.get("turn") is not None]
    if turns and max(turns) - min(turns) > 20:
        print(f"⚠ 转折率极差 {max(turns)-min(turns):.1f}pt —— 单次结果不可靠，必须多次取中位")
    else:
        print("转折率波动在可接受范围")
    splits = [r["split"] for r in rows if r.get("split") is not None]
    if splits and max(splits) - min(splits) > 3:
        print(f"⚠ 段落密度极差 {max(splits)-min(splits):.2f} —— 也不稳定")
    else:
        print("段落密度稳定（结构性判据，符合预期）")


if __name__ == "__main__":
    main()
