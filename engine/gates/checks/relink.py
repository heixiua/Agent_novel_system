#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把内联的 gate 脚本路径改到 novel_engine：
  parents[2] → parents[3]（checks/ 比旧 tool_scripts/ 深一层）
  "02_数据" / "书库" → "02_书库"
只改路径常量行，不动逻辑。可重复运行（幂等）。
"""
from __future__ import annotations

import re
from pathlib import Path

D = Path(__file__).resolve().parent

changed = []
for p in sorted(D.glob("*.py")):
    if p.name == "relink.py":
        continue
    t = p.read_text(encoding="utf-8")
    orig = t
    # ROOT/SYS 定义里的 parents[2] → parents[3]
    t = re.sub(r'(ROOT|SYS|BOOKS|LIB)\s*=\s*Path\(__file__\)\.resolve\(\)\.parents\[2\]',
               r'\1 = Path(__file__).resolve().parents[3]', t)
    # sys.path.insert(0, str(ROOT / "01_代码" / "tool_scripts")) 之类 → 去掉或改为本目录
    t = t.replace('"01_代码" / "tool_scripts"', '"01_引擎" / "gates" / "checks"')
    t = t.replace('"01_代码", "tool_scripts"', '"01_引擎", "gates", "checks"')
    # 数据根：02_数据/书库 → 02_书库（两行写法和一行写法都处理）
    t = t.replace('ROOT / "02_数据" / "书库"', 'ROOT / "02_书库"')
    t = t.replace('SYS / "02_数据" / "书库"', 'SYS / "02_书库"')
    t = t.replace('ROOT/"02_数据"/"书库"', 'ROOT/"02_书库"')
    t = t.replace('SYS/"02_数据"/"书库"', 'SYS/"02_书库"')
    t = t.replace('"02_数据", "书库"', '"02_书库"')
    t = t.replace('"02_数据"/"书库"', '"02_书库"')
    if t != orig:
        p.write_text(t, encoding="utf-8")
        changed.append(p.name)

print(f"已改造 {len(changed)} 个脚本:")
for n in changed:
    print("  ", n)
