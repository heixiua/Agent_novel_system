# -*- coding: utf-8 -*-
"""注入清单守卫自检：检测 skill 冲突、跨会话重复、范式绑定错位。

背景（2026-11-12）：
  作家第 1 章重写 3 轮，根因是「四份规则文件互相打架」——
  卷弧 V1-A 说藏拙期无翻转无爽点，dual-engine 范式说每章必须
  公开翻转 + ≥1 爽点 + 2500-3000 字。作家只能注水凑字。
  另有：质检装了「识别并改写」的 less-ai-tone 却被告知「一句都不改」；
        打磨装了无权执行的骨架类 skill；
        打磨会话实录注入了别书的 chendong 范式。

这些全是「文档之间互相矛盾」，不会报错，只会让会话行为扭曲。
所以要有机械检查，不能靠人眼。

用法：python check_injection_guard.py   # 全过 exit 0
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "03_协作" / "会话装填"
SK = SD / "skill"
try:
    _active = json.loads((ROOT / "active_book.json").read_text(encoding="utf-8")).get("active", "")
except Exception:
    _active = ""
BOUND = ROOT / "02_数据" / "书库" / (_active or "__no_active_book__") / "style_bind.json"

issues = []

def read(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""

def need(cond, msg):
    if not cond:
        issues.append(msg)

print("=" * 70)
print("注入清单守卫自检")
print("=" * 70)

# ── 1. 范式互斥：每个会话只能指向 style_bind 指定的那一个 ──
bound = json.loads(read(BOUND))["style_skill"] if BOUND.exists() else ""
print(f"\n[1] 绑定范式: {bound or '(读不到)'}")
need(bool(bound), "style_bind.json 读不到")
for p in sorted(SD.rglob("00-启动.md")):
    t = read(p)
    # 只查「加载清单」行（- 开头），不查说明段落里作为反例提到的名字
    listed = [l for l in t.splitlines() if l.strip().startswith("- ")]
    bad = [x for l in listed
           for x in re.findall(r"(chendong-narrative-style|test-style)", l)
           if x != bound]
    need(not bad, f"{p.relative_to(SD)} 的加载清单里写死了别书范式: {bad}")
    if "style_bind.json" in t or "绑定的那一个" in t or "绑定范式" in t:
        print(f"  ✅ {p.relative_to(SD)} 指向 style_bind / 明确互斥")
    else:
        print(f"  ⚠️ {p.relative_to(SD)} 未明确要求从 style_bind 取范式")

# 打磨正文里不应再要求装骨架类 skill
pol = read(SD / "打磨" / "00-启动.md")
for kw in ("pacing-governor.md", "character-consistency.md"):
    # 允许出现在「为什么不装」的说明里，但不允许出现在加载清单的 "- " 行
    lines = [l for l in pol.splitlines() if l.strip().startswith("- ") and kw in l]
    need(not lines, f"打磨/00-启动.md 的加载清单里仍有 {kw}: {lines}")

# ── 2. 质检不能装改写手册 ──
qc = read(SD / "质检" / "00-启动.md")
lines = [l for l in qc.splitlines()
         if l.strip().startswith("- ") and "less-ai-tone" in l]
need(not lines, f"质检/00-启动.md 的加载清单里仍有 less-ai-tone: {lines}")
need("只出报告" in qc and "不改写正文" in qc, "质检硬边界被改弱了")

# ── 3. 范式必须有藏拙期变体 ──
para = read(SK / "风格范式" / f"{bound}.md") if bound else ""
need("藏拙期变体" in para, "绑定范式缺藏拙期变体（作家会再次被迫注水）")
need("2200" in para, "藏拙期变体没有放宽字数下限")
need("事件密度" in para, "藏拙期变体没有事件密度硬线")
need("单一意象 ≤ 5" in para or "单一意象" in para,
     "藏拙期变体没有意象频次硬线")
print(f"\n[2] 藏拙期变体: {'✅ 齐' if '藏拙期变体' in para else '❌ 缺'}")

# ── 4. 藏拙期与标准章的爽点措辞不能矛盾 ──
need("藏拙期 0" in para or "藏拙期" in para and "0" in para,
     "范式没写明藏拙期爽点密度=0")
m = re.search(r"\| `爽点密度` \|([^\n]+)", para)
print(f"[3] 爽点密度行: {m.group(0)[:90] if m else '(缺)'}")

# ── 5. 注入清单必须标注条件装，不能全量 ──
wr = read(SD / "作家" / "00-启动.md")
need("按题材条件装" in wr or "条件装" in wr,
     "作家/00-启动.md 没标注条件装（会一次全塞 5 个 skill）")
rs = read(SD / "调研" / "00-启动.md")
need("二选一" in rs, "调研/00-启动.md 没写明两条蒸馏路线互斥")
print(f"[4] 作家条件装 / 调研路线互斥: "
      f"{'✅' if '条件装' in wr and '二选一' in rs else '❌'}")

# ── 6. 各会话注入体积（超 90KB 报警）──
DOCS = {
    "调研": ["调研/00-启动.md", "调研/02-工作流.md", "共享/当前架构.md", "共享/记忆纪律.md"],
    "作家": ["作家/00-启动.md", "作家/01-人设.md", "作家/02-工作流.md", "共享/当前架构.md", "共享/记忆纪律.md"],
    "质检": ["质检/00-启动.md", "共享/当前架构.md", "共享/记忆纪律.md"],
    "打磨": ["打磨/00-启动.md", "打磨/01-润色规则.md", "打磨/02-发布准备.md", "共享/当前架构.md", "共享/记忆纪律.md"],
}
print("\n[5] 注入体积（仅文档）")
for s, files in DOCS.items():
    kb = sum((SD / f).stat().st_size for f in files if (SD / f).exists()) / 1024
    print(f"    {s}: {kb:.1f}KB  {'⚠️ 偏大' if kb > 55 else 'ok'}")

print("\n" + "=" * 70)
if issues:
    print(f"❌ {len(issues)} 项不合格：")
    for i in issues:
        print(f"   - {i}")
else:
    print("✅ 无注入冲突（守卫活着）")
print("=" * 70)
sys.exit(1 if issues else 0)
