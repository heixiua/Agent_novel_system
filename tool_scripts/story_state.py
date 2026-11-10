# -*- coding: utf-8 -*-
"""story_state.py — 长篇一致性三件套（P1 · 2026-11-10）

解决三个问题（调研 qma i/ainovel-cli/novel-studio 后的取舍）：

  1. **角色状态机**：人物只知道"初始档案"，写到第 20 章不知道谁伤了、
     谁在哪、谁知道什么 —— 于是出现"人物知道不该知道的"。
     本模块每章归档时抽取状态变化，追加成日志；写章时注入**当前**状态。

  2. **伏笔闭环**：卷纲列了 F001-F004 就完了，埋了不收。
     本模块维护台账（planted / planned_payoff / resolved / abandoned），
     写章前提醒"本弧该收哪条"，写章后检测并自动标记 resolved。

  3. **三级摘要**：章摘要（200字）→ 弧摘要（500字）→ 卷摘要（1000字）。
     写第 N 章时：最近 3 章给章摘要，本弧其余给弧摘要，之前各卷给卷摘要。
     既保住连续性，又不会把上下文撑爆。

存储：全部落在 05_追踪库/story_state.db（与 state_events 分开，
避免动到既有排片逻辑）。纯标准库，无第三方依赖。
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

SCHEMA = """
CREATE TABLE IF NOT EXISTS character_state (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book TEXT NOT NULL,
    chapter INTEGER NOT NULL,
    character TEXT NOT NULL,
    location TEXT,
    injuries TEXT,          -- JSON 数组
    condition TEXT,
    possessions TEXT,       -- JSON 数组
    knows TEXT,             -- JSON 数组：他知道了什么
    unknown TEXT,           -- JSON 数组：仍不知道的关键信息
    hiding TEXT,            -- JSON 数组：他在瞒什么
    relations TEXT,         -- JSON：{对方: {trust:0-1, note:""}}
    created_at TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(book, chapter, character)
);

CREATE TABLE IF NOT EXISTS chapter_summary (
    book TEXT NOT NULL,
    chapter INTEGER NOT NULL,
    level TEXT NOT NULL,            -- chapter / arc / volume
    scope TEXT,                     -- arc 名 或 volume 号
    summary TEXT NOT NULL,
    key_facts TEXT,                 -- JSON 数组
    created_at TEXT DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (book, level, chapter, scope)
);
"""


def _db_path(book: str) -> Path:
    p = bc.book_root(book) / "05_追踪库" / "story_state.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _conn(book: str) -> sqlite3.Connection:
    c = sqlite3.connect(str(_db_path(book)))
    c.executescript(SCHEMA)
    return c


# ─────────────────────────────────────────────────────────────────
# 一、角色状态机
# ─────────────────────────────────────────────────────────────────

def record_character_state(book: str, chapter: int, state: Dict[str, Any]) -> None:
    """写入某个角色在某章的状态（同章同角色覆盖）。

    state 形如：
      {"character":"陈疾","location":"十里铺→渭水湾",
       "injuries":["肺旧伤发作"],"condition":"极度疲惫",
       "possessions":["急脚递木牌"],"knows":["蜡封文书"],
       "unknown":["信被换过"],"hiding":[],"relations":{"老贺":{"trust":0.7}}}
    """
    name = (state.get("character") or "").strip()
    if not name:
        return
    def js(k):
        v = state.get(k)
        return json.dumps(v if v is not None else [], ensure_ascii=False)
    c = _conn(book)
    try:
        c.execute(
            """INSERT INTO character_state
               (book, chapter, character, location, injuries, condition,
                possessions, knows, unknown, hiding, relations)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(book, chapter, character) DO UPDATE SET
                 location=excluded.location, injuries=excluded.injuries,
                 condition=excluded.condition, possessions=excluded.possessions,
                 knows=excluded.knows, unknown=excluded.unknown,
                 hiding=excluded.hiding, relations=excluded.relations""",
            (book, chapter, name, state.get("location", ""),
             js("injuries"), state.get("condition", ""), js("possessions"),
             js("knows"), js("unknown"), js("hiding"), js("relations")))
        c.commit()
    finally:
        c.close()


def get_character_state(book: str, up_to_chapter: int,
                        names: Optional[List[str]] = None) -> Dict[str, Dict]:
    """取每个角色在「截至第 up_to_chapter 章」的最新状态（累积）。"""
    c = _conn(book)
    try:
        rows = c.execute(
            """SELECT character, chapter, location, injuries, condition,
                      possessions, knows, unknown, hiding, relations
               FROM character_state
               WHERE book=? AND chapter<=?
               ORDER BY character, chapter""",
            (book, up_to_chapter)).fetchall()
    finally:
        c.close()

    out: Dict[str, Dict] = {}
    for (ch, chap, loc, inj, cond, poss, knows, unknown, hiding, rel) in rows:
        if names and ch not in names:
            continue
        try:
            rec = out.get(ch) or {
                "character": ch, "location": "", "injuries": [],
                "condition": "", "possessions": [], "knows": [],
                "unknown": [], "hiding": [], "relations": {}}
            # 后面章的覆盖前面
            rec["chapter"] = chap
            if loc:
                rec["location"] = loc
            if cond:
                rec["condition"] = cond
            for key, val in (("injuries", inj), ("possessions", poss),
                             ("knows", knows), ("unknown", unknown),
                             ("hiding", hiding)):
                # knows 累积（知道过就一直知道），其余覆盖
                parsed = json.loads(val) if val else []
                if key == "knows":
                    rec[key] = sorted(set(rec[key]) | set(parsed))
                else:
                    rec[key] = parsed
            if rel:
                rec["relations"] = json.loads(rel)
            out[ch] = rec
        except (json.JSONDecodeError, TypeError):
            continue
    return out


def render_character_state_block(book: str, chapter: int,
                                 names: List[str]) -> str:
    """渲染成 prompt 段：出场角色的「当前」状态（不是初始档案）。"""
    if not names:
        return ""
    st = get_character_state(book, max(chapter - 1, 0), names)
    if not st:
        return ""
    lines = []
    for nm in names:
        s = st.get(nm)
        if not s:
            continue
        parts = [f"### {nm}（截至第{s.get('chapter','?')}章）"]
        if s.get("location"):
            parts.append(f"- 位置：{s['location']}")
        if s.get("condition"):
            parts.append(f"- 状态：{s['condition']}")
        if s.get("injuries"):
            parts.append(f"- 伤势：{'；'.join(s['injuries'])}")
        if s.get("possessions"):
            parts.append(f"- 持有：{'；'.join(s['possessions'])}")
        if s.get("knows"):
            parts.append(f"- 已知：{'；'.join(s['knows'][:6])}")
        if s.get("unknown"):
            parts.append(f"- 🔴 尚不知道（绝不能说出/察觉）：{'；'.join(s['unknown'][:6])}")
        if s.get("hiding"):
            parts.append(f"- 在瞒：{'；'.join(s['hiding'][:4])}")
        lines.append("\n".join(parts))
    if not lines:
        return ""
    return ("## 出场角色【当前状态】（写前必读：与「初始档案」不同，"
            "这是截至上一章的累积）\n"
            + "\n\n".join(lines))


# ─────────────────────────────────────────────────────────────────
# 二、伏笔闭环
# ─────────────────────────────────────────────────────────────────

def upsert_foreshadow(book: str, code: str, title: str,
                      planted_chapter: Optional[int] = None,
                      planned_payoff_arc: str = "",
                      note: str = "") -> None:
    """登记/更新伏笔。

    ★ 2026-11-10 架构统一：**不再自建 foreshadow 表**。
    tracking_system 早就有 foreshadows 表（含 mentioned / risk /
    known_by / revealed_to_reader 等更完整字段），两套并存会互相覆盖：
    实测同一批 F001-F003 被新旧系统各写一遍，F004 报「不存在」。
    所以这里改为直接读写 tracking_system 的 foreshadows 表，
    弧计划（planned_payoff_arc）用它的 `type` 字段承载（格式 "arc:V1-A"）。
    """
    try:
        from tracking_system import TrackingSystem
        ts = TrackingSystem(book)
        ts.add_foreshadow({
            "code": code,
            "content": title,
            "type": f"arc:{planned_payoff_arc}" if planned_payoff_arc else "",
            "planted_chapter": planted_chapter,
        })
        return
    except Exception:
        pass
    # 兜底：直接写库（tracking_system 不可用时）
    tp = bc.tracking_db_path(book)
    if not tp.exists():
        return
    c = sqlite3.connect(str(tp))
    try:
        c.execute(
            """INSERT INTO foreshadows (book, code, content, type,
                                        planted_chapter, status)
               VALUES (?,?,?,?,?,'active')
               ON CONFLICT(book, content) DO UPDATE SET
                 code=excluded.code, type=excluded.type,
                 planted_chapter=COALESCE(excluded.planted_chapter,
                                          foreshadows.planted_chapter)""",
            (book, code, title,
             f"arc:{planned_payoff_arc}" if planned_payoff_arc else "",
             planted_chapter))
        c.commit()
    finally:
        c.close()


def resolve_foreshadow(book: str, code: str, chapter: int) -> bool:
    tp = bc.tracking_db_path(book)
    if not tp.exists():
        return False
    c = sqlite3.connect(str(tp))
    try:
        cur = c.execute(
            "UPDATE foreshadows SET status='resolved', resolved_chapter=? "
            "WHERE book=? AND code=? AND COALESCE(status,'active')='active'",
            (chapter, book, code))
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()


def active_foreshadows(book: str) -> List[Dict]:
    """读 tracking_system 的 foreshadows 表（唯一真源）。"""
    tp = bc.tracking_db_path(book)
    if not tp.exists():
        return []
    c = sqlite3.connect(str(tp))
    try:
        rows = c.execute(
            """SELECT code, content, planted_chapter, type, risk
               FROM foreshadows
               WHERE book=? AND COALESCE(status,'active')='active'
               ORDER BY code""", (book,)).fetchall()
    finally:
        c.close()
    out = []
    for (code, content, planted, typ, risk) in rows:
        arc = ""
        if isinstance(typ, str) and typ.startswith("arc:"):
            arc = typ[4:]
        out.append({"code": code or "", "title": content,
                    "planted_chapter": planted,
                    "planned_payoff_arc": arc, "note": risk or ""})
    return out


def render_foreshadow_block(book: str, chapter: int, arc_name: str = "") -> str:
    """渲染「本弧该收的伏笔」提醒。"""
    act = active_foreshadows(book)
    if not act:
        return ""
    due, others = [], []
    for f in act:
        arc = (f.get("planned_payoff_arc") or "").strip()
        # 本弧匹配：planned_payoff_arc 含本弧标识（如 "V1-A"）
        if arc and arc_name and arc.split()[0] in arc_name:
            due.append(f)
        elif not arc and f.get("planted_chapter") and \
                chapter - int(f["planted_chapter"]) >= 15:
            due.append(f)   # 埋了 15 章还没计划，提醒别忘
        else:
            others.append(f)

    lines = []
    if due:
        lines.append("## 🔴 本弧应处理/回收的伏笔（漏了就是坑）")
        for f in due:
            lines.append(f"- **{f['code']}** {f['title']}"
                         f"（第{f.get('planted_chapter','?')}章埋）"
                         + (f" 计划：{f['planned_payoff_arc']}" if f.get("planned_payoff_arc") else ""))
    if others:
        lines.append("\n## 其他未收伏笔（本章可顺带推进，不强制）")
        lines.append("\n".join(f"- {f['code']} {f['title']}" for f in others[:8]))
    return "\n".join(lines)


def detect_resolved_from_text(book: str, chapter: int, text: str) -> List[str]:
    """粗检：本章正文里是否出现了某条伏笔的标题关键词。
    仅作**提示**——真正的判定由 auditor LLM 做，这里给确定性兜底。
    """
    hit = []
    for f in active_foreshadows(book):
        title = f["title"]
        # 取标题里最长的 2-4 个中文片段当特征词
        frags = [w for w in re.findall(r"[\u4e00-\u9fa5]{2,4}", title)]
        if not frags:
            continue
        if any(w in text for w in frags[:3]):
            if resolve_foreshadow(book, f["code"], chapter):
                hit.append(f["code"])
    return hit


# ─────────────────────────────────────────────────────────────────
# 三、三级摘要
# ─────────────────────────────────────────────────────────────────

def save_summary(book: str, level: str, chapter: int, summary: str,
                 scope: str = "", key_facts: Optional[List[str]] = None) -> None:
    c = _conn(book)
    try:
        c.execute(
            """INSERT INTO chapter_summary
               (book, level, chapter, scope, summary, key_facts)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(book, level, chapter, scope) DO UPDATE SET
                 summary=excluded.summary, key_facts=excluded.key_facts""",
            (book, level, chapter, scope or "", summary,
             json.dumps(key_facts or [], ensure_ascii=False)))
        c.commit()
    finally:
        c.close()


def get_recent_chapter_summaries(book: str, before_chapter: int,
                                 n: int = 3) -> List[Dict]:
    c = _conn(book)
    try:
        rows = c.execute(
            """SELECT chapter, summary FROM chapter_summary
               WHERE book=? AND level='chapter' AND chapter<?
               ORDER BY chapter DESC LIMIT ?""",
            (book, before_chapter, n)).fetchall()
    finally:
        c.close()
    return [{"chapter": r[0], "summary": r[1]} for r in reversed(rows)]


def get_arc_summary(book: str, scope: str) -> str:
    c = _conn(book)
    try:
        row = c.execute(
            "SELECT summary FROM chapter_summary WHERE book=? AND level='arc' "
            "AND scope=? ORDER BY chapter DESC LIMIT 1", (book, scope)).fetchone()
    finally:
        c.close()
    return row[0] if row else ""


def get_volume_summary(book: str, scope: str) -> str:
    c = _conn(book)
    try:
        row = c.execute(
            "SELECT summary FROM chapter_summary WHERE book=? AND level='volume' "
            "AND scope=? ORDER BY chapter DESC LIMIT 1", (book, scope)).fetchone()
    finally:
        c.close()
    return row[0] if row else ""


def render_summary_block(book: str, chapter: int, arc_name: str = "",
                         volume_scope: str = "V1") -> str:
    """三级摘要块：近 3 章详摘 → 本弧摘要 → 之前各卷摘要。"""
    parts = []
    recent = get_recent_chapter_summaries(book, chapter, 3)
    if recent:
        parts.append("## 最近三章发生了什么（衔接用）")
        parts.extend(f"- 第{r['chapter']}章：{r['summary']}" for r in recent)

    arc_sum = get_arc_summary(book, arc_name) if arc_name else ""
    if arc_sum:
        parts.append(f"\n## 本弧（{arc_name}）前情摘要")
        parts.append(arc_sum)

    vol_sum = get_volume_summary(book, volume_scope)
    if vol_sum:
        parts.append(f"\n## 本卷（{volume_scope}）整体走向")
        parts.append(vol_sum)
    return "\n".join(parts)


# ─────────────────────────────────────────────────────────────────
# CLI（便于单独调试）
# ─────────────────────────────────────────────────────────────────

def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["show", "seed-foreshadows", "foreshadows"])
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, default=1)
    args = ap.parse_args()

    if args.cmd == "show":
        print(render_character_state_block(args.book, args.chapter, []))
        print(render_foreshadow_block(args.book, args.chapter))
        print(render_summary_block(args.book, args.chapter))
    elif args.cmd == "foreshadows":
        for f in active_foreshadows(args.book):
            print(f, )
    elif args.cmd == "seed-foreshadows":
        print("用 --file 或代码调用 upsert_foreshadow 灌入")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
