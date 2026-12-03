#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""inject_audit.py —— 注入自检工具（回答"各岗位到底注入了什么、有没有漏"）。

2026-11-24 改：不只查"文件在不在"，还查"内容够不够"。
原来 ok = p.is_file()，书2 的 437B momentum / 145B fingerprint 全打 ✓，
等于把空壳当成品。现在按 MIN_BYTES 判薄，薄文件标 ⚠ 薄，不计 ✓。

用法：
1) API级自检：
   python inject_audit.py --book 我在南梁写死法
   python inject_audit.py --book 除名碑 --strict     # 有缺/薄 → 退出码 1
2) 会话级核对清单（人工）：
   python inject_audit.py --book 我在南梁写死法 --role qc --session-checklist
   → 可粘贴到豆包/DSH会话开头的绝对路径清单，要求 AI 逐条回报"已读/未找到"。
3) 生成会话级 SKILL 的必读清单段（清单唯一化，不手抄）：
   python inject_audit.py --book 除名碑 --gen-skills
   → 按 CTX_FILES 现算，输出三岗必读段，直接替换 SKILL 里手写的那一段。

角色：5 会话岗（writer/qc/researcher/reviser/control）+ 复核档 auditor + 内部拼卡档 agent（非岗位）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
E = Path(__file__).resolve().parent
sys.path.insert(0, str(E))
from roles import CTX_FILES, PROMPT_FILES  # noqa: E402

BOOKS = E.parent / "02_书库"

# 每类文件的最低"有料"体量（字节）。低于此值视为残版，不许打 ✓。
# 依据：书1 健康版的量级（书2 现存瘦版一律低于这些阈值）。
MIN_BYTES = {
    "canon/口径表.md": 1000,
    "bible/风格范式.md": 8000,
    "canon/characters.json": 5000,
    "canon/foreshadow.json": 800,
    "canon/行为指纹.json": 800,
    "canon/style_bind.json": 200,
    "canon/chapter_cast.md": 300,
    "materials/正面样本.md": 3000,
    "materials/style_fingerprint.json": 600,
    "materials/narrative_momentum.json": 1500,
    "materials/伏笔三模型规范.md": 2000,
    "canon/共识.json": 5000,
    "bible/style_samples.md": 2000,
    "bible/写作知识.md": 2000,
    "bible/任务卡模板.md": 1500,
    "ledger.md": 500,
    "ledger_摘要.md": 500,
}
DEFAULT_MIN = 300


def human(n: int) -> str:
    return f"{n}B" if n < 1024 else f"{n/1024:.1f}KB"


def judge(p: Path, rel: str) -> tuple[str, str]:
    """返回 (标记, 说明)。标记 ∈ ✓ / ⚠ 薄 / ✗ 缺"""
    # 2026-11-24：支持按章算卷的 {vol} 占位（卷纲_第{vol}卷.md）。
    # 只写了第1卷也要能判「有」：任一卷纲存在即算可注入，缺的卷在说明里点出来。
    if "{vol}" in rel:
        pat = p.name.replace("第{vol}卷", "第*卷")
        vols = sorted(p.parent.glob(pat)) if p.parent.is_dir() else []
        if not vols:
            return "✗ 缺", "（一卷卷纲都没有）"
        return "✓", f"{len(vols)} 卷可选（{vols[0].name} … 最高 {vols[-1].name}）"
    if not p.is_file():
        return "✗ 缺", ""
    # 2026-11-25：带 ⛔ 停用 / 「已清空」旗标的文件属主动停用，不是"料不够"，不计薄。
    # 例：style_samples.md 抽自已作废稿 → 整份停用；正面样本.md 自家区清空、对标区仍在。
    try:
        with p.open(encoding="utf-8", errors="ignore") as f:
            head = f.read(2000)
    except OSError:
        head = ""
    if "⛔" in head or "已清空" in head:
        return "✓ 受控", "（停用/部分清空标记，不计薄）"
    size = p.stat().st_size
    floor = MIN_BYTES.get(rel, DEFAULT_MIN)
    if size < floor:
        return "⚠ 薄", f"{human(size)} < 下限{human(floor)}"
    return "✓", human(size)


def audit(book: str, strict: bool = False) -> int:
    bd = BOOKS / book
    print(f"=== 注入自检 · {book} ===")
    total_missing = 0
    total_thin = 0
    for role, files in CTX_FILES.items():
        print(f"\n[{role}] system={PROMPT_FILES.get(role, '无')}  该注入 {len(files)} 件")
        miss, thin = [], []
        for rel in files:
            actual = rel
            # 2026-11-24：书2只有无版本号 人物声音硬约束.md，read_book_ctx 已加回落，
            # audit 必须同口径，否则误报缺件。CTX 写 v3 是两书通用清单。
            if rel == "canon/人物声音硬约束_v3.md" and not (bd / rel).is_file() \
               and (bd / "canon" / "人物声音硬约束.md").is_file():
                actual = "canon/人物声音硬约束.md"
            mark, note = judge(bd / actual, actual)
            print(f"   {mark:6s} {rel}{' → '+actual if actual != rel else ''} {note}")
            if mark.startswith("✗"):
                miss.append(rel)
            elif mark.startswith("⚠"):
                thin.append(rel)
        # DNA 是 read_book_ctx 按 role 动态注入的（不在 CTX_FILES 列表）
        if role in ("agent", "writer", "reviser"):
            dna_dir = bd / "dna"
            dna = sorted(dna_dir.glob("*-DNA.md")) if dna_dir.is_dir() else []
            if dna:
                specs = []
                for d in dna:
                    specs.append(f"{d.name}({human(d.stat().st_size)})")
                print(f"   ✓      dna/*-DNA.md 动态注入 {specs}")
            else:
                print("   ✗ 缺   dna/*-DNA.md 动态注入（该岗需要，目录为空）")
                miss.append("dna/*-DNA.md")
            if len(miss):
                print(f"   → 缺 {len(miss)} 件，薄 {len(thin)} 件")
            else:
                print(f"   → 齐；薄 {len(thin)} 件")
        total_missing += len(miss)
        total_thin += len(thin)
    print(f"\n总计：缺 {total_missing} 件，薄 {total_thin} 件")
    if total_thin:
        print("（薄 = 文件在但内容不足以支撑该岗判断，需补料；见 MIN_BYTES）")
    if strict:
        return 1 if (total_missing or total_thin) else 0
    return 1 if total_missing else 0


def display_path(p: Path) -> str:
    """显示路径：相对工程根，避免绑死任何盘符/UNC/IP。

    2026-11-28 修：原版硬编码 UNC IP → D:\，文件夹复制到另一台机器就失效。
    改为相对 novel_engine_local 根，跟机器/盘符无关。
    """
    try:
        return p.resolve().relative_to(E.parent.resolve()).as_posix()
    except (ValueError, OSError):
        return str(p)


def checklist(book: str, role: str) -> int:
    bd = BOOKS / book
    files = CTX_FILES.get(role, [])
    out = [f"【{book} · {role}岗 注入核对】",
           "",
           "开工前请依次打开以下文件，并在回复开头逐条回报『已读/未找到』：",
           ""]
    for rel in files:
        actual = rel
        if rel == "canon/人物声音硬约束_v3.md" and not (bd / rel).is_file() \
           and (bd / "canon" / "人物声音硬约束.md").is_file():
            actual = "canon/人物声音硬约束.md"
        mark, note = judge(bd / actual, actual)
        tag = "" if mark.startswith("✓") else f"  ← 注意：{mark} {note}"
        out.append(f"  □ {display_path(bd / actual)}{tag}")
    if role in ("agent", "writer", "reviser"):
        dna_dir = bd / "dna"
        dna = sorted(dna_dir.glob("*-DNA.md")) if dna_dir.is_dir() else []
        for d in dna:
            out.append(f"  □ {display_path(d)}（写作五节：语言/结构/爽点/人物/规格已由 read_book_ctx 注入；量化基线/考据按需翻本文件对应节，不必全本背）")
    sp = PROMPT_FILES.get(role, "")
    out += ["", f"岗位纪律文件：{display_path(E / 'roles' / 'prompts' / sp)}", "",
            "回报格式（照抄这一行填）：",
            "  注入回报(%s)：" % role + " ".join(
                f"{Path(r).stem}=已读/未找到" for r in files) + " DNA=已读/未找到",
            "任何一个写『未找到』，先停下告诉我，不许靠记忆猜着写。"]
    print("\n".join(out))
    return 0


def gen_skills(book: str) -> int:
    """按 CTX_FILES 现算，输出三个会话级 SKILL 的必读清单段（替换手写段）。"""
    bd = BOOKS / book
    for role, title in (("writer", "作家"), ("qc", "质检"), ("reviser", "返修")):
        files = CTX_FILES.get(role, [])
        print(f"<!-- BEGIN:必读清单（由 inject_audit.py --gen-skills 生成，勿手改） -->")
        print(f"必读 {len(files)} 件（与 API 级 CTX_FILES[{role}] 完全一致）：")
        for i, rel in enumerate(files, 1):
            print(f"{i}. `02_书库/<书名>/{rel}`")
        if role in ("writer", "reviser"):
            n = len(files) + 1
            print(f"{n}. `02_书库/<书名>/dna/*-DNA.md`（写作五节：语言/结构/爽点/人物/规格由 read_book_ctx 注入；量化基线/考据按需翻本文件对应节，不全本背）")
        print("<!-- END:必读清单 -->\n")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="注入自检工具")
    ap.add_argument("--book", required=True)
    ap.add_argument("--role", default="writer", help="会话核对清单用：哪个岗位")
    ap.add_argument("--session-checklist", action="store_true", help="生成会话级核对清单")
    ap.add_argument("--gen-skills", action="store_true", help="生成三岗 SKILL 的必读清单段")
    ap.add_argument("--strict", action="store_true", help="有缺或薄即退出码 1")
    a = ap.parse_args()
    if a.session_checklist:
        return checklist(a.book, a.role)
    if a.gen_skills:
        return gen_skills(a.book)
    return audit(a.book, strict=a.strict)


if __name__ == "__main__":
    sys.exit(main())
