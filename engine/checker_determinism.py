#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""检查器确定性自检（2026-11-26）

为什么：
  15:28:27 第1章跑出过一次「不可放行 exit=2」，两分钟后再跑同一份稿、同一个命令，
  又变成「可放行」。稿没动、卡没动——说明有检查器在同样输入下会给出不同判据。
  假红可以重跑，**假绿更危险**：P1 时有时无，人就会把它当噪声。
  这个工具对同一个（书, 章）把每个检查器跑 N 次，逐字比对输出；
  输出不一致 = 该检查器不确定，必须修，不许留在闸门里当判据。

用法：
    python 01_引擎\\checker_determinism.py --book <书> --chapter 1
    python 01_引擎\\checker_determinism.py --book <书> --chapter 1 --times 3
    python 01_引擎\\checker_determinism.py --book <书> --chapter 1 --only deadline,state

退出码：0 全部确定｜2 有检查器输出不稳定
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
GATES = HERE / "gates"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(GATES))

import gate as G  # noqa: E402


def run_once(tool: str, args: list[str]) -> tuple[str, int]:
    path = G.CHECKS / tool
    if not path.exists():
        path = HERE / tool
    if not path.exists():
        return "MISSING", -99
    r = subprocess.run([sys.executable, "-X", "utf8", str(path)] + args,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=180, cwd=str(G.ENGINE))
    out = (r.stdout or "") + (r.stderr or "")
    return out, r.returncode


def digest(out: str) -> str:
    # 去掉时间戳/毫秒/绝对路径里的临时痕迹，只比判据正文
    import re as _re
    norm = []
    for ln in out.splitlines():
        s = ln.strip()
        if not s:
            continue
        if _re.search(r"checked_at|timestamp|\bts\b|\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", s):
            continue
        s = _re.sub(r"\d{4}-\d{2}-\d{2}T[\d:.]+", "<T>", s)
        norm.append(s)
    return hashlib.md5("\n".join(norm).encode("utf-8")).hexdigest()[:10]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--times", type=int, default=2)
    ap.add_argument("--only", default="", help="逗号分隔的检查名，空=全部")
    a = ap.parse_args()

    only = {x.strip() for x in a.only.split(",") if x.strip()}
    cmds = [c for c in G.build_cmds(a.book, a.chapter) if not only or c[0] in only]
    bad, ok = [], 0
    print(f"[确定性] {a.book} 第{a.chapter}章｜{len(cmds)} 项 × {a.times} 次")
    for name, tool, tmpl in cmds:
        if not tool:
            continue
        args = [x.replace("{b}", a.book).replace("{c}", str(a.chapter))
                .replace("{f}", str(G.chapter_path(a.book, a.chapter) or "")) for x in tmpl]
        seen = []
        for _ in range(max(2, a.times)):
            out, rc = run_once(tool, args)
            seen.append((digest(out), rc, G.parse_counts(out), out))
        hs = {s[0] for s in seen}
        rcs = {s[1] for s in seen}
        if len(hs) > 1 or len(rcs) > 1:
            bad.append((name, tool, seen))
            print(f"  [不稳定] {name}｜{tool}｜输出 {len(hs)} 种，退出码 {rcs}")
        else:
            ok += 1
    for name, tool, seen in bad:
        print(f"\n--- {name} / {tool} ---")
        for k, s in enumerate(seen, 1):
            print(f"  第{k}次 exit={s[1]} counts={s[2]}")
            for ln in [x for x in s[3].splitlines() if x.strip()][-3:]:
                print(f"    | {ln.strip()[:110]}")
    print(f"\n确定 {ok} 项｜不稳定 {len(bad)} 项")
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
