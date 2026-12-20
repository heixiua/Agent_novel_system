"""跨章记忆继承（阶段X · MiroFish clean-room 借架构）。

缺口：`ChapterRunMemory` 只活在本次生成里，落 `drafts/scene_第NN章_memory.json`；
下一章开跑时不会自动读上一章这份运行记忆。本模块负责：
- `load_prev_chapter_memory(book_root, chapter)`：读上一章运行记忆，按角色汇总；
- `merge_into_context(prev_memory, chapter_memory, present_characters)`：
  只给**本场在场角色**注入（别人的秘密不跨角色串），每角色最多 N 条（配置默认 8），
  与 `must_not_say` 冲突的条目直接丢掉（扣留优先，不许借记忆泄密）。
首章 / 没有上一章文件 / 坏 JSON 一律返回空，不报错。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.config import settings
from lib.path_safety import safe_join

# 渲染顺序：先给"知道/承诺"，再给"说过/看见/听过"，最后是没解决的。
PREV_KEYS: tuple[tuple[str, str], ...] = (
    ("knows", "你知道"),
    ("promised", "你答应过"),
    ("told_by", "别人对你说"),
    ("said", "你说过"),
    ("saw", "你看见"),
    ("heard", "你听见"),
    ("did", "你做过"),
    ("unresolved", "还没解决"),
)


def _prev_memory_path(book_root: Path | str, chapter: int) -> Path:
    return safe_join(book_root, "drafts", f"scene_第{int(chapter):02d}章_memory.json")


def load_prev_chapter_memory(book_root: Path | str, chapter: int) -> dict[str, Any]:
    """读上一章 `drafts/scene_第NN章_memory.json`，按角色汇总。

    返回 `{"chapter": 上一章章号, "characters": {角色: {knows: [...], ...}}}`；
    首章、文件不存在、坏 JSON 都返回 `{}`（调用方无需 try）。
    """
    chapter = int(chapter)
    if chapter <= 1:
        return {}
    prev = chapter - 1
    p = _prev_memory_path(book_root, prev)
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(doc, dict):
        return {}
    scenes = doc.get("scenes") if isinstance(doc.get("scenes"), list) else []
    chars: dict[str, dict[str, list[str]]] = {}
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        rows = scene.get("characters") if isinstance(scene.get("characters"), dict) else {}
        for name, row in rows.items():
            if not isinstance(row, dict):
                continue
            dst = chars.setdefault(str(name), {k: [] for k, _ in PREV_KEYS})
            for key, _ in PREV_KEYS:
                vals = row.get(key) if isinstance(row.get(key), list) else []
                for v in vals:
                    s = str(v or "").strip()
                    if s and s not in dst[key]:
                        dst[key].append(s)
    if not chars:
        return {}
    return {"chapter": prev, "characters": chars}


def _norm_scan(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fff0-9]", "", str(text or ""))


def _withheld_hit(text: str, must_not_say: list[str] | None) -> bool:
    """与 must_not_say 原文（含引号内短词）命中即视为冲突——扣留优先。"""
    body = _norm_scan(text)
    if not body or not must_not_say:
        return False
    for raw_item in must_not_say:
        item = str(raw_item or "")
        candidates = [item]
        candidates.extend(re.findall(r"[「“]([^」”]{4,})[」”]", item))
        for cand in candidates:
            needle = _norm_scan(cand)
            if len(needle) >= 3 and needle in body:
                return True
    return False


def _render_prev_block(
    prev_memory: dict[str, Any] | None,
    name: str,
    *,
    max_items: int,
    must_not_say: list[str] | None,
) -> str:
    """把一个角色上一章的汇总记忆渲染成文本块；每角色最多 max_items 条。"""
    if not isinstance(prev_memory, dict) or max_items <= 0:
        return ""
    chars = prev_memory.get("characters") if isinstance(prev_memory.get("characters"), dict) else {}
    row = chars.get(name) if isinstance(chars.get(name), dict) else None
    if not row:
        return ""
    prev_ch = int(prev_memory.get("chapter") or 0)
    budget = int(max_items)
    lines: list[str] = []
    for key, label in PREV_KEYS:
        if budget <= 0:
            break
        vals = row.get(key) if isinstance(row.get(key), list) else []
        picked: list[str] = []
        for v in vals:
            if budget <= 0:
                break
            s = str(v or "").strip()
            if not s or s in picked:
                continue
            if _withheld_hit(s, must_not_say):
                continue
            picked.append(s)
            budget -= 1
        if picked:
            lines.append(f"- {label}：" + "；".join(picked))
    if not lines:
        return ""
    head = f"【上一章（第{prev_ch}章）你记得的】" if prev_ch else "【上一章你记得的】"
    return head + "\n" + "\n".join(lines)


def merge_into_context(
    prev_memory: dict[str, Any] | None,
    chapter_memory: Any | None,
    present_characters: list[str] | None,
    *,
    max_items: int | None = None,
    must_not_say: list[str] | None = None,
) -> dict[str, str]:
    """只为本场在场角色生成记忆文本块（上一章汇总 + 本章已发生）。

    - 不在 `present_characters` 里的角色不会出现在返回字典里（不注入）；
    - 每个角色的上一章记忆最多 `max_items` 条（None 时取 settings.scene_prev_memory_max_items，默认 8）；
    - 与 `must_not_say` 冲突的条目被过滤；本章 run memory 里命中扣留项的行也剔除。
    """
    limit = int(settings.scene_prev_memory_max_items if max_items is None else max_items)
    out: dict[str, str] = {}
    for name in [str(x) for x in (present_characters or []) if str(x)]:
        parts: list[str] = []
        prev_txt = _render_prev_block(prev_memory, name, max_items=limit, must_not_say=must_not_say)
        if prev_txt:
            parts.append(prev_txt)
        if chapter_memory is not None and hasattr(chapter_memory, "text_for"):
            try:
                run_txt = chapter_memory.text_for(name) or ""
            except Exception:  # noqa: BLE001  记忆渲染失败不阻断场景
                run_txt = ""
            if run_txt and must_not_say:
                kept = [
                    ln for ln in run_txt.splitlines()
                    if not _withheld_hit(ln, must_not_say)
                ]
                run_txt = "\n".join(kept).strip()
            if run_txt:
                parts.append("【本章已经发生】\n" + run_txt)
        if parts:
            out[name] = "\n\n".join(parts)
    return out