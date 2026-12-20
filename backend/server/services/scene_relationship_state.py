"""关系变化回写（阶段X · MiroFish clean-room 借架构）。

`canon/世界观图谱.json` 的 relations 是静态起点；本章事件里发生的
「谁替谁挡门（+信任）/ 谁拿工牌压人（+畏惧）/ 谁答应谁（+承诺）」要落到
`canon/relationship_state.json`（按书隔离，文件即真源，只记变化事件，不存正文）。
- 确定性关键词抽取（不调 LLM），每条事件最多产出一条变化；
- 同章重跑幂等：先去掉该章旧条目再写入本章新条目（同章同事件不重复）；
- 拆场注入时只给本场在场人相关条目；与 `must_not_say` 冲突的条目不抽取也不注入。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.path_safety import safe_join
from server.services.scene_sim.primitives import write_json_verified

STATE_REL = "canon/relationship_state.json"

# 顺序即优先级：一条事件命中多条规则时只取第一条（保守，避免一条事件刷出三四个关系）。
_RULES: tuple[tuple[str, int, tuple[str, ...], tuple[str, ...]], ...] = (
    # (type, delta, 关键词, 备注前缀正则)
    ("畏惧", 1, ("威胁", "逼", "威吓", "吓", "拍桌", "罚", "扣", "催", "限期", "摁", "按住", "盯着", "沉下脸", "冷脸", "甩", "压人"), ("拿.{0,8}压",)),
    ("信任", 1, ("护住", "挡住", "护着", "撑腰", "保下", "顶下", "圆场", "递台阶", "递个台阶", "兜着", "解围", "遮掩"), ()),
    ("承诺", 1, ("答应", "保证", "认账", "认下", "记下这笔", "欠", "期限", "到期", "我记下了"), ()),
    ("信任", -1, ("翻脸", "赖账", "反悔", "不认", "推脱", "甩锅", "骗", "告发", "撕破"), ()),
)


def _state_path(book_root: Path | str) -> Path:
    return safe_join(book_root, "canon", "relationship_state.json")


def _norm_scan(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fff0-9]", "", str(text or ""))


def _withheld_hit(text: str, must_not_say: list[str] | None) -> bool:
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


def load_relationship_state(book_root: Path | str) -> dict[str, Any]:
    """读 canon/relationship_state.json；没有/坏 JSON 返回 `{"relations": []}`。"""
    p = _state_path(book_root)
    if not p.is_file():
        return {"relations": []}
    try:
        doc = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (json.JSONDecodeError, OSError):
        return {"relations": []}
    rels = doc.get("relations") if isinstance(doc, dict) else None
    rows = [r for r in (rels or []) if isinstance(r, dict) and r.get("from") and r.get("to")]
    return {"relations": rows}


def _match_rule(text: str) -> tuple[str, int] | None:
    for rtype, delta, kws, patterns in _RULES:
        if any(k in text for k in kws):
            return rtype, delta
        for pat in patterns:
            if re.search(pat, text):
                return rtype, delta
    return None


def extract_relationship_changes(
    chapter: int,
    scenes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """从本章各场事件里抽关系变化（确定性）。

    scenes 每项：`{"events": [...], "present": [...], "must_not_say": [...]}`（可带 index）。
    只看 public 事件（visibility 缺省按 public），actor/target 都在场且不是同一人。
    """
    out: list[dict[str, Any]] = []
    for si, scene in enumerate(scenes or [], 1):
        if not isinstance(scene, dict):
            continue
        present = [str(n) for n in (scene.get("present") or []) if str(n)]
        must_not = list(scene.get("must_not_say") or [])
        scene_idx = int(scene.get("index") or si)
        for e in scene.get("events") or []:
            if not isinstance(e, dict):
                continue
            if str(e.get("visibility") or "public") != "public":
                continue
            actor = str(e.get("actor") or "")
            target = str(e.get("target") or "")
            if not actor or not target or actor == target:
                continue
            if present and (actor not in present or target not in present):
                continue
            blob = " ".join(
                str(e.get(k) or "")
                for k in ("action", "line", "intent", "emotion", "subtext")
            )
            hit = _match_rule(blob)
            if not hit:
                continue
            rtype, delta = hit
            brief = str(e.get("action") or e.get("line") or e.get("intent") or "").strip()
            brief = re.sub(r"\s+", " ", brief)[:40]
            if must_not and _withheld_hit(brief, must_not):
                continue
            out.append({
                "from": actor,
                "to": target,
                "type": rtype,
                "delta": int(delta),
                "chapter": int(chapter),
                "scene": scene_idx,
                "seq": int(e.get("seq") or 0),
                "note": brief,
            })
    return out


def write_relationship_changes(
    book_root: Path | str,
    chapter: int,
    scenes: list[dict[str, Any]],
    *,
    save: bool = True,
) -> dict[str, Any]:
    """把本章抽出的关系变化写入 canon/relationship_state.json（同章幂等）。

    先删除同章旧条目再写本章新条目——重跑同一章不会重复，事件改了也会对齐。
    `save=False` 只计算不落盘（测试/干跑）。
    """
    chapter = int(chapter)
    new_rows = extract_relationship_changes(chapter, scenes)
    old = load_relationship_state(book_root).get("relations") or []
    kept = [r for r in old if int(r.get("chapter") or 0) != chapter]
    merged = kept + new_rows
    merged.sort(key=lambda r: (int(r.get("chapter") or 0), int(r.get("scene") or 0), int(r.get("seq") or 0)))
    if save:
        write_json_verified(_state_path(book_root), {"relations": merged})
    return {"ok": True, "chapter": chapter, "changes": new_rows, "total": len(merged)}


def state_relations_for_scene(
    state_doc: dict[str, Any],
    present: list[str],
    *,
    must_not_say: list[str] | None = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """取动态关系里与本场在场人相关的条目（from 与 to 都在场才算，不把外人秘密带进来）。"""
    names = [str(n) for n in (present or []) if str(n)]
    if not names:
        return []
    rels = (state_doc or {}).get("relations") if isinstance(state_doc, dict) else []
    out: list[dict[str, Any]] = []
    for r in rels or []:
        if not isinstance(r, dict):
            continue
        src = str(r.get("from") or "")
        dst = str(r.get("to") or "")
        if src not in names or dst not in names:
            continue
        if must_not_say and _withheld_hit(str(r.get("note") or ""), must_not_say):
            continue
        out.append(r)
    return out[:limit]


def state_relations_text(
    state_doc: dict[str, Any],
    present: list[str],
    *,
    must_not_say: list[str] | None = None,
    limit: int = 6,
) -> str:
    """把本场相关人物关系状态渲染成多行提示文本。"""
    rows: list[str] = []
    for r in state_relations_for_scene(state_doc, present, must_not_say=must_not_say, limit=limit):
        delta = int(r.get("delta") or 0)
        sign = f"{delta:+d}" if delta else "0"
        ch = int(r.get("chapter") or 0)
        note = str(r.get("note") or "").strip()
        line = f"- {r.get('from')} —{r.get('type')}({sign})→ {r.get('to')}"
        if ch:
            line += f"（第{ch}章）"
        if note:
            line += f"：{note}"
        rows.append(line)
    return "\n".join(rows)