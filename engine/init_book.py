#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""init_book.py —— 开新书（一条命令建好全部骨架，杜绝乱放文件）。

用户2026-11-23需求：开新书怎么确保不乱？
用户2026-11-25需求：立项层要闭环——开书就得生成立项表空模板，逼着先签批。

本脚本为历史脚本；当时按 00_文件放置说明.md 建（该文档已归档，现行目录约定见 AGENTS.md）：
  02_书库/<书名>/{canon,outlines/01_大纲与规划,outlines/00_元数据,chapters/定稿归档,evidence,dna,bible,materials}
  + 设定模板（世界观设定/总纲_定稿/口径表/人物/伏笔真源/任务卡模板/写作知识）
  + **立项表.md（从 01_引擎/templates/立项表模板.md 复制，出生即「待确认」）**
  + **outlines/00_元数据/book.json（元数据，数字与 books.json 对齐）**
  + 在 03_配置/books.json 注册一条配置
  + active_book.json 可选择切换（默认不切，避免影响在跑的书）

用法：
  python init_book.py --name 新书名 --genre 题材 --paradigm 范式
  python init_book.py --name 新书名 --genre 都市 --set-active
  python init_book.py --name 新书名 --dry-run          # 只打印将建什么，不落盘
  python init_book.py --list

安全：已存在的书拒绝覆盖（防止毁数据）。

2026-11-25 修的三处结构错（原版会造出坏骨架）：
  1. canon/foreshadow.json 原写 {"foreshadows": []}，真源实际是 {"items": []} —— 新书伏笔永远 0 条。
  2. 原不建 outlines/01_大纲与规划、outlines/00_元数据，模板名 世界观.md/总纲.md 与在用的
     世界观设定.md/总纲_定稿.md 不一致 —— 新书目录跟老书对不上。
  3. 原不生成 立项表 与 book.json —— 立项这一步没有出生文件，全靠人手写。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parent.parent
BOOKS = ENGINE / "02_书库"
CONFIG = ENGINE / "03_配置" / "books.json"
ACTIVE = ENGINE / "active_book.json"
PROPOSAL_TPL = Path(__file__).resolve().parent / "templates" / "立项表模板.md"

DIRS = [
    "canon",
    "outlines/01_大纲与规划",
    "outlines/00_元数据",
    "chapters/定稿归档",
    "evidence",
    "dna",
    "bible",
    "materials",
]

FS_TPL = """{
 "book_id": "{name}",
 "_说明": "伏笔唯一真源。类型只有三种，别混。",
 "_type_rule": {
  "through_object": "贯穿物：≥3章反复在场，不要求回收；highlight_chapters标加重点，禁止催回收",
  "identity_secret": "身份秘密：要求回收，回收=加重（砸在某人身上产生后果），不是解释",
  "single_beat": "单点高光：仅服务一场，禁止回收，无planned_recover_chapter"
 },
 "items": [],
 "stats": {"total": 0, "through_object": 0, "identity_secret": 0, "single_beat": 0, "已规划": 0, "已埋": 0}
}
"""

TEMPLATES = {
    "canon/口径表.md": """# 口径表 · {name}

> 账目/期限/羁押/在场的权威值，唯一裁定源。表里没有的数不许写进正文。

## 账目

## 期限

## 羁押

## 在场
""",
    "canon/characters.json": '{\n "characters": []\n}\n',
    "canon/foreshadow.json": FS_TPL,
    # 2026-11-25：作废登记表开箱即建（空表）。没有它，删改过任何章之后
    # 第 24 查 void_check 就无从判废稿，旧账会被当真源——这是"闭环不靠 AI 自觉"的一环。
    "canon/_void_registry.json": '{\n "chapters": {},\n "files": {},\n "_note": "新书暂无作废章/文件。删改过任何章或抽样文件后必须在此登记（chapters 记章号、files 记相对路径与 mode=paused/cleared/retired）。"\n}\n',
    "canon/style_bind.json": '{\n "book_id": "{name}",\n "style_skill": "{paradigm}",\n "params": {}\n}\n',
    "outlines/01_大纲与规划/世界观设定.md": """# 世界观设定 · {name}

> 调研阶段产出（会话级注入调研 skill）。这是硬约束，写正文只读不改。
> 本文只定时代/规则/势力/地理，不定章节动作。

## 时代背景

## 核心规则

## 势力/地理

## 官署作息与时间口径
""",
    "outlines/01_大纲与规划/总纲_定稿.md": """# 总纲 · {name}

> 全书层唯一文件：卖点／冲突引擎／主角弧／卷结构／语言方案／群像落位／硬约束。
> 禁逐章条目、禁台词（`outline_audit.py layer` 判 P1）；章级归卷弧，场级归细纲。
> 未签批前 phase 记 outline_draft，别当定稿用。

## 一句话卖点

## 核心冲突引擎

## 主角弧

## 卷结构

## 语言方案

## 群像落位

## 写作硬约束
""",
    "bible/写作知识.md": """# 写作知识 · {name}

> 范式：{paradigm}。写前强制注入的正向规格（怎么写好），不是参考资料。
> 从对标小说蒸馏的 DNA 放 dna/，正面样本放 bible/style_samples.md。

## 语言（可数判据）

## 结构（单章几拍）

## 爽点/钩子
""",
    "bible/任务卡模板.md": """# 任务卡 · 第NN章（写前必填，总控生成）

```
书=<书名>
章号：
POV：
本章目标（可被剥夺，不是"活下去"）：
冲突升级（对手/主动动作/代价）：
本章爽点（类型/级别/具体内容）：
新增信息 + 信息差：
章末钩子（类型/内容）：
章节模板：
节奏指令：
声纹锚点：
承诺记账：
毒点禁用：
```
""",
}


def render(tpl: str, name: str, paradigm: str, genre: str) -> str:
    return (tpl.replace("{name}", name).replace("{paradigm}", paradigm).replace("{genre}", genre))


def book_json(name: str, genre: str, paradigm: str, volumes: int, cpc: int, target: int) -> str:
    obj = {
        "name": name,
        "genre": genre,
        "paradigm": paradigm,
        "one_line_idea": "",
        "benchmark": "",
        "volume_count": volumes,
        "chapters_per_volume": cpc,
        "target_words": target,
        "platform": "",
        "phase": "proposal_draft",
        "created": datetime.now().isoformat(timespec="seconds"),
        "pending_decisions": ["立项表待出资人签批（状态：待确认）"],
        "outline_status": {},
    }
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="开新书（建骨架+立项目模板+注册配置）")
    ap.add_argument("--name", help="新书名")
    ap.add_argument("--genre", default="待定", help="题材")
    ap.add_argument("--paradigm", default="待定", help="写作范式 code")
    ap.add_argument("--volumes", type=int, default=0, help="卷数（写进 book.json，供立项闸比对）")
    ap.add_argument("--chapters-per-volume", type=int, default=0, help="每卷章数")
    ap.add_argument("--target-words", type=int, default=0, help="目标总字数")
    ap.add_argument("--set-active", action="store_true", help="顺便设为活动书（默认不切）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将建什么，不落盘")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    if a.list:
        print("现有书库:")
        for d in sorted(BOOKS.iterdir()):
            if d.is_dir():
                print("  ", d.name)
        return 0
    if not a.name:
        print("用 --name <书名>，或 --list")
        return 2

    root = BOOKS / a.name
    if root.exists():
        print(f"✗ 书库已存在：{root}（拒绝覆盖，防毁数据）")
        return 2

    plan = [f"目录骨架 {len(DIRS)} 个: " + "、".join(DIRS),
            f"设定模板 {len(TEMPLATES)} 个: " + "、".join(TEMPLATES),
            "立项表.md（从 01_引擎/templates/立项表模板.md 复制，出生=待确认）",
            f"book.json（卷数={a.volumes} 每卷章={a.chapters_per_volume} 目标字数={a.target_words}）",
            "books.json 注册一条配置"]
    if a.dry_run:
        print(f"[dry-run] 将建 {root}")
        for x in plan:
            print("  -", x)
        print("[dry-run] 未落盘")
        return 0

    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    print(f"✓ 目录骨架: {root}")

    for rel, tpl in TEMPLATES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render(tpl, a.name, a.paradigm, a.genre), encoding="utf-8")
    print(f"✓ 设定模板: {len(TEMPLATES)} 个")

    # 立项表：必须出生，且出生就是「待确认」
    if PROPOSAL_TPL.is_file():
        tpl = PROPOSAL_TPL.read_text(encoding="utf-8")
        (root / "outlines" / "01_大纲与规划" / "立项表.md").write_text(
            render(tpl, a.name, a.paradigm, a.genre), encoding="utf-8")
        print("✓ 立项表.md（状态=待确认，等出资人签批）")
    else:
        print(f"⚠ 立项表模板缺失：{PROPOSAL_TPL}（立项闸会判 P1，先补模板）")

    # 元数据
    (root / "outlines" / "00_元数据" / "book.json").write_text(
        book_json(a.name, a.genre, a.paradigm, a.volumes, a.chapters_per_volume, a.target_words),
        encoding="utf-8")
    print("✓ book.json 元数据")

    # 注册 books.json
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    if a.name in cfg["books"]:
        print("⚠ books.json 已有同名配置，跳过注册")
    else:
        cfg["books"][a.name] = {
            "genre": a.genre, "paradigm": a.paradigm,
            "word_range": [2600, 3100], "p2_max": 20, "final_suffix": ".md",
            "gate_system": "统一二十项",
            "dialogue_baseline": {"target": 30, "tolerance": 12,
                                  "note": "默认 30±12，按对标蒸馏实测后改"},
            "chapters_per_volume": a.chapters_per_volume or 0,
            "source_system": "（新书，无旧系统）",
            "note": f"由 init_book.py 于 {datetime.now().strftime('%Y-%m-%d')} 创建"
        }
        CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        print("✓ books.json 已注册")

    if a.set_active:
        ACTIVE.write_text(json.dumps({"active": a.name,
                                      "switched_at": datetime.now().isoformat(timespec="seconds")},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"✓ 活动书切到 {a.name}")
    else:
        print("  活动书未改（要切加 --set-active）")

    print(f"\n完成。下一步顺序（不许跳）：")
    print(f"  1) 调研写 {root}/outlines/01_大纲与规划/立项表.md → 出资人签批（状态改「已立项」）")
    print(f"  2) outline_audit.py proposal --book {a.name} 必须 exit=0")
    print("  3) 再写 世界观设定 → 总纲_定稿 → 卷纲/卷弧 → 细纲")
    return 0


if __name__ == "__main__":
    sys.exit(main())
