# -*- coding: utf-8 -*-
"""开源收口最小验收（dsh-loop feature 契约 → 失败测试）。

判定 4 条契约出口，缺任一即 FAIL（exit 1）：
1. README 主线声明 C3 定位与 onebrain / P2 旁注 / human_ok 主路径
2. README 明确划出「实验区」并标注多节点 / AM / AQ / production 等已证伪或仅实验
3. 存在可复跑的 5 分钟主路径 Demo 文档（草稿 → P2 旁注 → 终审勾选 → human_ok 放行）
4. 上线前检查清单 5 项状态不是「未开始」（至少进入执行或有逐项证据）
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
readme = (ROOT / "README.md").read_text(encoding="utf-8")
checklist = (ROOT / "docs/notes/上线前检查清单_20261206.md").read_text(encoding="utf-8")
demo = ROOT / "docs/release/最小演示_5分钟主路径.md"

checks: list[tuple[str, bool, str]] = []
checks.append((
    "README 主线 C3/onebrain/P2/human_ok",
    all(k in readme for k in ("C3", "onebrain", "旁注", "human_ok")),
    "README 须声明 C3 定位与主路径四要素",
))
checks.append((
    "README 实验区标注（多节点/AM/AQ/production 仅实验）",
    ("实验区" in readme) and all(k in readme for k in ("多节点", "AM", "AQ", "production")),
    "README 须把已证伪路径收进明确实验区，防止新用户误入",
))
checks.append((
    "5 分钟主路径 Demo 文档存在",
    demo.is_file() and "human_ok" in demo.read_text(encoding="utf-8"),
    f"缺 {demo.relative_to(ROOT)} 或未含 human_ok 放行步骤",
))
checks.append((
    "上线前检查清单不是「未开始」",
    "状态：**未开始**" not in checklist,
    "清单须进入执行/完成并附证据路径",
))

failed = 0
for name, ok, hint in checks:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" — {hint}"))
    failed += 0 if ok else 1
print(f"\n结果：{len(checks) - failed}/{len(checks)} 通过")
sys.exit(1 if failed else 0)
