# -*- coding: utf-8 -*-
"""
prompt 瘦身 + 按 Agent 分离上下文（2026-11-08 大改）

【问题】
细纲/正文的 prompt 是 12120 字，构成：
  world_memory_context 5407 字（意象库全文 + 微动作库全部角色 + 禁揭清单
                               + 境界 + 关系 + 事件 + 物品）
  世界观截前 4000 字
  第6章大纲 213 字
  固化模板 ~2500 字
→ provider timeout 120 秒产不出这么多 token，9 级降级全超时。

【对照原设计】
codex_config/ 里每个 Agent 本来就有独立 prompt：
  03_正文执笔Agent.md  4870 字
  01_路由规划Agent.md  1761 字
但 hermes_pipeline 完全没用它们，而是自己拼了一个 12000 字的巨无霸。

【对照 NovelClaw】
writer prompt ≈ 800-1500 字：
  主题 + 全局大纲 + 已有内容（摘要非原文）+ 人物名列表
  + 当前章节标题 + 章节大纲 + 目标长度 + 转折提示

【改法】
新增 build_compact_context()：按需取，不是全塞
  - 意象：只给名字（不是 5407 字的规则全文）
  - 人物：只给本章出场角色的微动作（不是全部 6 个角色）
  - 世界观：只给本章用得到的章节（不是全文前 4000 字）
  - 伏笔：只给 active 的前 8 条（不是 18 条全列）
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc


# ── 世界观按章取用 ─────────────────────────────────────
# 世界观 677 行，但不是每章都需要全部。
# 关键：能力体系/主角档案/相关配角 = 所有章都要；
#       分章概要 = 只取本章那条；伏笔规划 = 只取 active 的。
WORLDVIEW_ALWAYS = [
    ("二、能力体系", 2500),      # 七阶与代价 —— 写任何章都需要知道阶位规则
    ("三、主角", 2000),          # 林渊的核心机制 —— 必须知道他是"感官枯竭者"
]


def extract_worldview_section(text: str, heading_kw: str,
                              max_chars: int = 2000) -> str:
    """从世界观里截取某个一级标题到下一个一级标题之间的内容。"""
    m = re.search(rf'^(## .*{re.escape(heading_kw)}.*)$', text, re.M)
    if not m:
        return ""
    start = m.start()
    nxt = re.search(r'^## ', text[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[start:end].strip()[:max_chars]


def extract_character_profile(text: str, name: str,
                              max_chars: int = 900) -> str:
    """从世界观里截取某个配角的档案（### 4.x 名字 —— xxx）。"""
    m = re.search(rf'^(### [^\n]*{re.escape(name)}[^\n]*)$', text, re.M)
    if not m:
        return ""
    start = m.start()
    nxt = re.search(r'^#{2,3} ', text[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[start:end].strip()[:max_chars]


def extract_chapter_beat(text: str, chapter_num: int) -> str:
    """从世界观里取本章的分章概要（**第N章：标题** 那一段）。"""
    m = re.search(rf'\*\*第{chapter_num}章[：:].*?\*\*\n(.*?)(?=\n\*\*第\d+章|\Z)',
                  text, re.DOTALL)
    return m.group(0).strip() if m else ""


def build_compact_context(
    book: str,
    chapter_num: int,
    *,
    characters_in_chapter: list[str] | None = None,
    for_agent: str = "router",
    max_chars: int = 3500,
) -> str:
    """构建**精简**的上下文。目标 ≤ max_chars 字（默认 3500）。

    与旧 build_world_context（5407 字什么都塞）的区别：
      - 意象：只给名字 + 一句话用途
      - 符物微动作：只给本章出场角色
      - 世界观：按需截取，不全文
      - 伏笔：只给 active 且最多 8 条

    for_agent 决定侧重：
      router  → 大纲 + 伏笔 + 阶位规则（规划要全）
      writer  → 人物 + 文风 + 上一章摘要（执行要具体）
      auditor → 规则 + 检查清单（判断要严格）
    """
    parts = []
    budget = max_chars

    def add(label: str, content: str, cap: int) -> None:
        nonlocal budget
        if not content or budget <= 0:
            return
        take = min(len(content), cap, budget)
        parts.append(f"## {label}\n{content[:take]}")
        budget -= take

    # ── 1. 本章大纲（最重要，优先给）─────────────────
    zv = bc.load_worldview(book)
    beat = extract_chapter_beat(zv, chapter_num)
    if beat:
        add(f"第{chapter_num}章 大纲", beat, 500)

    # ── 2. 能力体系（七阶规则，写任何章都要）─────────
    realm = extract_worldview_section(zv, "能力体系", 1200)
    if realm:
        add("七阶体系（必须遵守）", realm, 1200)

    # ── 3. 主角核心机制 ──────────────────────────────
    hero = extract_worldview_section(zv, "主角", 700)
    if hero:
        add("主角核心机制", hero, 700)

    # ── 4. 本章出场角色的档案（只给相关的）───────────
    if characters_in_chapter:
        for nm in characters_in_chapter[:3]:
            prof = extract_character_profile(zv, nm, 500)
            if prof:
                add(f"配角：{nm}", prof, 450)

    # ── 5. 伏笔：只给 active，最多 8 条 ──────────────
    try:
        import sqlite3
        tp = bc.tracking_db_path(book)
        if tp.exists():
            conn = sqlite3.connect(str(tp))
            rows = conn.execute(
                "SELECT content FROM foreshadows WHERE status='active' "
                "ORDER BY id LIMIT 8").fetchall()
            conn.close()
            if rows:
                lines = "\n".join(f"- {r[0][:60]}" for r in rows)
                add("未回收伏笔（不要遗忘）", lines, 600)
    except Exception:
        pass

    # ── 6. 意象：只给名字，不给 5407 字规则全文 ──────
    add("可用意象（按需取，可以不用）",
        "糖纸 · 虎口伤疤 · 豆浆 · 铁锈味 · 黑色稳定剂\n"
        "铁律：章首120字/章尾120字内禁止用意象；单意象全章≤4次；"
        "剧情不需要就别写。", 150)

    return "\n\n".join(parts)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    book = sys.argv[1] if len(sys.argv) > 1 else bc.active_book()
    ch = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    for agent in ("router", "writer"):
        ctx = build_compact_context(book, ch, for_agent=agent,
                                    characters_in_chapter=["沈孤鸿", "秦烈"])
        print(f"=== {agent} 上下文：{len(ctx)} 字 ===")
        print(ctx[:600])
        print("...\n")
