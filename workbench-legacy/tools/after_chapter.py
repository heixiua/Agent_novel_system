#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""after_chapter.py —— 写完一章后的自动化流水（照马良 workflow 的"做完交给你"）

## 马良的工作流原话
> 写作评审-示例：写一章 → 评审挑刺并把意见发回写手修改 → **设定跟着正文同步**，做完交给你。
> 续写并同步：按章纲续写下一章，**写完让章纲与正文对上**（随章的变化由档案员记进档案）。

关键：**写完不是结束，还要"同步"**。

## 我们这一条的现状（实测）
- 写完 → 跑 gate → 人看 → 改。**没有"同步"这一步。**
- `character_state.json` 是手填的，不是从正文抽的。
- 没有 `档案/` 目录。

## 这条流水做四件事（每件都只读不写正文）
1. **档案员**：从正文抽档案卡 → 写 `档案/第NN章.md`
2. **一致性核对**：档案 vs canon（时间/数值/在场）有冲突就列出
3. **判据验收**：跑 4 条判据（转折/悬空/段落/陈词）
4. **人抽读**：打印档案卡 + 判据结果，等人确认

**禁区**：本脚本不改正文、不改章纲、不改角色设定。只写 档案/。

用法：
  python after_chapter.py --book 我在南梁写死法 --chapter 1
  python after_chapter.py --book 我在南梁写死法 --chapter 1 --write-archive
"""
from __future__ import annotations
import argparse, json, pathlib, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
ENG = ROOT / "novel_engine_local" / "01_引擎"
CHECKS = ENG / "gates" / "checks"


def run_py(script: pathlib.Path, args: list[str], timeout=300):
    if not script.is_file():
        return None
    r = subprocess.run([sys.executable, "-X", "utf8", str(script)] + args,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--write-archive", action="store_true")
    a = ap.parse_args()
    bd = BOOKS / a.book
    n = a.chapter
    arch = bd / "档案" / f"第{n:02d}章.md"

    print(f"═══ 第 {n} 章 · 写后流水 ═══\n")

    # ── 1. 档案员 ──
    print("[1/4] 档案员")
    if arch.is_file():
        print(f"  档案已存在（{arch.stat().st_size}B），跳过。要重跑加 --force-archive")
    else:
        args = ["--book", a.book, "--chapter", str(n)]
        if a.write_archive:
            args.append("--write")
        out = run_py(HERE / "archivist.py", args, timeout=400)
        if out:
            # 只打印摘要，不刷屏
            lines = out.splitlines()
            head = [l for l in lines if l.startswith("===") or l.startswith("→")
                    or l.startswith("⚠") or l.startswith("已写")]
            for l in head:
                print("  " + l)
        else:
            print("  档案员脚本缺失")

    # ── 2. 一致性核对 ──
    print("\n[2/4] 一致性核对（档案 vs canon）")
    out = run_py(HERE / "archivist.py", ["--book", a.book, "--chapter", str(n), "--check"],
                 timeout=120)
    if out:
        try:
            d = json.loads(out)
            if d.get("missing"):
                print(f"  ✗ 档案缺节：{d['missing']}")
            if d.get("数值待确认"):
                print(f"  ! 数值账有「待确认」项")
            if d.get("冲突待确认"):
                print(f"  ! 与既有设定冲突 {len(d['冲突待确认'])} 条：")
                for x in d["冲突待确认"][:5]:
                    print(f"     {x[:90]}")
            if not any([d.get("missing"), d.get("数值待确认"), d.get("冲突待确认")]):
                print("  ✓ 档案结构完整，无待确认冲突")
        except Exception:
            print("  " + out[:300])

    # ── 2.5 生成后重复/矛盾代码校验（与 memory_guard 成对，代码闭环不靠 AI 自觉）──
    print("\n[2.5] 生成后重复/矛盾代码校验（vs 前章已发生事实）")
    out = run_py(HERE / "memory_verify.py", ["--book", a.book, "--chapter", str(n)], timeout=120)
    if out:
        for l in out.splitlines():
            if l.strip():
                print("  " + l)

    # ── 3. 判据验收 ──
    print("\n[3/4] 判据验收")
    ch_path = None
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = bd / "chapters" / name
        if p.is_file():
            ch_path = p; break
    if not ch_path:
        print("  找不到正文")
    else:
        for fn, label in [("turn_check.py", "转折率"),
                          ("style_baseline_check.py", "悬空设景"),
                          ("para_split_check.py", "段落密度"),
                          ("cliches_check.py", "认知动词+陈词")]:
            out = run_py(CHECKS / fn, ["--file", str(ch_path)], timeout=120)
            if not out:
                continue
            p1 = "P1: 1" in out
            p2 = "P2: 1" in out
            mark = "✗" if p1 else ("!" if p2 else "✓")
            # turn_check 的摘要行不含"汉字"，改用"叙述段"
            line = next((l for l in out.splitlines()
                         if "汉字" in l or "叙述段" in l), "")
            print(f"  {mark} {label}")
            if line:
                print(f"     {line.strip()}")
            # P1 时把关键提示也打出来
            if p1:
                for l in out.splitlines():
                    if l.strip().startswith("[P1]"):
                        print(f"     → {l.strip()[:100]}")

    # ── 4. 人抽读 ──
    print("\n[4/4] 人抽读（必须看）")
    if arch.is_file():
        md = arch.read_text(encoding="utf-8")
        # 打印"这一章实际发生了什么"+"待确认"
        import re
        m = re.search(r"## 这一章实际发生了什么\s*\n(.*?)(?=\n## )", md, re.S)
        if m:
            print("  【这一章实际发生了什么】")
            print("  " + m.group(1).strip()[:500].replace("\n", "\n  "))
        m2 = re.search(r"## 待确认\s*\n(.*?)(?=\n## |\Z)", md, re.S)
        if m2:
            print("\n  【待确认】")
            print("  " + m2.group(1).strip()[:300].replace("\n", "\n  "))
    print("\n  ⚠ 判据绿≠好文章。请确认：①档案记的对不对 ②这一章局面变了没有 ③有没有事实硬伤")

    print(f"\n产物：{arch if arch.is_file() else '（档案未生成）'}")


if __name__ == "__main__":
    main()
