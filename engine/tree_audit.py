# -*- coding: utf-8 -*-
"""目录与资产盘点（C40，2026-11-26）

问题（出资人原话）：「很多落盘文件不知道是哪个系统流程产出的；不是流程产出的也没有
文件夹收，目录层层套，乱得离谱」。三件事缺：① 文件归属（哪流程/哪卡/哪章）
② 非流程产物专用目录 ③ 目录盘点表。

本工具把三件事变成一次机跑：
  分类：按规则表把每个文件归到「流程」，归不进去 = 未归属（stray）。
  盘点：写出 05_审核台\资产盘点\current.json + 同名 md 表。
  棘轮：03_配置\资产基线.json 记住当前 stray 名单；**新增 stray = exit 2**，
        防止以后又随手落盘（不靠谁记得）。

用法：
    python 01_引擎\\tree_audit.py --book 我在南梁写死法            # 只盘点，打印摘要
    python 01_引擎\\tree_audit.py --book 我在南梁写死法 --verbose  # 列全部未归属
    python 01_引擎\\tree_audit.py --book 我在南梁写死法 --baseline # 把现状写成基线（只在治理后跑）
    python 01_引擎\\tree_audit.py --book 我在南梁写死法 --plan    # 给出「移入 90_未归属/」计划
    python 01_引擎\\tree_audit.py --book 我在南梁写死法 --apply   # 真移（未被代码/文档引用的才移）

退出码：0 无新增未归属｜2 有新增未归属（或 --apply 有冲突）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from paths import PATHS  # 2026-11-30 目录治理：路径统一出口

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "05_审核台" / "资产盘点"
BASE = ROOT / "03_配置" / "资产基线.json"
STRAY_HOME = ROOT / "90_未归属"

SKIP_DIRS = {"__pycache__", ".git", ".venv", "99_临时", "90_未归属"}
SKIP_SUFFIX = {".pyc", ".tmp"}

# 规则表：路径正则 → (流程名, 文件名正则)。文件名正则 None = 该目录任何文件都算流程产出。
# **判据是「位置 + 命名」，因为「谁写的」机器不可知**：位置对、名字也符合流程命名，
# 才算流程产出；位置对但名字是自己起的（笔记/草稿/副本…）→ 未归属。
RULES: list[tuple[str, str, str | None]] = [
    (r"^01_引擎/", "引擎代码", None),
    (r"^03_配置/", "配置", None),
    (r"^04_状态/", "状态台账", None),
    (r"^05_审核台/feedback/|^05_审核台/反馈/", "人审批文", r"^(approved|reject)_"),
    (r"^05_审核台/质检/", "质检会话轨", None),
    (r"^05_审核台/资产盘点/", "盘点产物", None),
    (r"^05_审核台/", "审核台账", r"^(dispatch_log\.jsonl|approved_|reject_|派收|qc_rounds\.json|"
                                  r"review\.html|review_server\.py|已知误报清单)"),
    (r"^06_日志/", "运行日志", None),
    (r"^corpus/", "共享资料", None),
    (r"^98_归档/", "废料归档", None),
    (r"^99_临时/", "临时件", None),
    (r"^02_书库/[^/]+/evidence_archive/", "证据归档", None),
    (r"^02_书库/[^/]+/evidence/", "闸门证据", None),
    (r"^02_书库/[^/]+/chapters/定稿归档/", "封版归档", r"^第\d+章"),
    (r"^02_书库/[^/]+/chapters/_旧稿", "旧稿隔离", r"^第\d+章"),
    (r"^02_书库/[^/]+/chapters/第\d+章/", "章节生产", r"^(任务卡\.md|回执_|第\d+章\.md|正文\.md|_旧稿)"),
    (r"^02_书库/[^/]+/chapters/", "章节生产", r"^第\d+章"),
    (r"^02_书库/[^/]+/outlines/01_大纲与规划/", "大纲规划",
     r"^(细纲_第\d+章|细纲模板|任务卡|回执_|卷纲_|卷弧_|总纲|立项表|调研_|世界观设定|时间锚预表)"),
    (r"^02_书库/[^/]+/outlines/", "大纲规划", r"^(book\.json|.*\.md)$"),
    (r"^02_书库/[^/]+/canon/", "设定真源",
     r"^(口径表|共识|人物声音硬约束|行为指纹|clock|rules|seeds|_void_registry|props_state|waivers|"
     r"chapter_cast|chapter_continuity|character_state|characters|foreshadow|items|locations|style_bind)"),
    (r"^02_书库/[^/]+/dna/", "风格DNA", None),
    (r"^02_书库/[^/]+/bible/", "写作知识", None),
    (r"^02_书库/[^/]+/materials/", "素材", None),
    (r"^02_书库/[^/]+/db/", "实体库", None),
    (r"^02_书库/[^/]+/(ledger|封版台账)", "封版账本", None),
    (r"^02_书库/[^/]+/book\.json$", "书元数据", None),
    (r"^00_.*\.(md|xlsx)$", "项目文档", None),
    (r"^active_book\.json$", "配置", None),
]


def md5(p: Path) -> str:
    try:
        return hashlib.md5(p.read_bytes()).hexdigest()[:12].upper()
    except OSError:
        return ""


def classify(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    for pat, flow, name_pat in RULES:
        if re.search(pat, rel):
            if name_pat is None or re.match(name_pat, name):
                return flow
            return ""        # 位置对、名字不对 → 未归属（人手丢进来的）
    return ""


def chapter_of(rel: str) -> str:
    m = re.search(r"第(\d{1,3})章", rel)
    return f"第{int(m.group(1))}章" if m else ""


def walk() -> list[Path]:
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        parts = p.relative_to(ROOT).parts
        if any(x in SKIP_DIRS for x in parts):
            continue
        if p.suffix in SKIP_SUFFIX:
            continue
        out.append(p)
    return out


def build_corpus(exclude: set[Path]) -> str:
    """全库文本，用于判断「这个文件有没有被引用」。"""
    chunks = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p in exclude:
            continue
        if p.suffix not in (".py", ".md", ".json", ".txt", ".jsonl", ".html"):
            continue
        try:
            chunks.append(p.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    return "\n".join(chunks)


def scan() -> dict:
    """盘点全库，返回 {rows, strays, dups, baks}。selfcheck 也调这个，判据只有一份。"""
    rows, strays = [], []
    dups: dict[str, list[str]] = {}
    baks: list[str] = []
    for p in walk():
        rel = p.relative_to(ROOT).as_posix()
        h = md5(p)
        flow = classify(rel)
        if ".bak" in rel or rel.endswith(".bak"):
            # 备份件不是流程产物，也不该长期占位：单独点名，不计「未归属」
            flow = "备份件(待删)"
        rows.append({"path": rel, "bytes": p.stat().st_size, "md5": h,
                     "flow": flow or "未归属", "chapter": chapter_of(rel)})
        if not flow:
            strays.append(rel)
        if h:
            dups.setdefault(h, []).append(rel)
        if flow.startswith("备份件"):
            baks.append(rel)
    dup_hits = {k: v for k, v in dups.items()
                if len(v) > 1 and any(x.endswith((".md", ".py", ".json")) for x in v)}
    return {"rows": rows, "strays": strays, "dups": dup_hits, "baks": baks}


def new_strays(strays: list[str]) -> list[str]:
    """与基线比对：基线里没有的未归属 = 新增。"""
    base = json.loads(BASE.read_text(encoding="utf-8")) if BASE.is_file() else {}
    return sorted(set(strays) - set(base.get("strays", [])))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", default="")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--baseline", action="store_true", help="把当前未归属名单写为基线（治理完成后才跑）")
    ap.add_argument("--plan", action="store_true", help="输出移入 90_未归属/ 的计划，不动文件")
    ap.add_argument("--apply", action="store_true", help="执行移动（仅未被引用的未归属文件）")
    a = ap.parse_args()

    d = scan()
    rows, strays, dup_hits, baks = d["rows"], d["strays"], d["dups"], d["baks"]
    deep = [r["path"] for r in rows if r["path"].count("/") >= 4]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (OUT_DIR / f"资产盘点_{stamp}.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / "current.json").write_text(
        json.dumps({"at": stamp, "rows": rows, "strays": strays}, ensure_ascii=False, indent=1), encoding="utf-8")
    # 2026-11-26 C42：快照只留 current + 最近 5 份。原来每跑写 ~100KB、从不删，
    # 15:08–16:35 就跑出 11 份≈1.1MB；和 foreshadow_confirm/duty 的 bak 同一口径（只留最近 N 份）。
    snaps = sorted(OUT_DIR.glob("资产盘点_*.json"))
    for old in snaps[:-5]:
        try:
            old.unlink()
        except OSError:
            pass

    n_flow = len(rows) - len(strays)
    print(f"[资产盘点] {len(rows)} 个文件｜可归属 {n_flow}｜未归属 {len(strays)}"
          f"｜重复内容组 {len(dup_hits)}｜深度≥4 {len(deep)}｜备份件 {len(baks)}")
    if strays and (a.verbose or a.plan or a.apply):
        print("  未归属：")
        for s in strays:
            print(f"   · {s}")
    if dup_hits:
        print("  重复内容（同 md5 多份，删/并前先确认引用）：")
        for h, v in list(dup_hits.items())[:8]:
            print(f"   · {h}: {' | '.join(v[:4])}")
    if baks:
        print(f"  备份件（出资人已令清理，确认无引用后可删）：{len(baks)} 个")
        for b in baks[:6]:
            print(f"   · {b}")

    # 棘轮：与基线对比
    new = new_strays(strays)
    if a.baseline:
        BASE.write_text(json.dumps({"at": stamp, "strays": sorted(set(strays))},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  ✓ 已写基线：{BASE.name}（{len(strays)} 条未归属）")
        new = []

    # 迁移计划 / 执行
    corpus = build_corpus(exclude=set()) if (a.plan or a.apply) else ""
    moves, kept = [], []
    for s in strays:
        stem = Path(s).stem
        if stem and stem in corpus.replace(s, ""):     # 被别处点名 = 可能有引用，不动
            kept.append(s)
        else:
            moves.append(s)
    if a.plan:
        print("\n  可移入 90_未归属/（未被任何代码/文档点名）：")
        for m in moves:
            print(f"   → {m}")
        if kept:
            print("  被引用、保持原位：")
            for k in kept:
                print(f"   = {k}")
    if a.apply:
        STRAY_HOME.mkdir(parents=True, exist_ok=True)
        manifest = []
        for m in moves:
            src = ROOT / m
            dst = STRAY_HOME / m
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                print(f"  [跳过] 目标已存在：{dst}")
                continue
            src.rename(dst)
            manifest.append(f"- {m}  ← 原路径（未归属，未被引用）")
        (STRAY_HOME / "清单.md").write_text(
            "# 未归属文件清单\n\n> 由 `tree_audit.py --apply` 迁入；不入任何系统流程，"
            "要用时从这里取，别再往流程目录里扔。\n\n" + "\n".join(manifest) + "\n",
            encoding="utf-8")
        print(f"  ✓ 已迁 {len(manifest)} 个 → 90_未归属/（清单已写）")

    if new:
        print(f"\n  [新增未归属] {len(new)} 个（基线里没有）：")
        for x in new[:12]:
            print(f"   ! {x}")
        print("  → 要么归到流程目录，要么移进 90_未归属/；跑 --apply 或 --baseline")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
