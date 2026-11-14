# -*- coding: utf-8 -*-
"""create_book_from_worldbook.py — 从 WorldBook 一步建书（方案 A 正解，2026-11-10）

世界观是**第一输入**：用户给「书名 + 外部 WorldBook 路径」，系统一步完成：
  1. 读 WorldBook，用纯规则抽出题材/一句话点子（不调模型）
  2. 建书骨架（init_new_book.init_book）
  3. 导入并规范化为 世界观设定.md（import_world_book.import_world_book）
  4. 写回 book.json：题材/点子/世界观来源标记，phase 设为 worldview_ready

这样用户不再「先填问卷建书 → 再导入世界观」，而是「给 WorldBook → 书和世界观同时就位」，
之后才生成三版总纲（服从世界观）。世界观是名副其实的上游第一产物。

用法：
    python 01_代码/tool_scripts/create_book_from_worldbook.py \
        --book "驿路残影" --file "../03_协作/调研/交接给作家/驿路残影_WorldBook.md" \
        [--protagonist "沈砚"] [--genre 覆盖] [--idea 覆盖] [--bench 覆盖] [--set-active]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
import init_new_book
import import_world_book as iwb
import safe_io

# 题材推断：从 WorldBook 关键词命中（纯规则，命中不了给「未指定」让作者后续补）
GENRE_HINTS = [
    (["驿路", "邮驿", "北宋", "宋", "历史", "地方志", "古籍"], "历史"),
    (["武侠", "江湖", "帮派", "气血", "内力"], "武侠"),
    (["修仙", "境界", "灵气", "筑基", "金丹"], "仙侠"),
    (["都市", "超能力", "研究所", "现代"], "都市"),
    (["科幻", "星际", "机甲", "赛博"], "科幻"),
    (["悬疑", "推理", "案件", "侦探"], "悬疑"),
]


def derive_meta(raw: str, book: str, overrides: dict) -> dict:
    """从 WorldBook 原文抽 题材 / 一句话点子（规则，不调模型）。"""
    head = raw[:4000]

    # 一句话点子：优先「核心母题」/「一句话内核」/「世界锚」这类行
    # WorldBook 常写成 `- **核心母题**：xxx`，允许 ** 包裹与列表前缀。
    idea = ""
    for pat in [r"\*{0,2}核心母题\*{0,2}[：:]\s*(.+)",
                r"\*{0,2}底层矛盾一句话\*{0,2}[：:]\s*(.+)",
                r"\*{0,2}一句话(?:内核|规则|锚)\*{0,2}[：:]\s*(.+)",
                r"\*{0,2}世界锚\*{0,2}[：:]\s*(.+)"]:
        m = re.search(pat, head)
        if m:
            idea = m.group(1).strip().lstrip("*").strip()
            break
    if not idea:
        # 兜底：取「系列结构总纲」下第一条非空要点
        m = re.search(r"##\s*0\..*?\n(.+?)(?=\n##|\Z)", raw, re.DOTALL)
        if m:
            first = next((ln.strip(" -*") for ln in m.group(1).splitlines() if len(ln.strip()) > 12), "")
            idea = first
    idea = idea[:160]

    genre = ""
    for kws, g in GENRE_HINTS:
        if any(k in head for k in kws):
            genre = g
            break

    # 主角名：从 WorldBook 里抽。按可靠性从高到低尝试多种写法：
    #   1. 「主角姓名：【固定锁死】陈疾」（v1.1 母本的标准写法）
    #   2. 「姓名：陈疾」（人物骨架段）
    #   3. 「主角姓名：陈疾」
    # 抽不到就留空，由用户传 --protagonist 或后续定名。
    protagonist = ""
    for pat in (
        r"主角姓名[：:]\s*[【\[（(]?[^】\]）)\n]{0,8}[】\]）)]?\s*[\*\s]*([\u4e00-\u9fa5]{2,4})",
        r"姓\s*名\s*[：:\*]{1,3}\s*[\*【\[]{0,3}\s*(?:【[^】]*】)?\s*[\*]*\s*([\u4e00-\u9fa5]{2,4})",
        r"主角[（(]?【[^】]*】?[）)]?[：:]?\s*([\u4e00-\u9fa5]{2,4})",
    ):
        m = re.search(pat, head)
        if m:
            cand = m.group(1)
            # 排除把「固定锁死」这类元信息当成名字
            if cand not in ("固定锁死", "锁死设定", "主角姓名", "待定"):
                protagonist = cand
                break

    meta = {"genre": genre, "one_line_idea": idea, "protagonist": protagonist,
            "benchmark": ""}
    for k, v in overrides.items():
        if v:
            meta[k] = v
    return meta


def create_from_worldbook(book: str, file: Path, *, protagonist: str = "",
                          genre: str = "", idea: str = "", bench: str = "",
                          set_active: bool = True, force: bool = False) -> dict:
    if not file.exists():
        raise RuntimeError(f"外部世界观文件不存在: {file}")
    raw = file.read_text(encoding="utf-8")
    if not raw.strip():
        raise RuntimeError("外部世界观文件为空")

    ov = {"protagonist": protagonist, "genre": genre,
          "one_line_idea": idea, "benchmark": bench}
    m = derive_meta(raw, book, ov)

    # 1. 建书骨架（幂等：已存在只补目录，不覆盖任何已有文件）
    init_new_book.init_book(
        book, m["genre"] or "未指定", m["protagonist"] or "",
        m["one_line_idea"], bench=m["benchmark"], set_active=set_active)

    # 2. 导入世界观（上游第一产物）
    wv_path = iwb.import_world_book(book, file, force=force)

    # 3. 标记：世界观已就位、来源、phase
    mp = bc.meta_path(book)
    meta = json.loads(mp.read_text(encoding="utf-8"))
    meta["worldview_source"] = str(file)
    meta["phase"] = "worldview_ready"
    meta["pending_decisions"] = ["世界观已就位：生成三版总纲（outline-new），采用后再写章"]
    safe_io.write_text_atomic(mp, json.dumps(meta, ensure_ascii=False, indent=1),
                              mark_complete=False)
    bc.refresh_status(book)

    return {"book": book, "genre": m["genre"], "protagonist": m["protagonist"],
            "idea": m["one_line_idea"], "worldview": str(wv_path),
            "phase": "worldview_ready"}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="从 WorldBook 一步建书（世界观上游）")
    ap.add_argument("--book", required=True, help="书名")
    ap.add_argument("--file", required=True, help="WorldBook md 路径")
    ap.add_argument("--protagonist", default="", help="主角名（WorldBook 没给时必填）")
    ap.add_argument("--genre", default="", help="覆盖自动推断的题材")
    ap.add_argument("--idea", default="", help="覆盖自动抽的一句话点子")
    ap.add_argument("--bench", default="", help="对标作品")
    ap.add_argument("--set-active", action="store_true")
    ap.add_argument("--force", action="store_true", help="覆盖已有 世界观设定.md")
    args = ap.parse_args()

    f = Path(args.file)
    if not f.is_absolute():
        f = (bc.HERMES_ROOT / f).resolve()
    try:
        r = create_from_worldbook(args.book, f, protagonist=args.protagonist,
                                  genre=args.genre, idea=args.idea, bench=args.bench,
                                  set_active=args.set_active, force=args.force)
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print("✅ 从 WorldBook 建书完成：")
    print(f"   书名：{r['book']}｜题材：{r['genre']}｜主角：{r['protagonist'] or '（待补）'}")
    print(f"   点子：{r['idea'][:80]}")
    print(f"   世界观：{r['worldview']}")
    print(f"   phase：{r['phase']}（下一步：生成三版总纲）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
