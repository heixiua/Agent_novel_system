#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""资产盘点（2026-11-24 出资人裁定，补回被误删的 inventory.py/inventory2.py/para_stats.py）

四个能力，全部由文件真源算出，不写死数字：
  ① py 总数与分类（闸门检查器 / 支撑库 / 独立CLI / 无入口零引用）
  ② 引用计数与孤儿识别（谁被 import/被 subprocess 调用；零引用＝孤儿）
  ③ 临时/备份区清单（99_临时 与 98_归档 各子区文件数/体积）
  ④ 两书注入件数核对（CTX_FILES 各岗件数 + 缺/薄）

接进 scheduler --audit-all：每轮出一份，写到运行日志目录/asset_inventory_YYYYMMDD.md。
CLI:
  python asset_inventory.py                 # 打印到 stdout
  python asset_inventory.py --save          # 另存运行日志目录/asset_inventory_YYYYMMDD.md
  python asset_inventory.py --json          # JSON 输出
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
CHECKS = HERE / "gates" / "checks"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CHECKS))

from paths import PATHS, log_dir  # noqa: E402

# 书库/配置走 paths 唯一出口（旧布局已迁移到 library/ 与 engine/config/）
BOOKS = PATHS.library
CONFIG = PATHS.books_json

# 运行日志目录：MOAN_LOG_DIR > DATA_DIR/logs > storage/logs（见 paths.log_dir）
LOGDIR = log_dir()

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _cfg() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def _gate_spec() -> dict:
    """从 gate.py 取检查名→脚本名注册表（不写死 23 项）。gate.py 在 gates/ 下。"""
    try:
        sys.path.insert(0, str(HERE / "gates"))
        import gate
        return {name: (spec[0] or "") for name, spec in gate.CHECK_SPEC.items()}
    except Exception as e:
        print(f"[warn] gate 注册表读取失败：{e}", file=sys.stderr)
        return {}


def all_py() -> list[Path]:
    """只盘 01_引擎 —— 归档区里的退场工具不算在役资产（2026-11-24 口径）。"""
    return sorted(p for p in (HERE).rglob("*.py") if "__pycache__" not in p.parts)


def has_main(p: Path) -> bool:
    try:
        t = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(re.search(r"__name__\s*==\s*[\"']__main__[\"']", t))


def py_classification(pys: list[Path]) -> dict:
    spec = _gate_spec()
    gate_scripts = {s for s in spec.values() if s}
    gate_names = set(spec)
    classes = {"gate_checker": [], "cli": [], "support": [], "orphan_zero_ref": []}
    for p in pys:
        if p.name in gate_scripts or p.stem in gate_names:
            classes["gate_checker"].append(p.name)
        elif has_main(p):
            classes["cli"].append(p.name)
        else:
            classes["support"].append(p.name)
    return classes


def reference_counts(pys: list[Path]) -> dict:
    """统计每个 py 被多少 py 文件以 import 或字符串形式引用。"""
    stems = {p.stem for p in pys}
    names = {p.name for p in pys}
    counts = Counter()
    for p in pys:
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for stem in stems:
            if stem == p.stem:
                continue
            # import xxx / import a, xxx / from xxx / 'xxx.py' / "xxx.py" / subprocess
            if re.search(r"\bimport\s+[\w,\s]*" + re.escape(stem) + r"\b", t) or \
               re.search(r"\bfrom\s+" + re.escape(stem) + r"\b", t) or \
               (stem + ".py") in t:
                counts[stem] += 1
    return counts


def temp_backup_inventory() -> list[dict]:
    rows = []
    for sub in ("99_临时", "98_归档"):
        base = ENGINE / sub
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.is_dir():
                files = list(child.rglob("*"))
                files = [f for f in files if f.is_file()]
                size = sum(f.stat().st_size for f in files)
                rows.append({"area": sub, "name": child.name, "files": len(files),
                             "kb": round(size / 1024, 1)})
            else:
                rows.append({"area": sub, "name": child.name, "files": 1,
                             "kb": round(child.stat().st_size / 1024, 1)})
    return rows


def injection_counts() -> list[dict]:
    """两书各岗注入件数核对：CTX_FILES 件数 + 缺/薄（复用 inject_audit 判据）。"""
    from roles import CTX_FILES
    try:
        import inject_audit as ia
        judge = ia.judge
    except Exception:
        judge = None
    rows = []
    cfg = _cfg()
    for book in cfg["books"]:
        bd = BOOKS / book
        for role, files in CTX_FILES.items():
            miss = thin = 0
            for rel in files:
                p = bd / rel.replace("{vol}", "1")
                if judge:
                    mark, _ = judge(p, rel.replace("{vol}", "1"))
                    if mark == "✗ 缺":
                        miss += 1
                    elif mark == "⚠ 薄":
                        thin += 1
                elif not p.is_file():
                    miss += 1
            rows.append({"book": book, "role": role, "declared": len(files),
                         "miss": miss, "thin": thin})
    return rows


def build_report() -> dict:
    pys = all_py()
    cls = py_classification(pys)
    ref = reference_counts(pys)
    # 孤儿：无 __main__ 且零引用（且非闸门检查器）
    gate_scripts = set(cls["gate_checker"])
    orphans = sorted(p.stem for p in pys
                     if not has_main(p) and ref.get(p.stem, 0) == 0
                     and p.stem not in gate_scripts and p.name not in gate_scripts)
    # 「未接链CLI」：有 __main__ 但从不被任何脚本/链调用（含零引用工具口径）
    cli_unchained = sorted(p.stem for p in pys
                           if has_main(p) and ref.get(p.stem, 0) == 0
                           and p.stem not in gate_scripts and p.name not in gate_scripts)
    spec = _gate_spec()
    return {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "py_total": len(pys),
        "gate_profile_items": len(_cfg().get("check_profile", [])),
        "gate_registered_scripts": len(set(spec.values()) - {""}),
        "classes": cls,
        "orphans": orphans,
        "cli_unchained": cli_unchained,
        "temp_backup": temp_backup_inventory(),
        "injection": injection_counts(),
    }


def fmt(rep: dict) -> str:
    L = []
    L.append(f"=== 资产盘点 · {rep['ts']} ===")
    L.append(f"① py 总数 = {rep['py_total']}")
    L.append(f"   闸门检查器 = {len(rep['classes']['gate_checker'])}"
             f"（check_profile 声明 {rep['gate_profile_items']} 项 / gate 注册脚本 {rep['gate_registered_scripts']}）")
    L.append(f"   独立CLI(有__main__,非闸门) = {len(rep['classes']['cli'])}")
    L.append(f"   支撑库(无入口) = {len(rep['classes']['support'])}")
    L.append(f"② 孤儿(无入口且零引用) = {len(rep['orphans'])}")
    L.append("   " + "、".join(rep["orphans"]))
    L.append(f"   未接链CLI(有__main__但零调用) = {len(rep['cli_unchained'])}")
    L.append("   " + "、".join(rep["cli_unchained"]))
    L.append("③ 临时/备份区清单：")
    for r in rep["temp_backup"]:
        L.append(f"   {r['area']}/{r['name']}  文件={r['files']}  {r['kb']}KB")
    L.append("④ 两书注入件数核对（岗/声明/缺/薄）：")
    for r in rep["injection"]:
        L.append(f"   {r['book']} {r['role']:10s} 声明{r['declared']:2d} 缺{r['miss']} 薄{r['thin']}")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="资产盘点：py分类/孤儿/临时区/注入件数")
    ap.add_argument("--save", action="store_true", help="另存运行日志目录/asset_inventory_YYYYMMDD.md")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    a = ap.parse_args()
    rep = build_report()
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(fmt(rep))
    if a.save:
        LOGDIR.mkdir(parents=True, exist_ok=True)
        f = LOGDIR / f"asset_inventory_{datetime.now().strftime('%Y%m%d')}.md"
        f.write_text("# 资产盘点（scheduler --audit-all 每轮产出）\n\n```\n" + fmt(rep) + "\n```\n",
                     encoding="utf-8")
        print(f"\n已存：{f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
