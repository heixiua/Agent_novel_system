# -*- coding: utf-8 -*-
"""阶段AW：硬事实卡 confirmed_facts（C3 人机协同）。

从磁盘可追溯来源抽取 5–10 条极简硬事实候选，供采纳草稿时人工勾选确认：
- chapter_continuity.json：时间锚点 / 地点 / 出场名单 / 章末 ending
- character_state.json：角色身份与本章处境变化
- cross_scene_ledger：custody / releases / returns / time_anchors / identity_tags
- canon/角色.md：角色卡身份简述（只取原文）
- canon/数值总账.json：本章数字条目（有就带上）

硬约束：宁少勿多；每条必须带 source；抽不到就跳过，绝不编造。
人工确认后的条目落 `canon/confirmed_facts.json`：
  {"chapters": {"2": {"items": [{"key","text","source"}], "confirmed_at": "..."}}}
onebrain 注入上一章已确认条目（见 onebrain_service.inputs_from_context）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from server.services.cross_scene_ledger import build_cross_scene_ledger

VALID_KEYS = ("time", "cast", "place", "prop", "number", "event", "hook")
MAX_ITEMS = 10
CONFIRMED_FACTS_REL = "canon/confirmed_facts.json"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else ""


def _read_json(p: Path) -> Any:
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return {}


def _clip(s: Any, limit: int = 90) -> str:
    text = re.sub(r"\s+", " ", str(s or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _md_sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    cur = ""
    buf: list[str] = []
    for line in (text or "").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = m.group(1).strip()
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return {k: v for k, v in out.items() if k}


def _role_cards(root: Path) -> dict[str, str]:
    return _md_sections(_read(root / "canon" / "角色.md"))


def _role_brief(cards: dict[str, str], name: str, limit: int = 55) -> str:
    body = cards.get(name) or ""
    if not body:
        return ""
    alias = ""
    paras: list[str] = []
    for raw in body.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("-"):
            m = re.match(r"^-\s*别名[：:]\s*(.+?)\s*$", s)
            if m:
                alias = m.group(1)
            continue
        m = re.match(r"^别名[：:]\s*(.+?)\s*$", s)
        if m:
            alias = m.group(1)
            continue
        if re.match(r"^(?:外貌|背景|表面追求|深层渴望|弱点|第一卷弧线|声纹|口气样本|禁|深层想要|错误相信|弱点诱饵|关系张力)[：:]", s):
            continue
        paras.append(s)
    brief = _clip(paras[0] if paras else "", limit)
    if alias and brief:
        return f"{brief}（别名：{alias}）"
    return brief or (f"别名：{alias}" if alias else "")


def _chapter_state_entries(state_doc: Any) -> dict[str, dict[str, Any]]:
    """把 character_state.json 规整为 {角色: 本章条目}。"""
    out: dict[str, dict[str, Any]] = {}
    chars = state_doc.get("characters") if isinstance(state_doc, dict) else None
    if not isinstance(chars, dict):
        return out
    return {str(k): v for k, v in chars.items() if isinstance(v, dict)}


def _entry_for_chapter(entries: Any, chapter: int) -> dict[str, Any] | None:
    if not isinstance(entries, list):
        return None
    for item in entries:
        if isinstance(item, dict) and int(item.get("chapter") or 0) == int(chapter):
            return item
    return None


def _chapter_path(root: Path, chapter: int) -> Path:
    for rel in (f"chapters/第{chapter:02d}章.md", f"chapters/第{chapter}章.md"):
        p = root / rel
        if p.is_file():
            return p
    return root / "chapters" / f"第{chapter:02d}章.md"


def _resolve_chapter_text(root: Path, chapter: int, draft_name: str = "") -> tuple[str, str]:
    """读本章正文：优先指定草稿；否则正式章；都没有时取本章最新草稿。返回 (text, source_rel)。"""
    name = Path(draft_name or "").name
    if name and name.endswith(".json"):
        dpath = root / "drafts" / name
        if dpath.is_file():
            data = _read_json(dpath)
            if isinstance(data, dict):
                return str(data.get("text") or ""), f"drafts/{name}"
    cpath = _chapter_path(root, chapter)
    if cpath.is_file():
        text = _read(cpath)
        if text.strip():
            return text, cpath.relative_to(root).as_posix()
    drafts = sorted(
        (root / "drafts").glob(f"ch{int(chapter):02d}_*.json") if (root / "drafts").is_dir() else [],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for dpath in drafts:
        data = _read_json(dpath)
        if isinstance(data, dict) and int(data.get("chapter") or 0) == int(chapter) and str(data.get("text") or "").strip():
            return str(data.get("text") or ""), f"drafts/{dpath.name}"
    return "", ""


def _number_items(root: Path, chapter: int) -> list[dict[str, Any]]:
    doc = _read_json(root / "canon" / "数值总账.json")
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            ch = int(it.get("chapter") or 0)
        except (TypeError, ValueError):
            ch = 0
        if ch == int(chapter):
            out.append(it)
    return out


def build_proposal(root: Path, chapter: int, *, text: str = "", draft_name: str = "") -> dict[str, Any]:
    """确定性抽取硬事实候选（5–10 条，不调模型，不写盘）。"""
    root = Path(root)
    n = int(chapter)
    if not text:
        text, text_rel = _resolve_chapter_text(root, n, draft_name)
    else:
        text_rel = f"chapters/第{n:02d}章.md"
    if not text.strip():
        return {"ok": True, "chapter": n, "available": False, "items": [],
                "count": 0, "reason": "本章还没有正文（正式章/草稿都没有），无法抽取硬事实候选"}

    cont_doc = _read_json(root / "canon" / "chapter_continuity.json")
    cont_ch = ((cont_doc.get("chapters") or {}) if isinstance(cont_doc, dict) else {}).get(str(n)) or {}
    if not isinstance(cont_ch, dict):
        cont_ch = {}
    state_doc = _read_json(root / "canon" / "character_state.json")
    state_map = _chapter_state_entries(state_doc)
    cards = _role_cards(root)

    # 章末 ending：优先 continuity 新字段，旧档案缺字段时从正文现算
    from server.services.archive_build_service import _chapter_ending, _times

    ending = str(cont_ch.get("ending") or "").strip() or _chapter_ending(text)

    items: list[dict[str, Any]] = []

    def add(key: str, text_value: str, source: str) -> None:
        if key not in VALID_KEYS:
            key = "event"
        tv = _clip(text_value, 180)
        if not tv:
            return
        norm = re.sub(r"\s+", "", tv)
        if any(re.sub(r"\s+", "", x["text"]) == norm for x in items):
            return
        items.append({"key": key, "text": tv, "source": source})

    # 1) 时间锚点
    start = str(cont_ch.get("start") or "").strip()
    end = str(cont_ch.get("end") or "").strip()
    if not start and not end:
        start, end = _times(text)
    if start or end:
        add("time", f"时间锚点：{start or '?'} → {end or '?'}",
            "canon/chapter_continuity.json#chapters.%s.start/end" % n)

    # 2) 出场人物（身份/处境）
    cast = [str(x).strip() for x in (cont_ch.get("cast") or []) if str(x).strip()]
    if not cast:
        cast = [name for name in cards if name and name in text]
    cast_names: list[str] = []
    for name in cast:
        if name not in cast_names and name in text:
            cast_names.append(name)
    for name in cast_names[:5]:
        entry = _entry_for_chapter(state_map.get(name), n)
        st = entry.get("state") if isinstance(entry, dict) else {}
        condition = str((st or {}).get("condition") or "").strip() if isinstance(st, dict) else ""
        brief = _role_brief(cards, name)
        if not brief:
            brief = "（角色卡未登记）"
        text_value = f"{name}：{brief}"
        if condition and "本章仅出场" not in condition:
            text_value += f"；本章处境：{_clip(condition, 40)}"
        # 称呼以本章原文为准（如原文称“周老板”，就不让下一章改喊“海老板”）
        if len(name) >= 2:
            vocative = name[0] + "老板"
            if vocative in text:
                text_value += f"；本章称呼：{vocative}（原文）"
        source = f"canon/角色.md#{name}; {text_rel}"
        if entry is not None:
            source += f"; canon/character_state.json#characters.{name}[chapter={n}]"
        add("cast", text_value, source)

    # 3) 地点（只取 chapter_continuity 已登记的；主场景/地点空就留空，不造）
    if cont_ch.get("main_place"):
        add("place", f"主场景：{cont_ch['main_place']}", "canon/chapter_continuity.json#chapters.%s.main_place" % n)
    places = [str(x).strip() for x in (cont_ch.get("places") or []) if str(x).strip()]
    if places:
        add("place", "涉及地点：" + "、".join(places), "canon/chapter_continuity.json#chapters.%s.places" % n)

    # 4) cross_scene_ledger：时间锚点（无 continuity 时兜底）、custody/releases/returns、identity_tags
    ledger: dict[str, Any] = {}
    try:
        ledger = build_cross_scene_ledger(text, characters=cast_names)
    except Exception:  # noqa: BLE001
        ledger = {}

    if not (start or end):
        anchors = [a for a in (ledger.get("time_anchors") or []) if isinstance(a, dict)]
        if anchors:
            last = anchors[-1]
            add("time", f"章末时辰：{last.get('raw') or ''}（{_clip(last.get('sentence'), 60)}）",
                f"cross_scene_ledger.time_anchors; {text_rel}")

    for field_name, label in (("custody", "执物"), ("releases", "放行/释放"), ("returns", "回到")):
        hits = [h for h in (ledger.get(field_name) or []) if isinstance(h, dict)]
        for hit in hits[-2:]:
            raw = str(hit.get("raw") or "").strip()
            sent = _clip(hit.get("sentence"), 60)
            if raw or sent:
                add("prop", f"{label}：{raw}——{sent}" if raw and sent else (raw or sent),
                    f"cross_scene_ledger.{field_name}; {text_rel}")

    tags = [t for t in (ledger.get("identity_tags") or []) if isinstance(t, dict)]
    for tag in tags[:1]:
        add("event", f"身份标签：{tag.get('raw') or ''}（{_clip(tag.get('sentence'), 60)}）",
            f"cross_scene_ledger.identity_tags; {text_rel}")

    # 5) 本章人物处境变化（character_state.changes 第一条）
    for name in cast_names:
        entry = _entry_for_chapter(state_map.get(name), n)
        st = entry.get("state") if isinstance(entry, dict) else {}
        changes = (st or {}).get("changes") if isinstance(st, dict) else None
        if isinstance(changes, list) and changes:
            add("event", f"本章变化（{name}）：{_clip(changes[0], 100)}",
                f"canon/character_state.json#characters.{name}[chapter={n}].changes")
            break

    # 6) 数值总账（本章条目；有就带 1–2 条）
    for it in _number_items(root, n)[:2]:
        txt = str(it.get("text") or it.get("summary") or "").strip()
        if not txt:
            label = str(it.get("label") or it.get("name") or it.get("key") or "").strip()
            val = it.get("value") if it.get("value") is not None else it.get("after")
            if label and val is not None:
                txt = f"{label}：{val}"
        if txt:
            add("number", f"数字：{_clip(txt, 90)}", "canon/数值总账.json#items[chapter=%s]" % n)

    # 7) 章末落点（last complete sentence of ending）
    if ending:
        last_sent = next((s.strip() for s in reversed(re.split(r"(?<=[。！？!?…])\s*", ending)) if s.strip()), "")
        if last_sent:
            add("hook", f"章末停点：{_clip(last_sent, 100)}",
                f"{text_rel}#ending" + ("; canon/chapter_continuity.json" if cont_ch.get("ending") else ""))

    items = items[:MAX_ITEMS]
    return {
        "ok": True,
        "chapter": n,
        "available": True,
        "items": items,
        "count": len(items),
        "source": text_rel,
        "ending": ending,
        "note": "候选只从磁盘可追溯来源抽取（continuity/character_state/cross_scene_ledger/角色卡/数值总账），宁少勿多；人工勾选确认后才落盘。",
    }


def proposal_for_root(root: Path, chapter: int, *, draft_name: str = "") -> dict[str, Any]:
    return build_proposal(root, chapter, draft_name=draft_name)


def _normalize_items(items: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in (items or []):
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "event").strip() or "event"
        if key not in VALID_KEYS:
            key = "event"
        text = _clip(raw.get("text"), 240)
        if not text:
            continue
        source = _clip(raw.get("source"), 200)
        norm = re.sub(r"\s+", "", text)
        if norm in seen:
            continue
        seen.add(norm)
        out.append({"key": key, "text": text, "source": source})
    return out[:MAX_ITEMS]


def confirmed_facts_path(root: Path) -> Path:
    return Path(root) / CONFIRMED_FACTS_REL


def load_confirmed_facts(root: Path, chapter: int) -> list[dict[str, str]]:
    """读某章已确认硬事实；文件/章不存在返回空列表。"""
    doc = _read_json(confirmed_facts_path(root))
    chapters = doc.get("chapters") if isinstance(doc, dict) else None
    if not isinstance(chapters, dict):
        return []
    entry = chapters.get(str(int(chapter)))
    if not isinstance(entry, dict):
        return []
    items = entry.get("items")
    return _normalize_items(items) if isinstance(items, list) else []


def save_confirmed_facts(root: Path, chapter: int, items: Any) -> dict[str, Any]:
    """人工确认后落 canon/confirmed_facts.json（按章 append/覆盖），写后读回校验（T3）。"""
    root = Path(root)
    n = int(chapter)
    clean = _normalize_items(items)
    path = confirmed_facts_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = _read_json(path)
    if not isinstance(doc, dict):
        doc = {}
    chapters = doc.get("chapters")
    if not isinstance(chapters, dict):
        chapters = {}
    record = {
        "items": clean,
        "confirmed_at": datetime.now().isoformat(timespec="seconds"),
    }
    chapters[str(n)] = record
    doc["chapters"] = chapters
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    back_text = path.read_text(encoding="utf-8")
    if back_text != text:
        raise RuntimeError("confirmed_facts.json 写入后读回不一致")
    back = json.loads(back_text)
    if ((back.get("chapters") or {}).get(str(n))) != record:
        raise RuntimeError("confirmed_facts.json 读回内容与写入不一致")
    return {
        "ok": True,
        "chapter": n,
        "items": clean,
        "count": len(clean),
        "confirmed_at": record["confirmed_at"],
        "path": CONFIRMED_FACTS_REL,
    }


def format_confirmed_facts(items: Any) -> str:
    """编号列表：用于 onebrain prompt【上一章已确认硬事实】。"""
    clean = _normalize_items(items)
    return "\n".join(f"{i}. {it['text']}" for i, it in enumerate(clean, 1))