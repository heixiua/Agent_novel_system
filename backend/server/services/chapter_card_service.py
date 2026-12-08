"""第 N 章章纲卡自动生成（一键下一章缺卡时用）。

设计边界：
- 只补“下一章”缺的卡，不覆盖已有卡；已有卡一律以人的文件为准。
- 生成结果落 `outlines/02_章纲卡/第NN章.md`，出场表落
  `canon/chapter_cast_第NN章.md`；伏笔只追加，不覆盖 `canon/伏笔.md`。
- LLM 输出仍要过 `_normalize_card` 的结构校验（五段必须齐），
  写盘走 `book_bootstrap_service.write_card` 的读回校验（T3）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.models import Book


def chapter_card_rel(chapter: int) -> str:
    return f"outlines/02_章纲卡/第{int(chapter):02d}章.md"


def has_chapter_card(root: Path | str, chapter: int) -> bool:
    p = Path(root) / chapter_card_rel(chapter)
    return p.is_file() and p.stat().st_size > 20


def _read(path: Path, limit: int = 0) -> str:
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace")
    return text[:limit] if limit else text


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _one_line(s: str, limit: int = 220) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def _character_entries(root: Path) -> list[dict]:
    data = _load_json(root / "canon" / "characters.json")
    if isinstance(data, dict):
        arr = data.get("characters")
        return [c for c in arr if isinstance(c, dict)] if isinstance(arr, list) else []
    return [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []


def _premise(root: Path) -> str:
    data = _load_json(root / "outlines" / "00_元数据" / "book.json") or {}
    if isinstance(data, dict):
        return _one_line(data.get("one_line_idea") or data.get("logline") or "")
    return ""


def _protagonist(root: Path) -> tuple[str, str]:
    entries = _character_entries(root)
    pick = None
    for c in entries:
        tier = str(c.get("tier") or "").upper()
        if tier in ("A", "主角", "PROTAGONIST"):
            pick = c
            break
    if pick is None and entries:
        pick = entries[0]
    if not pick:
        return "", "（角色表未提供；按书名与世界观自行确定本章 POV 主角）"
    name = str(pick.get("id") or pick.get("name") or "").strip()
    brief = {
        "name": name,
        "role": _one_line(pick.get("role") or pick.get("identity") or ""),
        "description": _one_line(pick.get("description") or pick.get("bio") or ""),
        "voice": _one_line(pick.get("voice") or ""),
        "syntax_ban": _one_line(pick.get("syntax_ban") or ""),
    }
    return name, json.dumps(brief, ensure_ascii=False, indent=2)


def _characters_block(root: Path) -> str:
    entries = _character_entries(root)
    lines: list[str] = []
    for c in entries[:24]:
        name = str(c.get("id") or c.get("name") or "").strip()
        if not name:
            continue
        bits = []
        role = _one_line(c.get("role") or c.get("identity") or "", 60)
        if role:
            bits.append(role)
        desc = _one_line(c.get("description") or c.get("bio") or "", 180)
        if desc:
            bits.append(desc)
        voice = _one_line(c.get("voice") or "", 100)
        if voice:
            bits.append(f"声纹：{voice}")
        lines.append(f"- {name}：" + "；".join(bits))
    if lines:
        return "\n".join(lines)
    return _read(root / "canon" / "角色.md", 2200) or "（角色表未提供）"


def _previous_state(root: Path, chapter: int) -> str:
    prev = int(chapter) - 1
    if prev <= 0:
        return "（本章是开篇，没有上一章；按卷纲建立开场事件）"
    data = _load_json(root / "canon" / "chapter_continuity.json") or {}
    ch = {}
    if isinstance(data, dict):
        ch = (data.get("chapters") or {}).get(str(prev)) or {}
    bits: list[str] = []
    if isinstance(ch, dict):
        if ch.get("start") or ch.get("end"):
            bits.append(f"时间：{ch.get('start', '?')} → {ch.get('end', '?')}")
        if ch.get("main_place"):
            bits.append(f"主场景：{ch['main_place']}")
        if ch.get("places"):
            bits.append("涉及地点：" + "、".join(map(str, ch["places"])))
        if ch.get("cast"):
            bits.append("出场：" + "、".join(map(str, ch["cast"])))
        if ch.get("summary"):
            bits.append("摘要：" + str(ch["summary"]))
    if not bits:
        body = _read(root / "chapters" / f"第{prev:02d}章.md")
        if body.strip():
            bits.append("上一章结尾：" + _one_line(body[-700:], 700))
        cast = _read(root / "canon" / f"chapter_cast_第{prev:02d}章.md", 600)
        if cast.strip():
            bits.append("上一章出场表：\n" + cast)
    return "\n".join(bits) or "（上一章档案未整理；不要凭空补上一章未发生的事）"


def _previous_summaries(root: Path, chapter: int, limit: int = 3) -> str:
    data = _load_json(root / "canon" / "chapter_continuity.json") or {}
    chapters = data.get("chapters") if isinstance(data, dict) else {}
    if not isinstance(chapters, dict):
        return "（无）"
    rows: list[tuple[int, dict]] = []
    for k, v in chapters.items():
        try:
            n = int(k)
        except (TypeError, ValueError):
            continue
        if n < int(chapter) and isinstance(v, dict):
            rows.append((n, v))
    rows.sort(key=lambda x: x[0])
    lines: list[str] = []
    for n, v in rows[-limit:]:
        summary = str(v.get("summary") or "").strip()
        if summary:
            lines.append(f"第{n}章：{_one_line(summary, 260)}")
    return "\n".join(lines) or "（无）"


async def ensure_chapter_card(
    book: Book,
    chapter: int,
    instruction: str = "",
    hooks: Any = None,
    model: str = "",
) -> dict:
    """确保第 N 章有章纲卡；没有就生成并落盘。

    返回 {ok, generated, path, title, files, error?}。不抛异常给 worker。
    """
    chapter = int(chapter)
    root = Path(book.content_root)
    rel = chapter_card_rel(chapter)
    if has_chapter_card(root, chapter):
        return {"ok": True, "generated": False, "path": rel, "title": ""}

    if hooks is not None and hooks.cancelled():
        return {"ok": False, "cancelled": True, "error": "用户取消（章纲卡生成前）"}

    try:
        from server.services import llm_service
        from server.prompting.registry import get_prompt

        if hooks is not None:
            hooks.progress("plan", 4, f"第 {chapter} 章缺章纲卡，先自动生成并落盘…")

        writer_model = model or await llm_service.resolve_model_for_role(book.owner_id, "writer")
        temperature = await llm_service.resolve_temperature_for_role(book.owner_id, "writer")
        premise = _premise(root)
        protagonist_name, protagonist_json = _protagonist(root)
        prompt = get_prompt("chapter_card_next").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or "（未给一句话设定；按书名、世界观与卷纲推进，不要新增与口径表冲突的硬事实）",
            worldview=_read(root / "outlines" / "01_大纲与规划" / "世界观设定.md", 2600)
            or "（世界观文件未提供）",
            canon=_read(root / "canon" / "口径表.md", 2600) or "（口径表未提供）",
            volume=_read(root / "outlines" / "01_大纲与规划" / "总纲_第1卷.md", 2400)
            or "（卷纲未提供；按上一章结尾自然推进，不要跳阶段）",
            protagonist=protagonist_json,
            characters=_characters_block(root),
            chapter_number=str(chapter),
            instruction=(instruction or "").strip() or "（无额外要求；按卷纲自然推进，不要跳阶段）",
            previous_state=_previous_state(root, chapter),
            previous_summaries=_previous_summaries(root, chapter),
        )
        r = llm_service._chat(
            "writer",
            [{"role": "user", "content": prompt}],
            max_tokens=6000,
            timeout=300,
            model=writer_model,
            temperature=temperature,
            cancel_check=hooks.cancelled if hooks is not None else None,
        )
        if hooks is not None and hooks.cancelled():
            return {"ok": False, "cancelled": True, "error": "用户取消（章纲卡生成中止）"}
        if not r.get("ok"):
            return {"ok": False, "error": f"章纲卡模型调用失败：{r.get('error') or '未知错误'}"}

        raw = llm_service.parse_json_loose(r.get("text") or "")
        if not isinstance(raw, dict):
            preview = _one_line(r.get("text") or "", 400)
            return {
                "ok": False,
                "error": f"章纲卡没有返回合法 JSON（长度 {len(r.get('text') or '')}；前 400 字：{preview}）",
            }
        from server.services.book_bootstrap_service import _normalize_card, write_card

        try:
            card = _normalize_card(raw, {"protagonist": {"name": protagonist_name}})
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"章纲卡结构不完整：{e}"}

        # 生成期间可能已有人补卡：不覆盖人的文件。
        if has_chapter_card(root, chapter):
            return {"ok": True, "generated": False, "path": rel, "title": ""}

        files = write_card(book, card, chapter=chapter)
        title = str(card.get("chapter_title") or "").strip()
        if hooks is not None:
            hooks.progress("plan", 8, f"第 {chapter} 章章纲卡已生成：{title or rel}")
        return {
            "ok": True,
            "generated": True,
            "path": rel,
            "title": title,
            "files": sorted(files),
            "model": r.get("model"),
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"章纲卡生成失败：{e}"}
