# -*- coding: utf-8 -*-
"""state_events —— 导演台「排片 / 事件时间线 / 双向对账」数据层。

工坊 v2 游戏化（2026-11-09）：作者像 GM 一样按章排片（挂彩 / 获得 / 失去 /
状态变化 / 装备 / 回收伏笔），排片注入细纲 prompt 逼 Writer 落实；章节成文后再
回读正文对账，没落实的标红 —— 把「伏笔只埋不收」从作者脑子里的隐性计划变成
可验收的 action item（思路参考 Questquill 的 consistency checker）。

设计约束（与作者定案）：
  - **方案 A：章节级排片**。v1 只按 chapter 排，不做节拍编辑 UI。
  - `beat` 字段**预留但不使用**，将来升级方案 B（五段式节拍时间轴）时无需迁移表。
  - 一张表同时承担：挂彩记录 / 装备归属 / 账本推进 / 状态变化 / 角色时间线，
    不再拆三张表。
  - 数据落在**追踪库**（书库/<书>/05_追踪库/<书>.db），与 entities/foreshadows 同库，
    删书时一并删净，不新增外部目录。

source 语义：
  planned   —— 人工在导演台排的片（对账对象）
  extracted —— AI 从正文抽出的既成事实（只进时间线，不参与「没落实」告警）

对账是**确定性关键词命中**，不是 LLM 判定：宁可漏报也不误报，界面明确标注
「关键词命中 ≠ 文笔达标，仍需人工验收」。
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

import book_context as bc

# kind → 中文标签 / 图标字符（纯文字，不引图片资源）
KIND_LABELS = {
    "wound": "挂彩",
    "gain": "获得",
    "lose": "失去",
    "status": "状态",
    "equip": "装备",
    "foreshadow": "伏笔",
    "event": "事件",
}
VALID_KINDS = tuple(KIND_LABELS)
VALID_SOURCES = ("planned", "extracted")

_DDL = """
CREATE TABLE IF NOT EXISTS state_events (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  book            TEXT NOT NULL,
  chapter         INTEGER NOT NULL,
  beat            TEXT DEFAULT '',       -- 预留：方案B 节拍级排片（v1 恒为空）
  entity_code     TEXT DEFAULT '',
  entity_name     TEXT DEFAULT '',
  kind            TEXT NOT NULL DEFAULT 'status',
  detail          TEXT NOT NULL DEFAULT '',
  check_words     TEXT DEFAULT '',       -- 对账关键词（逗号分隔），空=从 detail 派生
  source          TEXT DEFAULT 'planned',
  applied         INTEGER DEFAULT 0,     -- 成文对账：正文落实了吗
  applied_chapter INTEGER,
  created_at      TEXT,
  updated_at      TEXT
);
"""
_DDL_INDEX = ("CREATE INDEX IF NOT EXISTS idx_state_events_book_chapter "
              "ON state_events(book, chapter)")
_DDL_INDEX2 = ("CREATE INDEX IF NOT EXISTS idx_state_events_entity "
               "ON state_events(book, entity_name)")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _connect(book: str):
    """连追踪库并建表。追踪库不存在时返回 None（新书，不凭空造库）。"""
    tp = bc.tracking_db_path(book)
    if not tp.exists():
        return None
    conn = sqlite3.connect(tp)
    conn.row_factory = sqlite3.Row
    conn.execute(_DDL)
    conn.execute(_DDL_INDEX)
    conn.execute(_DDL_INDEX2)
    conn.commit()
    return conn


def _row_to_dict(r) -> dict:
    d = dict(r)
    d["kind_label"] = KIND_LABELS.get(d.get("kind", ""), d.get("kind", ""))
    d["applied"] = bool(d.get("applied"))
    return d


# ----------------------------------------------------------------- 读
def list_events(book: str, chapter: Optional[int] = None,
                entity: str = "", kind: str = "",
                source: str = "", limit: int = 500) -> list:
    """列事件。entity 同时匹配 entity_name 与 entity_code 的包含关系。"""
    conn = _connect(book)
    if conn is None:
        return []
    where = ["book = ?"]
    params: list = [book]
    if chapter is not None:
        where.append("chapter = ?")
        params.append(chapter)
    if entity:
        where.append("(entity_name LIKE ? OR entity_code LIKE ?)")
        params += [f"%{entity}%", f"%{entity}%"]
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if source:
        where.append("source = ?")
        params.append(source)
    try:
        rows = conn.execute(
            f"SELECT * FROM state_events WHERE {' AND '.join(where)} "
            f"ORDER BY chapter ASC, id ASC LIMIT ?",
            (*params, limit)).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def timeline_for_entity(book: str, entity_name: str) -> list:
    """角色详情「事件时间线」：该角色的全部事件，按章排序。"""
    return list_events(book, entity=entity_name)


def plans_for_prompt(book: str, chapter: int) -> str:
    """给 router/writer 的硬指令段。无排片时返回空串（不污染 prompt）。

    只在 chapter 精确匹配时注入 —— 方案 A 章节级排片，不跨章带。
    """
    plans = [e for e in list_events(book, chapter=chapter, source="planned")
             if not e["applied"]]
    if not plans:
        return ""
    lines = [
        "",
        "🔴🔴🔴 导演台排片（GM 指令，本章必须逐条落实，优先级高于其他建议）🔴🔴🔴",
        "以下是作者预先排好的本章事件。每一条都要在正文里**用具体动作/细节写出来**，",
        "禁止只在旁白里一句带过，禁止遗漏。写完后系统会自动对照正文核验：",
    ]
    for i, p in enumerate(plans, 1):
        who = p.get("entity_name") or "（未指定角色）"
        lines.append(f"  {i}. [{p['kind_label']}] {who}：{p['detail']}")
    lines.append("🔴 排片是硬指标，不是参考。漏一条，本章视为未达标。")
    return "\n".join(lines)


def plans_summary(book: str, chapter: int) -> dict:
    """导演台顶部状态：本章排了几条、落实几条、未落实几条。"""
    all_p = list_events(book, chapter=chapter, source="planned")
    applied = [p for p in all_p if p["applied"]]
    return {
        "chapter": chapter,
        "total": len(all_p),
        "applied": len(applied),
        "pending": len(all_p) - len(applied),
    }


# ----------------------------------------------------------------- 写
def add_plan(book: str, chapter: int, kind: str, detail: str,
             entity_name: str = "", entity_code: str = "",
             check_words: str = "", beat: str = "") -> dict:
    """新增一条排片。beat 只在方案 B 启用，v1 恒为空。"""
    if chapter <= 0:
        raise ValueError("chapter 必须是正整数")
    if kind not in VALID_KINDS:
        raise ValueError(f"kind 必须是 {VALID_KINDS}")
    if not detail.strip():
        raise ValueError("detail 不能为空")
    conn = _connect(book)
    if conn is None:
        raise RuntimeError("该书还没有追踪库，请先跑一章或初始化实体表")
    now = _now()
    try:
        cur = conn.execute(
            "INSERT INTO state_events "
            "(book, chapter, beat, entity_code, entity_name, kind, detail, "
            " check_words, source, applied, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,0,?,?)",
            (book, chapter, beat, entity_code, entity_name, kind,
             detail.strip(), check_words.strip(), "planned", now, now))
        conn.commit()
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM state_events WHERE id=?",
                           (new_id,)).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


def delete_plan(book: str, plan_id: int) -> bool:
    conn = _connect(book)
    if conn is None:
        return False
    try:
        cur = conn.execute("DELETE FROM state_events WHERE id=? AND book=?",
                           (plan_id, book))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def set_applied(book: str, plan_id: int, applied: bool) -> bool:
    """人工复核后手动改落实状态（对账只是关键词命中，允许人工推翻）。"""
    conn = _connect(book)
    if conn is None:
        return False
    try:
        cur = conn.execute(
            "UPDATE state_events SET applied=?, applied_chapter="
            "CASE WHEN ?=1 THEN COALESCE(applied_chapter, chapter) ELSE NULL END, "
            "updated_at=? WHERE id=? AND book=?",
            (1 if applied else 0, 1 if applied else 0, _now(), plan_id, book))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def add_extracted(book: str, chapter: int, kind: str, detail: str,
                  entity_name: str = "", entity_code: str = "") -> dict:
    """AI 抽取的既成事实：只进时间线，不参与对账告警。"""
    conn = _connect(book)
    if conn is None:
        return {}
    now = _now()
    try:
        cur = conn.execute(
            "INSERT INTO state_events "
            "(book, chapter, beat, entity_code, entity_name, kind, detail, "
            " check_words, source, applied, applied_chapter, created_at, updated_at) "
            "VALUES (?,?,'',?,?,?,?,'','extracted',1,?,?,?)",
            (book, chapter, entity_code, entity_name, kind, detail.strip(),
             chapter, now, now))
        conn.commit()
        row = conn.execute("SELECT * FROM state_events WHERE id=?",
                           (cur.lastrowid,)).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


# ------------------------------------------------------------- 对账
def _chapter_text(book: str, chapter: int) -> tuple[str, str]:
    """读第 N 章正文（草稿优先，其次定稿归档）。返回 (文本, 来源名)。"""
    candidates = [
        (bc.chapters_dir(book) / f"第{chapter:02d}章.md", "草稿"),
        (bc.archive_dir(book) / f"第{chapter:02d}章_最终定稿.md", "定稿"),
        (bc.chapters_dir(book) / f"第{chapter}章.md", "草稿"),
    ]
    for p, label in candidates:
        if p.exists():
            text = p.read_text(encoding="utf-8")
            # 剥掉末尾登记块，避免 JSON 字段造成假命中
            if "```json" in text:
                text = text.split("```json")[0]
            return text, f"{label} {p.name}"
    return "", ""


def _derive_check_words(detail: str, entity_name: str) -> list:
    """从 detail 派生对账关键词：按标点切块，取长度≥2 的中文片段。"""
    chunks = re.split(r"[，,。；;：:、\s（）()【】\[\]「」“”\"']+", detail)
    words = [c for c in chunks if len(c) >= 2 and re.search(r"[\u4e00-\u9fff]", c)]
    return words[:5]


def reconcile_chapter(book: str, chapter: int) -> dict:
    """双向对账：本章每条 planned 排片，正文里落实了吗？

    判定为**确定性关键词命中**（不是 LLM）：
      words = check_words（显式）或 从 detail 派生
      hit   = 正文包含这些词的个数
      applied = (角色名出现在正文 且 hit>=1) 或 hit >= ceil(len(words)/2)
    宁可漏报也不误报；返回里带 hit/total 让界面显示「命中 2/4」而不是只给布尔。
    """
    import math
    text, source = _chapter_text(book, chapter)
    plans = list_events(book, chapter=chapter, source="planned")
    results = []
    if not text:
        return {"ok": False, "error": f"找不到第{chapter}章正文，无法对账",
                "chapter": chapter, "source": source, "results": [],
                "summary": plans_summary(book, chapter)}
    for p in plans:
        explicit = [w.strip() for w in (p.get("check_words") or "").split(",")
                    if w.strip()]
        words = explicit or _derive_check_words(p["detail"], p.get("entity_name", ""))
        if not words:
            words = [p["entity_name"]] if p.get("entity_name") else []
        hit = [w for w in words if w and w in text]
        # 只用「命中词数 ≥ 检查词数的一半」判定。
        # 旧逻辑还有一条 (角色名在正文 且 命中≥1)，实测会误报：排片
        # 「秦烈左臂被陨石砸中骨折」，正文里出现「秦烈」就把整条判成落实了，
        # 而陨石/骨折根本没写。角色名往往本来就在正文里，不能当落实证据。
        applied = len(words) > 0 and len(hit) >= math.ceil(len(words) / 2)
        # 只在「由未落实变已落实」时写库，不反向覆盖人工已确认的结果
        if applied and not p["applied"]:
            set_applied(book, p["id"], True)
        results.append({
            "id": p["id"], "kind": p["kind"], "kindLabel": p["kind_label"],
            "entity": p.get("entity_name", ""), "detail": p["detail"],
            "words": words, "hit": hit, "total": len(words),
            "applied": bool(applied or p["applied"]),
            "wasApplied": bool(p["applied"]),
        })
    return {
        "ok": True, "chapter": chapter, "source": source,
        "results": results,
        "summary": plans_summary(book, chapter),
        "note": "关键词命中 ≠ 文笔达标，仍需人工验收（点「已落实」可手动确认）",
    }


# ------------------------------------------------------------- CLI 自检
if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="state_events 自检")
    ap.add_argument("--book", default=None)
    ap.add_argument("--chapter", type=int, default=0)
    args = ap.parse_args()
    bk = args.book or bc.active_book()
    conn = _connect(bk)
    if conn is None:
        print(f"追踪库不存在: {bc.tracking_db_path(bk)}")
    else:
        n = conn.execute("SELECT COUNT(*) FROM state_events").fetchone()[0]
        conn.close()
        print(f"book={bk} state_events 行数={n}")
        if args.chapter:
            print(json.dumps(reconcile_chapter(bk, args.chapter),
                             ensure_ascii=False, indent=2))
