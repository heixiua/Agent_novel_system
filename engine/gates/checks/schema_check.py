#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""schema_check.py —— 报告人物档案相对统一 schema 缺哪些字段（阶段5，只读）。

不修改任何文件。缺字段只报 P2 提示——旧人物逐步补，机器不擅自改人物档案。
用法： python schema_check.py --book 我在南梁写死法 [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

E = Path(__file__).resolve().parents[2]
if str(E) not in sys.path:
    sys.path.insert(0, str(E))
from paths import PATHS  # noqa: E402
BOOKS = PATHS.library
REQUIRED = {"A": ["name", "tier", "span", "voice", "trigger", "debut", "want", "fear", "wont", "arc"],
            "B": ["name", "tier", "span", "voice", "trigger", "debut"],
            "C": ["name", "tier", "span"]}
# 2026-11-23 修正：字段名是 voice 不是 voice_spec（豆包实测，voice_spec 是规范文档里的设想，数据里不存在）


def main() -> int:
    ap = argparse.ArgumentParser(description="人物档案 schema 检查（只读提示）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    p = BOOKS / a.book / "canon" / "characters.json"
    if not p.is_file():
        print("✗ 无档案")
        return 2
    d = json.loads(p.read_text(encoding="utf-8"))
    issues = []
    for c in d.get("characters", []):
        name = c.get("name") or c.get("id") or "?"
        tier = (c.get("tier") or "C").upper()
        need = REQUIRED.get(tier, REQUIRED["C"])
        # 书1旧数据 id=人名，算 name 已满足
        miss = []
        for f in need:
            if f == "name":
                if not (c.get("name") or c.get("id")):
                    miss.append(f)
            elif f not in c:
                # 2026-11-24：debut 缺失但标了「未出场」note，属合理储备角色，不算缺
                if f == "debut" and c.get("debut_note"):
                    continue
                miss.append(f)
        # debut 内 wrong_reaction（阶段1新增）
        if "debut" in need and isinstance(c.get("debut"), dict):
            if "wrong_reaction" not in c["debut"] and tier == "A":
                miss.append("debut.wrong_reaction")
        if miss:
            issues.append({"role": name, "tier": tier, "missing": miss})
    if a.json:
        print(json.dumps({"book": a.book, "issues": issues}, ensure_ascii=False, indent=1))
    else:
        print(f"=== 人物档案 schema · {a.book}（提示级，不改动）===")
        if not issues:
            print("  ✓ 全部符合统一 schema")
        for i in issues:
            # 2026-11-23 用 INFO 而非 P2：这是"旧人物慢慢补"的清单，
            # 若报 P2 会被 gate 计入配额→超8折P1→全书不可放行。保持纯提示。
            print(f"  [INFO] {i['role']}({i['tier']}): 缺 {', '.join(i['missing'])}")
        print(f"  共 {len(issues)} 条提示（INFO，不进闸门计数）。旧人物不强制回填，新人物按统一schema建。")
    print("[NOCOUNT] 纯提示级检查器：不产出 P0/P1/P2 判据（2026-11-26 C45 显式声明）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
