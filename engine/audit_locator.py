#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""audit_locator.py —— 「取稿只许走一个入口」的棘轮（2026-11-26 C37 收口）。

病根回顾：取稿表曾抄在十几个检查器里，各写各的顺序。第1章撤封后稿落在
`chapters/第01章/第01章.md`，闸门看得见、18 个检查器齐喊「缺正文」→ 18 条假 P1。
AI 修完这一批，下一个写检查器的人（或下一个会话）还会再抄一份 —— 靠人记不住的，
就把判据写成代码：**凡自拼 chapters 正文路径、又不 import chapter_locator 的，直接列出来。**

用法：
    python 01_引擎\\audit_locator.py            # 列清单；有未登记的 = exit 2
    python 01_引擎\\audit_locator.py --quiet    # 只报数（selfcheck 用）
    python 01_引擎\\audit_locator.py --list     # 打印豁免登记表（人读）

判定与豁免（2026-11-26 C53 改）：
  · 命中 = 出现 `chapters` 且同行有「第{n}章」这类章号拼装（含 f-string 与 Path 拼接）；
  · 已 import chapter_locator 的视为已收口（文件里剩余的多是「整本书扫描 / 归档操作」）；
  · 其余必须在 **03_配置\\locator_exempt.json** 登记（id / file / reason / signed_by / date），
    **豁免不许再写在代码里**：本文件自己出现内联 `ALLOW = {...}` 直接报错，
    登记件里任何一条缺理由或缺签批也直接报错（exit 2）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
EXEMPT_JSON = ROOT / "03_配置" / "locator_exempt.json"
SCAN_DIRS = [ENGINE / "gates" / "checks", ENGINE]

# 豁免登记件的必填键：少一个就等于「豁免无理由」
REQUIRED_FIELDS = ("id", "file", "reason", "signed_by", "date")

# 一行里出现 chapters 且拼了章号 = 嫌疑
PAT = re.compile(r'chapters["\']?\s*/|chapters/第|"chapters"\s*/')

# 代码内联豁免的痕迹（本文件里出现即报错）
INLINE_ALLOW = re.compile(r'^\s*ALLOW\s*=\s*\{', re.M)


def load_exemptions(path: Path = EXEMPT_JSON) -> tuple[dict, list]:
    """读豁免真源。返回 ({文件名: 登记条目}, [问题清单])。

    这里刻意做成「读文件、不内联」：登记理由要能被 grep 到、能被签批，而不是散在某个 py 里。
    """
    problems: list[str] = []
    if not path.is_file():
        return {}, [f"豁免登记件缺失：{path}（豁免只许登记在这里，不许写回代码）"]
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {}, [f"豁免登记件读不动（{type(e).__name__}: {e}）：{path}"]
    rows = d.get("exemptions") or []
    allow: dict = {}
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            problems.append(f"豁免无理由：第{i}条不是对象")
            continue
        miss = [k for k in REQUIRED_FIELDS if not str(r.get(k) or "").strip()]
        if miss:
            tag = r.get("file") or r.get("id") or "第%d条" % i
            problems.append(f"豁免无理由：{tag} 缺 {','.join(miss)}"
                            f"（id/file/reason/signed_by/date 五样缺一不许豁免）")
            continue
        f = str(r["file"]).strip()
        if f in allow:
            problems.append(f"豁免重复登记：{f}")
            continue
        allow[f] = r
    return allow, problems


def scan() -> dict:
    hits: list[dict] = []
    allow, problems = load_exemptions()

    # 代码内生新增豁免 = 违规（这一条就是防「下次有人图省事写个 dict」）
    try:
        self_txt = Path(__file__).read_text(encoding="utf-8")
        if INLINE_ALLOW.search(self_txt):
            problems.append("代码内硬编码豁免：本文件仍留着内联 ALLOW 字典"
                            "（豁免只许登记在 03_配置/locator_exempt.json）")
    except OSError:
        problems.append("读不到本文件，无法核对是否内联豁免")

    files = []
    for d in SCAN_DIRS:
        if d.is_dir():
            files += sorted(p for p in d.glob("*.py"))
    for p in files:
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if p.name in allow or "chapter_locator" in t:
            continue
        lines = []
        for ln, l in enumerate(t.splitlines(), 1):
            s = l.strip()
            if s.startswith("#") or not PAT.search(l):
                continue
            if "第{" in l or "第{n" in l or "第*章" in l or "第??章" in l:
                lines.append(ln)
        if lines:
            hits.append({"file": p.name, "lines": lines})
    return {"hits": hits, "allow": len(allow), "problems": problems}


def main() -> int:
    ap = argparse.ArgumentParser(description="取稿入口棘轮")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--list", action="store_true", help="打印豁免登记表")
    a = ap.parse_args()
    r = scan()
    if a.list:
        allow, problems = load_exemptions()
        print(f"豁免登记件：{EXEMPT_JSON}｜{len(allow)} 条")
        for k, v in allow.items():
            print(f"  {v['id']}  {k}  [{v['date']} {v['signed_by']}] {v['reason']}")
        for q in problems:
            print("  ✗", q)
        return 2 if problems else 0
    if not a.quiet:
        print(f"取稿入口棘轮：未登记自拼路径 {len(r['hits'])} 个文件｜已登记豁免 {r['allow']}")
        for q in r["problems"]:
            print(f"  ✗ {q}")
        for h in r["hits"]:
            print(f"  ✗ {h['file']} 行 {', '.join(str(x) for x in h['lines'][:8])}"
                  f"（改为 from chapter_locator import locate，或登记进 03_配置/locator_exempt.json）")
        if not r["hits"] and not r["problems"]:
            print("  ✓ 全部走统一入口")
    return 2 if (r["hits"] or r["problems"]) else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
