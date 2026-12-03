#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第二轮改造：把检查脚本里的旧书库内部子路径映射到 novel_engine 新结构。
  02_正文 → chapters
  04_规则 → canon
  03_记忆库 → canon
  05_追踪库 → evidence
  01_大纲与规划 → outlines
  00_元数据 → outlines/00_元数据
  03_协作/交接 → （引擎根）/03_配置 附近；这里映射到 ledger 所在

只替换路径字符串字面量，不动逻辑。幂等。
"""
from __future__ import annotations

from pathlib import Path

D = Path(__file__).resolve().parent
# 长路径先替换，避免短路径先命中造成嵌套错误
MAPPING = [
    ("00_元数据", "outlines/00_元数据"),  # 最长/最具体先
    ("01_大纲与规划", "outlines"),
    ("02_正文", "chapters"),
    ("03_记忆库", "canon"),
    ("04_规则", "canon"),
    ("05_追踪库", "evidence"),
]

changed = []
for p in sorted(D.glob("*.py")):
    if p.name in ("relink.py", "relink2.py"):
        continue
    t = p.read_text(encoding="utf-8")
    orig = t
    # 幂等守卫：已改造过的脚本（含 "02_书库" 且无旧子路径）直接跳过
    if "01_大纲与规划" not in t and "02_正文" not in t and "03_记忆库" not in t \
       and "04_规则" not in t and "05_追踪库" not in t and "00_元数据" not in t:
        continue
    for old, new in MAPPING:
        # 精确替换：路径片段出现在 / 或引号或 ROOT/ 之后、且后面跟 / 或 " 或 )
        # 用负向断言避免二次替换（new 里含 old 时，如 00_元数据 → outlines/00_元数据）
        import re
        pattern = re.compile(r'(?<![/\w])' + re.escape(old) + r'(?=[/"\')])')
        t = pattern.sub(new, t)
    # 04_调研/03_协作 这些是书库外的，脚本用 ROOT/ 定位； novel_engine 没有同名目录
    # 保留原样（它们的证据检查会降级为 P2 或缺省，不影响主检）
    if t != orig:
        p.write_text(t, encoding="utf-8")
        changed.append(p.name)
print(f"二轮改造 {len(changed)} 个:")
for n in changed:
    print("  ", n)
