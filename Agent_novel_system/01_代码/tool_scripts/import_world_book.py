# -*- coding: utf-8 -*-
"""import_world_book.py — 导入外部世界观母本为本书 世界观设定.md（2026-11-10）

方案 A 的「导入模式」：世界观是上游。调研会话 / 作家 / 用户手写的 WorldBook
（外部 md，可能含【固定锁死设定】）在这里规范化成系统认的七段结构，落到
书库/<书>/01_大纲与规划/世界观设定.md，之后：
  - step_new 把它作为锁死约束注入三版总纲 prompt
  - book_profile 从它抽力量体系/意象/禁用词注入所有 Agent 的 system prompt
  - hermes_pipeline 写正文时 bc.load_worldview() 只读它

规范化原则：**保内容、不重写**。外部 md 的原文全部保留（含史实来源、争议点），
只在缺少七段标题时按关键词归类补标题；【固定锁死设定】原样保留。

用法：
    python 01_代码/tool_scripts/import_world_book.py --book "驿路残影" \
        --file "03_协作/调研/交接给作家/驿路残影_WorldBook.md" [--force] [--keep-raw]
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
import safe_io

# 七段结构（与 outline_pipeline.WORLD_BIBLE_SECTIONS 对齐）
SECTIONS = [
    ("一、世界基础", ["时空", "时代", "地理", "版图", "气候", "货币", "交通", "作息",
                   "阶层", "律法", "通行", "世界基础", "框架"]),
    ("二、力量体系", ["力量", "体系", "能力", "超自然", "异能", "境界", "修为", "残影"]),
    ("三、势力与组织", ["势力", "组织", "图谱", "阵营", "立场", "派系"]),
    ("四、规则与禁忌", ["规则", "禁忌", "矛盾", "铁律", "锁死", "上限", "代价", "弱点", "反噬"]),
    ("五、资源与道具", ["器物", "道具", "资源", "货币", "服饰", "建筑", "饮食", "行当", "装备"]),
    ("六、核心概念与独有名词", ["概念", "名词", "术语", "设定卡", "锚点"]),
    ("七、对写作的硬约束", ["写作", "约束", "禁令", "POV", "视角", "铁律"]),
]


def _split_h2(text: str):
    """按二级标题切块，返回 [(标题, 正文)]；无二级标题则整体一块。"""
    parts = re.split(r"^##\s+(.+)$", text, flags=re.MULTILINE)
    if len(parts) <= 1:
        return [("", text)]
    blocks = []
    # parts[0] 是首个 ## 之前的导语
    if parts[0].strip():
        blocks.append(("（导语）", parts[0].strip()))
    for i in range(1, len(parts), 2):
        title = parts[i].strip()
        body = parts[i + 1].strip() if i + 1 < len(parts) else ""
        blocks.append((title, body))
    return blocks


def _classify(title: str, body: str) -> int:
    """把一个块归到七段中的某一段（返回下标）。"""
    hay = (title + " " + body[:400]).lower()
    best, best_score = 0, -1
    for idx, (_name, kws) in enumerate(SECTIONS):
        score = sum(1 for kw in kws if kw.lower() in hay)
        if score > best_score:
            best, best_score = idx, score
    return best if best_score > 0 else 0


def normalize(raw: str, book: str) -> str:
    """把外部 WorldBook 规范化成七段结构（保原文，只加标题归类）。"""
    blocks = _split_h2(raw)
    buckets = {i: [] for i in range(len(SECTIONS))}

    for title, body in blocks:
        if title in ("（导语）", ""):
            # 导语（含数据源优先级/可信度说明）放最前面的世界基础
            buckets[0].append(body)
            continue
        idx = _classify(title, body)
        # 原文块整体保留，标题降为三级（避免与七段的二级标题冲突）
        buckets[idx].append(f"### {title}\n\n{body}" if title else body)

    out = [f"# 《{book}》世界观设定\n",
           f"> 由外部 WorldBook 导入并规范化，{datetime.now():%F %T}。",
           "> 世界观为**上游锁死约束**：生成三版总纲时作为硬约束注入，写正文时只读。",
           "> 原文全部保留（含史实来源、争议点、【固定锁死设定】），未做改写。\n"]

    for idx, (name, _kws) in enumerate(SECTIONS):
        body = "\n\n".join(x for x in buckets[idx] if x.strip())
        if not body:
            body = "（待补：外部母本未提供此段，写作时按需补充或标待补）"
        out.append(f"## {name}\n\n{body}\n")

    return "\n".join(out)


def import_world_book(book: str, file: Path, force: bool = False,
                      keep_raw: bool = False) -> Path:
    """读外部 md → 规范化 → 写 世界观设定.md。幂等（已存在且非 force 则跳过）。"""
    if not file.exists():
        raise RuntimeError(f"外部世界观文件不存在: {file}")
    raw = file.read_text(encoding="utf-8")
    if not raw.strip():
        raise RuntimeError("外部世界观文件为空")

    out_path = bc.worldview_path(book)
    if not force and safe_io.read_verified(out_path) is not None:
        print(f"  世界观设定已存在且完整，跳过导入（--force 可覆盖）")
        return out_path

    norm = normalize(raw, book)
    if keep_raw:
        norm += f"\n\n---\n\n## 附：原始 WorldBook 全文（未规范化，供核对）\n\n{raw}\n"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    safe_io.write_text_atomic(out_path, norm)

    # 本地回填 rules.json 的禁用词/意象（不调模型）
    try:
        import book_profile
        prof = book_profile.load_profile(book)
        rp = bc.rules_path(book)
        rules = {}
        if rp.exists():
            import json
            rules = json.loads(rp.read_text(encoding="utf-8"))
        if prof.get("imagery"):
            rules.setdefault("imagery", {})["words"] = prof["imagery"]
        rules["_世界观来源"] = f"import:{file.name} ({datetime.now():%F})"
        import json
        safe_io.write_text_atomic(rp, json.dumps(rules, ensure_ascii=False, indent=1),
                                  mark_complete=False)
    except Exception as e:
        print(f"  ⚠ rules.json 回填跳过（不影响世界观）: {e}")

    print(f"  ✅ 导入完成: {out_path}（{len(norm)} 字符）")
    return out_path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="导入外部世界观母本")
    ap.add_argument("--book", required=True, help="书名（须已建书）")
    ap.add_argument("--file", required=True, help="外部 WorldBook md 路径")
    ap.add_argument("--force", action="store_true", help="覆盖已有 世界观设定.md")
    ap.add_argument("--keep-raw", action="store_true", help="文末附原始全文")
    args = ap.parse_args()

    if not bc.book_root(args.book).is_dir():
        print(f"ERROR: 书库/{args.book} 不存在，先建书（init-book）", file=sys.stderr)
        return 2
    try:
        p = import_world_book(args.book, Path(args.file), args.force, args.keep_raw)
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(f"世界观设定 → {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
