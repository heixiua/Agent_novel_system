# -*- coding: utf-8 -*-
"""
init_new_book.py — 新书初始化（闭环入口①）

借鉴 awesome-novel-agent 的 init.py：一条命令把「一本书存在所需的全部
骨架」建出来，之后所有脚本通过 book_context 认识这本书，零手工建目录。

用法：
    python 01_代码/tool_scripts/init_new_book.py --title "暂名" --genre "都市超能力" \
        --protagonist "主角名" --idea "一句话点子" [--bench "对标:龙族"] [--set-active]

产出（书库/<title>/ 下）：
    00_元数据/book.json      04_规则/rules.json（模板，待总纲定稿后回填）
    .agent/status.md         各编号目录 + README 说明
幂等：已存在的书不会覆盖任何文件，只补建缺失目录并提示。
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Optional
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

RULES_TEMPLATE = {
    "_说明": "书专属规则。跨书通用的AI腔规则在 style_rules.py，别抄到这里。"
             "总纲定稿后由会话调 novel_save_outline 回填 protagonist/worldview 等字段。",
    "characters": {
        "protagonist_pronouns": {"subject": "他", "forbidden": ["她"]},
        "known_errors": {}
    },
    "protagonist_name": "",
    "female_names": [],
    "worldview": {"forbidden_terms": [], "term_replacements": {}},
    "realm_order": [],
    "high_realm_pattern": "",
    "power_rules_md": ""
}


def init_book(title: str, genre: str, protagonist: str, idea: str,
              bench: str = "", set_active: bool = True,
              settings: Optional[dict] = None) -> Path:
    """建书骨架。

    settings 是「设定问卷」的可选内容（2026-11 新增）。设计原则：
    **全部可选** —— 不填就用 AI 自由发挥（默认全自动），填了就让 AI 按你的
    设定写（可展开微调）。两种用法都支持，不填不会报错。

    已知字段见 SETTINGS_KEYS；未知字段原样存进 book.json 的 settings 里，
    方便以后加问卷项而不用改这里。
    """
    root = bc.ensure_skeleton(title)
    created = []

    meta_p = bc.meta_path(title)
    if not meta_p.exists():
        meta_p.write_text(json.dumps({
            "name": title, "genre": genre, "protagonist": protagonist,
            "one_line_idea": idea, "benchmark": bench,
            "created": datetime.now().isoformat(),
            "phase": "init",          # init → outline → drafting → serialized
            # 设定问卷：留空表示「让 AI 决定」
            "settings": settings or {},
            "pending_decisions": ["世界观与总纲未生成：在 DSH 会话里产出后调 novel_save_outline"]
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        created.append("00_元数据/book.json")

    rules_p = bc.rules_path(title)
    if not rules_p.exists():
        t = dict(RULES_TEMPLATE)
        t["protagonist_name"] = protagonist
        rules_p.write_text(json.dumps(t, ensure_ascii=False, indent=1),
                           encoding="utf-8")
        created.append("04_规则/rules.json")

    st = bc.status_path(title)
    if not st.exists():
        st.write_text(f"# 《{title}》进度状态\n\n- 0 章，phase=init\n"
                      f"- 下一步：在会话里生成世界观与总纲，用 novel_save_outline 存入 \"{title}\"\n",
                      encoding="utf-8")
        created.append(".agent/status.md")

    if set_active:
        bc.set_active(title)
        created.append("active_book.json → " + title)

    for c in created:
        print("  +", c)
    if not created:
        print("  （骨架已齐全，未做任何改动）")
    return root


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="新书初始化")
    ap.add_argument("--title", required=True, help="书名（可暂名）")
    ap.add_argument("--genre", default="", help="题材，如 都市超能力")
    ap.add_argument("--protagonist", default="", help="主角名")
    ap.add_argument("--idea", default="", help="一句话点子")
    ap.add_argument("--bench", default="", help="对标作品，如 龙族")
    ap.add_argument("--no-set-active", action="store_true")
    # 设定问卷（全部可选；不填 = 让 AI 决定）
    ap.add_argument("--settings", default="",
                    help="设定问卷 JSON，全部字段可选")
    args = ap.parse_args()

    settings = {}
    if args.settings:
        try:
            settings = json.loads(args.settings)
        except json.JSONDecodeError as e:
            print(f"警告：--settings 不是合法 JSON，已忽略：{e}",
                  file=sys.stderr)
            settings = {}

    print(f"初始化《{args.title}》…")
    root = init_book(args.title, args.genre, args.protagonist, args.idea,
                     args.bench, set_active=not args.no_set_active,
                     settings=settings)
    print(f"完成: {root}")
    print("下一步: 在 DSH 会话里生成世界观与总纲（novel_save_outline），"
          f'--book "{args.title}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
