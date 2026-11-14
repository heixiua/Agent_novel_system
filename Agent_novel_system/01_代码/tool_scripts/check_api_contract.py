# -*- coding: utf-8 -*-
"""novel_api 自检：parser / dispatch / args 三方一致性。

## 为什么要这个

2026-11-11 连续踩了三个同类坑：
  1. 删 extract 分支时误删 --confirm-name → delete-book 报 args.confirm 不存在
  2. job-log 的 parser 是 --job-id，dispatch 写成 args.id → AttributeError
  3. init-book 有 parser 但 dispatch 缺失 → 调用后静默返回 None（无输出）

这一类错误编译期查不出来（Python 动态属性），运行时才炸，
而且是「点了没反应」这种最难排查的症状。

## 用法
  python check_api_contract.py          # 自检，失败退出码 1
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

P = Path(__file__).resolve().parent / "novel_api.py"


def main() -> int:
    if not P.exists():
        print(f"找不到 {P}")
        return 1
    src = P.read_text(encoding="utf-8")

    # ── 1. parser 定义 ──
    parsers = {}   # cmd -> set(dest)
    for m in re.finditer(r'p = sub\.add_parser\("([\w-]+)"(.*?)(?=\n    p = sub\.add_parser|\n    args = ap\.parse_args)', src, re.S):
        cmd, body = m.group(1), m.group(2)
        dests = set()
        for a in re.finditer(r'add_argument\(\s*"(--?[\w-]+)"', body):
            dests.add(a.group(1).lstrip("-").replace("-", "_"))
        parsers[cmd] = dests

    # ── 2. dispatch 分支 ──
    dispatched = set(m.group(1) for m in
                     re.finditer(r'if args\.cmd == "([\w-]+)":', src))

    # ── 3. 每个 dispatch 分支里用到的 args.X ──
    # 按 if args.cmd == "x": 切块
    #
    # 2026-11-11 修：原来直接对原文跑正则，把**注释里的旧代码**也算进去了
    # （例如「这里写成 args.confirm → AttributeError」这种说明性注释），
    # 导致明明修好了还报错。现在先剥掉注释行再扫。
    blocks = {}
    parts = re.split(r'if args\.cmd == "([\w-]+)":', src)
    for i in range(1, len(parts) - 1, 2):
        cmd = parts[i]
        body = parts[i + 1]
        # 到下一个 if args.cmd / except 为止
        body = re.split(r'\n        if args\.cmd ==|\n    except', body)[0]
        # 剥掉注释行（含行尾注释）
        code_lines = []
        for ln in body.splitlines():
            s = ln.lstrip()
            if s.startswith("#"):
                continue
            # 去掉行尾注释（简单处理：不在引号内的 #）
            if "#" in ln:
                q = 0
                cut = len(ln)
                for j, ch in enumerate(ln):
                    if ch in "\"'":
                        q = 1 - q
                    elif ch == "#" and q == 0:
                        cut = j
                        break
                ln = ln[:cut]
            code_lines.append(ln)
        clean = "\n".join(code_lines)
        blocks[cmd] = set(re.findall(r'\bargs\.([a-z_][a-z0-9_]*)', clean))

    problems = []

    # 检查 A：有 parser 无 dispatch
    for cmd in sorted(set(parsers) - dispatched):
        problems.append(f"【无 dispatch】{cmd}：有 parser 但 dispatch 缺失，"
                        f"调用后静默返回 None")

    # 检查 B：dispatch 用了 parser 没定义的参数
    for cmd in sorted(dispatched & set(parsers)):
        used = blocks.get(cmd, set())
        defined = parsers[cmd]
        missing = used - defined - {"cmd"}
        if missing:
            problems.append(
                f"【参数名不符】{cmd}：dispatch 用 "
                f"{', '.join('args.' + x for x in sorted(missing))}，"
                f"但 parser 只定义了 {', '.join('--' + d.replace('_', '-') for d in sorted(defined))}")

    # ── 4. 报告 ──
    print(f"parser {len(parsers)} 个 / dispatch {len(dispatched)} 个")
    print(f"一致的分支 {len(dispatched & set(parsers))} 个\n")

    if problems:
        print(f"❌ 发现 {len(problems)} 个契约问题：\n")
        for p in problems:
            print(f"  {p}")
        print("\n修法：让 dispatch 的 args.X 与 parser 的 --x-y 一致；")
        print("      有 parser 就必须有对应 dispatch。")
        return 1

    print("✅ parser / dispatch / args 三方一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
