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
01_代码/codex_config/ 里每个 Agent 本来就有独立 prompt：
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
    ("力量体系", 2500),          # 书专属分级与代价（不再写死"七阶"）
    ("主角", 2000),              # 书专属主角机制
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

    # ── 2. 力量体系（书专属，从世界观设定/规则动态取，不再写死「七阶」）──
    realm = extract_worldview_section(zv, "力量体系", 1200)
    if not realm:
        try:
            import book_profile
            prof = book_profile.load_profile(book)
            if prof.get("realm_order"):
                realm = "分级（低→高）：" + " → ".join(map(str, prof["realm_order"]))
                if prof.get("power_rules_md"):
                    realm += "\n能力铁律：" + prof["power_rules_md"][:400]
            else:
                realm = prof.get("realm_text", "")
        except Exception:
            realm = ""
    if realm:
        add(f"《{book}》力量体系（必须遵守）", realm, 1200)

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

    # ── 4.5 出场角色的【专属微动作】（P0 · 2026-11-10）────────────
    #
    # 质检（style_consistency_check）会检查"每个出场角色至少有一个专属微动作"，
    # 但以前写正文时**根本没人告诉 writer 有哪些微动作** —— 于是质检必然报缺失，
    # 报的还可能是旧书的角色（已修）。现在把本书 rules.json 的
    # character_actions 按出场角色注入，writer 才知道该写什么。
    try:
        _rules = bc.load_rules(book)
        _ca = _rules.get("character_actions") or {}
        if isinstance(_ca, dict) and characters_in_chapter:
            lines = []
            for nm in characters_in_chapter:
                moves = _ca.get(nm)
                if moves:
                    lines.append(f"  · {nm}：{'、'.join(str(m) for m in moves)}")
            if lines:
                add("本章出场角色的专属微动作（每人至少用 1 个，写进动作里，不要旁白说明）",
                    "\n".join(lines), 400)
    except Exception:
        pass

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

    # ── 6. 意象：书专属，从世界观设定动态取，绝不回退到旧书糖纸 ──
    imagery = []
    try:
        import book_profile
        imagery = book_profile.load_profile(book).get("imagery", []) or []
    except Exception:
        imagery = []
    names = " · ".join(imagery) if imagery else "（本书未登记核心意象，按剧情需要自然描写即可，不用凑意象）"
    add("可用意象（按需取，可以不用）",
        names + "\n"
        "铁律：章首120字/章尾120字内禁止用意象；单意象全章≤4次；"
        "剧情不需要就别写。", 150)

    return "\n\n".join(parts)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    book = sys.argv[1] if len(sys.argv) > 1 else bc.active_book()
    ch = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    # 自检用：配角名从 book.json 的主角/设定里取，不写死旧书角色
    demo_chars = sys.argv[3].split(",") if len(sys.argv) > 3 else []
    for agent in ("router", "writer"):
        ctx = build_compact_context(book, ch, for_agent=agent,
                                    characters_in_chapter=demo_chars)
        print(f"=== {agent} 上下文：{len(ctx)} 字 ===")
        print(ctx[:600])
        print("...\n")
