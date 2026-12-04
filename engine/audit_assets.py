#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""audit_assets.py —— 旧系统资产差集审计：还有哪些功能没搬进新引擎。

为什么要有这个
--------------
2026-11-23 一天里连撞三次漏迁：
  1. `style_rules.py` 没搬 → 书1 声明的 ai_smell 从来没真跑过
  2. `dialogue_wall_check.py` 没搬 → 书1 第4章"对答墙 6 处"被当成可放行
  3. 书2 十八查里 6 个检查器没搬 → 配置写了 18 项、实际只跑 13 项

三次同一个根因：**靠人记得搬**。人记不住，就得让机器记得。

它做的事
--------
扫两个旧系统的 tool_scripts，和新引擎的全部 py 做文件名差集，输出：
  · 未迁 —— 旧系统有、新引擎没有（这才是"遗落"）
  · 已迁 —— 两边都有
  · 自研 —— 新引擎有、旧系统没有（gate.py 这类新建的）
并给「未迁」按体积排序，大的先看：体积大通常意味着逻辑重、丢了更疼。

用法
----
  python audit_assets.py                # 打印
  python audit_assets.py --write        # 同时写 07_资料\旧系统资产盘点_自动.md
  python audit_assets.py --strict       # 有未迁项时返回 1（可挂进收工闸门）

注意：同名不代表同版本。已迁清单只说明"名字有了"，内容是否同步要另看 md5。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE  # engine/ 本身（原来写成 HERE.parent=工作区根，再拼 "01_引擎" 扫到空）
# 2026-12-04：原来直接用 PATHS 却没 import（启动即 NameError），
# 且扫的是旧结构 "01_引擎/**/*.py"（目录重排后为空）。统一走 paths.PATHS。
sys.path.insert(0, str(ENGINE))
from paths import PATHS  # noqa: E402

OUT = PATHS.corpus / "旧系统资产盘点_自动.md"

# 旧系统（迁移来源）。改了目录结构就在这里加一行。
# 2026-12-04：旧系统目录已不在原位置（D:\桌面\xdf 下没有 Agent_novel_system）。
# 现在支持用 engine/config/legacy_sources.json 覆盖；配置缺失且目录不存在时，
# main() 会明确判「无对照源 → 审计无效」，不再打印 0 个未迁的假绿。
OLD_SYSTEMS = {
    "A_书1来源": Path(r"D:\桌面\xdf\Agent novel\Agent_novel_system\01_代码\tool_scripts"),
    "B_书2来源": Path(r"D:\桌面\xdf\novel_2\Agent_novel_system\01_代码\tool_scripts"),
}
CFG_LEGACY = PATHS.config / "legacy_sources.json"
if CFG_LEGACY.is_file():
    try:
        raw = json.loads(CFG_LEGACY.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw:
            OLD_SYSTEMS = {str(k): Path(str(v)) for k, v in raw.items()}
    except Exception as e:  # 配置坏了要吼，不许静默回退
        print(f"[warn] {CFG_LEGACY} 解析失败：{e}", file=sys.stderr)

# 不计入差集的：迁移工具、临时文件、备份
IGNORE = {"relink.py", "relink2.py", "audit_assets.py"}


def md5(p: Path) -> str:
    try:
        return hashlib.md5(p.read_bytes()).hexdigest()[:8]
    except Exception:
        return ""


def scan_new() -> dict[str, Path]:
    """新引擎里所有 py（engine/ 全域，不含书稿与归档）。"""
    out = {}
    for p in ENGINE.rglob("*.py"):
        if "__pycache__" in str(p) or p.name in IGNORE:
            continue
        out.setdefault(p.name, p)   # 同名只留一份（checks/ 与 gates/ 根可能各有一份）
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()

    new = scan_new()
    lines = [f"# 旧系统资产差集（自动生成 {datetime.now():%Y-%m-%d %H:%M}）", ""]
    pending_total = 0

    sources = [(tag, d) for tag, d in OLD_SYSTEMS.items() if d.is_dir()]
    if not sources:
        # 没有任何旧系统目录 = 无从对照。这时打 "未迁 0 个" 是假绿，
        # 会让人以为「全搬完了」，所以直接判审计无效并返回 2。
        msg = (
            "[无法审计] 旧系统目录一个都不存在，差集不能当「无漏迁」。\n"
            + "\n".join(f"  - {tag}: {d}" for tag, d in OLD_SYSTEMS.items())
            + f"\n把真实路径写进 {CFG_LEGACY}（JSON: {{\"来源名\": \"路径\"}}）后再跑。"
        )
        print(msg)
        print(f"\n新引擎现有脚本 {len(new)} 个（未与旧系统比对）")
        if a.strict:
            print("\n[strict] 无对照源，返回 2", file=sys.stderr)
        return 2

    for tag, d in sources:
        if not d.is_dir():
            lines.append(f"## {tag} —— 目录不存在，跳过：{d}")
            continue
        old = {p.name: p for p in d.glob("*.py")
               if p.name not in IGNORE and not p.name.startswith(".tmp")}
        pending = sorted((p for n, p in old.items() if n not in new),
                         key=lambda p: -p.stat().st_size)
        migrated = sorted(n for n in old if n in new)
        pending_total += len(pending)

        lines.append(f"## {tag}")
        lines.append(f"旧 {len(old)} 个｜已迁 {len(migrated)}｜**未迁 {len(pending)}**")
        lines.append("")
        if pending:
            lines.append("### 未迁（旧系统有、新引擎没有）")
            lines.append("")
            lines.append("| 脚本 | 字节 |")
            lines.append("|---|---|")
            for p in pending:
                lines.append(f"| `{p.name}` | {p.stat().st_size} |")
            lines.append("")
        if migrated:
            diff = [n for n in migrated if md5(old[n]) != md5(new[n])]
            lines.append(f"### 已迁 {len(migrated)} 个")
            lines.append("")
            lines.append("、".join(f"`{n}`" for n in migrated))
            lines.append("")
            if diff:
                lines.append(f"**同名不同内容 {len(diff)} 个**（可能是新引擎改过，也可能是旧系统又更新了，需人判）：")
                lines.append("")
                lines.append("、".join(f"`{n}`" for n in diff))
                lines.append("")

    selfmade = sorted(n for n in new if not any(
        (d / n).exists() for d in OLD_SYSTEMS.values() if d.is_dir()))
    lines.append(f"## 新引擎自研 {len(selfmade)} 个")
    lines.append("")
    lines.append("、".join(f"`{n}`" for n in selfmade))
    lines.append("")
    lines.append("---")
    lines.append(f"**未迁合计 {pending_total} 个。** "
                 f"这个数不为 0 之前，旧系统不能删——每删一个目录就丢一批功能。")

    text = "\n".join(lines)
    print(text)
    if a.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text, encoding="utf-8")
        print(f"\n已写入 {OUT}")
    if a.strict and pending_total:
        print(f"\n[strict] 未迁 {pending_total} 个，返回 1", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
