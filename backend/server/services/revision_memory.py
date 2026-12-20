"""改稿经验传递（2026-12-11，对标官方续写页 L65）。

官方原文：「改稿经验会传下去：你改过的地方、退回的意见，会带给下一章的写手」

实现：文件即真源
  - `canon/改稿经验.json`：人工编辑或接口写入（`POST/GET /api/books/{id}/revisions`）
  - 装配层读最近 N 章的改稿点，注入下一章 prompt
  - 不自动猜测"哪里改过"——只认人写进去的记录（硬规矩：不补不猜）
  - 只写 canon/改稿经验.json，不自动采纳正文、不碰正式章

入口（2026-12-11 补）：`server/routers/production.py`
  - POST /api/books/{book_id}/revisions  body {chapter, note, evidence?, by?}
  - GET  /api/books/{book_id}/revisions?before_chapter=N&limit=N

结构：
{
  "version": 1,
  "items": [
    {"chapter": 1, "note": "章末压灯芯改成停在暗记上", "evidence": "原句→改后", "by": "人审"}
  ]
}
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

REL = "canon/改稿经验.json"


def load_items(root: Path) -> list[dict]:
    """读全部人的改稿记录（文件不存在/坏 JSON 一律返回空，不抛）。"""
    p = root / REL
    if not p.is_file():
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    return [x for x in (d.get("items") or []) if isinstance(x, dict)]


def list_revisions(root: Path, before_chapter: int, limit: int = 3) -> list[dict]:
    """取本章之前最近 N 章的人工改稿点。"""
    items = [x for x in load_items(root)
             if int(x.get("chapter") or 0) < before_chapter]
    items.sort(key=lambda x: int(x.get("chapter") or 0), reverse=True)
    return items[:limit]


def add_revision(root: Path, chapter: int, note: str, *, evidence: str = "",
                 by: str = "人审") -> dict[str, Any]:
    """追加一条改稿记录（幂等：同章同 note 不重复）。"""
    note = str(note or "").strip()
    if not note:
        return {"ok": False, "error": "改稿内容为空"}
    p = root / REL
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            d = {}
    else:
        d = {}
    d.setdefault("version", 1)
    items = d.get("items") or []
    if any(int(x.get("chapter") or 0) == int(chapter)
           and str(x.get("note") or "") == note for x in items if isinstance(x, dict)):
        return {"ok": True, "skipped": True, "reason": "已有相同记录"}
    items.append({
        "chapter": int(chapter), "note": note[:300],
        "evidence": str(evidence or "")[:300], "by": str(by or "人审"),
        "at": datetime.now().isoformat(timespec="seconds"),
    })
    d["items"] = items
    payload = json.dumps(d, ensure_ascii=False, indent=2)
    p.write_text(payload, encoding="utf-8")
    if p.read_text(encoding="utf-8") != payload:
        return {"ok": False, "error": "读回不一致"}
    return {"ok": True, "total": len(items)}


def revisions_text(items: list[dict]) -> str:
    """把人工改稿点列表渲染成提示文本，空列表返回空串。"""
    if not items:
        return ""
    rows = ["## 上几章的人工改稿点（写本章时避开同类问题）"]
    for x in items:
        rows.append(f"- 第{x.get('chapter')}章：{x.get('note')}")
        if x.get("evidence"):
            rows.append(f"  - 对照：{str(x['evidence'])[:90]}")
    return "\n".join(rows)
