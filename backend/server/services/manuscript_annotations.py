# -*- coding: utf-8 -*-
"""阶段AU：P2 旁注区间（给人用的定位器，不自动改文、不阻断采纳）。

把 AK 一致性捉虫 + AO 跨场状态账本给出的 P2 issue 定位成正文里的字符区间：
- 有 pos：直接按 pos 所在句定位（同时列出 quotes 命中，便于人对照前后句）；
- 只有 quotes：用 text.find(quote) 兜底（自动去掉尾部省略号再找）；
- 找不到：返回 located=False 的占位项，前端不画标记，面板仍保留文字提示。
"""
from __future__ import annotations

from typing import Any

from server.services.cross_scene_ledger import _para_of, _para_spans

_MAX_ANNOTATIONS = 80
_MAX_RANGE_CHARS = 120
_SENT_END = "。！？!?；;\n"


def _sentence_bounds(text: str, pos: int) -> tuple[int, int]:
    """返回 pos 所在句的 [start, end)（含句末标点；不跨行）。"""
    n = len(text)
    if n <= 0:
        return 0, 0
    pos = max(0, min(pos, n - 1))
    start = pos
    while start > 0 and text[start - 1] not in _SENT_END:
        start -= 1
    while start < n and text[start] in " \t\r\n“”\"'「」『』":
        start += 1
    end = pos
    while end < n and text[end] not in _SENT_END:
        end += 1
    if end < n and text[end] != "\n":
        end += 1
    return start, max(start + 1, end)


def _clean_quotes(issue: dict[str, Any]) -> list[str]:
    raw: list[Any] = []
    if isinstance(issue.get("quote"), str):
        raw.append(issue["quote"])
    quotes = issue.get("quotes")
    if isinstance(quotes, list):
        raw.extend(quotes)
    out: list[str] = []
    for q in raw:
        if not isinstance(q, str):
            continue
        q = q.strip()
        if len(q) >= 2 and q not in out:
            out.append(q)
    return out


def _find_quote(text: str, quote: str, *, start_at: int = 0) -> tuple[int, int] | None:
    """找 quote（先原文，再剥尾部省略号/压空白）；找不到返回 None。"""
    candidates = [quote, quote.rstrip("…").rstrip(".").strip()]
    m = quote.rstrip("…").rstrip()
    if m:
        candidates.append(m)
    for q in candidates:
        if len(q) < 2:
            continue
        idx = text.find(q, max(0, start_at))
        if idx >= 0:
            return idx, idx + len(q)
    # 空白差异兜底：去掉所有空白后再找（只用于短引句，避免错位过大）
    compact = "".join(quote.rstrip("…").split())
    if 2 <= len(compact) <= 60:
        idx = text.find(compact)
        if idx >= 0:
            return idx, idx + len(compact)
    return None


def _make_annotation(
    *,
    text: str,
    spans: list[tuple[int, int, int, str]],
    issue: dict[str, Any],
    issue_index: int,
    start: int,
    end: int,
    quote: str,
    located: bool = True,
) -> dict[str, Any]:
    n = len(text)
    if located:
        start = max(0, min(start, n - 1))
        end = max(start + 1, min(end, n))
        para = _para_of(spans, start)
        if spans and para == 0:
            para = 1
    else:
        start, end, para = -1, -1, 0
    return {
        "issue_index": issue_index,
        "para": para,
        "pos_start": start,
        "pos_end": end,
        "quote": quote,
        "kind": str(issue.get("kind") or "提示"),
        "code": str(issue.get("code") or ""),
        "detail": str(issue.get("detail") or ""),
        "hint": str(issue.get("hint") or ""),
        "source": str(issue.get("source") or ""),
        "located": located,
    }


def _add_range(
    out: list[dict[str, Any]],
    seen: set[tuple[int, int, str]],
    **kw: Any,
) -> None:
    key = (int(kw["start"]), int(kw["end"]), str(kw["issue"].get("kind") or ""))
    if kw["located"]:
        if key in seen:
            return
        s0, e0 = int(kw["start"]), int(kw["end"])
        ik = (int(kw["issue_index"]), str(kw["issue"].get("kind") or ""))
        # 同一 issue 内重叠区间只留先出现的那条（多留会让高亮重复叠底）
        if any(
            (a["issue_index"], a["kind"]) == ik
            and a["located"]
            and not (e0 <= a["pos_start"] or s0 >= a["pos_end"])
            for a in out
        ):
            return
        seen.add(key)
    out.append(_make_annotation(**kw))


def build_annotations(text: str, issues: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """把 issue 列表定位成可直接渲染的旁注区间。

    返回每项：issue_index / para（1 起，失败为 0）/ pos_start / pos_end（失败为 -1）/
    quote / kind / code / detail / hint / source / located。
    """
    text = text or ""
    spans = _para_spans(text)
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str]] = set()
    if not text:
        return out

    for idx, issue in enumerate(issues or []):
        if not isinstance(issue, dict):
            continue
        quotes = _clean_quotes(issue)
        pos = issue.get("pos")
        para_hint = issue.get("para")
        found_any = False

        # 1) 显式 pos：优先按 pos 所在句画主区间
        if isinstance(pos, int) and not isinstance(pos, bool) and 0 <= pos < len(text):
            s, e = _sentence_bounds(text, pos)
            e = min(e, s + _MAX_RANGE_CHARS)
            quote = text[s:e].strip() or (quotes[0] if quotes else "")
            _add_range(
                out, seen, text=text, spans=spans, issue=issue, issue_index=idx,
                start=s, end=e, quote=quote, located=True,
            )
            found_any = True

        # 2) quotes 命中（含只有 quotes 的兜底路径）
        for q in quotes:
            hit = _find_quote(text, q)
            if hit is None:
                continue
            s, e = hit
            e = min(e, s + _MAX_RANGE_CHARS)
            _add_range(
                out, seen, text=text, spans=spans, issue=issue, issue_index=idx,
                start=s, end=e, quote=text[s:e].strip() or q, located=True,
            )
            found_any = True
            # 整句重复/同句复现：把第二处也标出来（最多两处）
            if "重复" in str(issue.get("kind") or "") or "repeat" in str(issue.get("code") or ""):
                hit2 = _find_quote(text, q, start_at=e)
                if hit2 is not None:
                    s2, e2 = hit2
                    _add_range(
                        out, seen, text=text, spans=spans, issue=issue, issue_index=idx,
                        start=s2, end=e2, quote=text[s2:min(e2, s2 + _MAX_RANGE_CHARS)].strip() or q,
                        located=True,
                    )

        # 3) 只有 para 没有引句：按段落兜底
        if not found_any and isinstance(para_hint, int) and not isinstance(para_hint, bool):
            target = next((sp for sp in spans if sp[0] == para_hint), None)
            if target is not None:
                _, s, e, raw = target
                e = min(e, s + _MAX_RANGE_CHARS)
                _add_range(
                    out, seen, text=text, spans=spans, issue=issue, issue_index=idx,
                    start=s, end=e, quote=text[s:e].strip() or raw[:60], located=True,
                )
                found_any = True

        # 4) 都定位不到：保留占位，前端跳过，不丢文字提示
        if not found_any:
            out.append(_make_annotation(
                text=text, spans=spans, issue=issue, issue_index=idx,
                start=-1, end=-1, quote=quotes[0] if quotes else "", located=False,
            ))
        if len(out) >= _MAX_ANNOTATIONS:
            break
    return out


def run_annotations(
    text: str,
    *,
    card_text: str = "",
    chapter_number: int = 1,
    characters: list[str] | None = None,
    prev_text: str = "",
) -> dict[str, Any]:
    """合并 AK 六类 + AO 跨场账本 + AY 跨章复读（仅第2+章），返回 issues + annotations。"""
    from server.services import manuscript_debug_service as md_svc
    from server.services import cross_scene_ledger as csl
    from server.services.cross_chapter_repeat import (
        check_cross_chapter_repeat, cross_chapter_stats,
    )

    text = text or ""
    if not text.strip():
        return {
            "ok": True, "available": False, "reason": "本章还没有正文",
            "p0": 0, "p1": 0, "p2": 0,
            "issues": [], "result": [], "annotations": [],
            "counts": {}, "checks": {},
            "note": "没有正文可捉虫。",
        }

    ak = md_svc.run_manuscript_debug(text)
    ao = csl.run_cross_scene_ledger(
        text,
        card_text=card_text,
        chapter_number=chapter_number,
        characters=characters,
    )
    ay_issues: list[dict[str, Any]] = []
    ay_stats: dict[str, Any] = {}
    ay_ok = True
    try:
        if int(chapter_number) > 1 and str(prev_text or "").strip():
            ay_issues = check_cross_chapter_repeat(text, prev_text) or []
            ay_stats = cross_chapter_stats(text, prev_text) or {}
    except Exception as e:  # noqa: BLE001 —— 跨章项失败不拖累 AK/AO
        ay_ok = False
        ay_stats = {"error": str(e)[:200]}
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    for src in (ak.get("issues") or [], ao.get("issues") or [], ay_issues):
        for it in src:
            if not isinstance(it, dict):
                continue
            key = (
                str(it.get("kind") or ""),
                str(it.get("detail") or ""),
                tuple(str(q) for q in (it.get("quotes") or [])),
            )
            if key in seen:
                continue
            seen.add(key)
            issues.append(it)

    # 入口统一归一化为纯 P2（不阻断、不写盘）
    for it in issues:
        it["level"] = "P2"

    counts: dict[str, int] = {}
    counts.update(ak.get("counts") or {})
    counts.update(ao.get("counts") or {})
    counts["cross_chapter_repeat"] = len(ay_issues)
    checks: dict[str, str] = {}
    checks.update(ak.get("checks") or {})
    checks.update(ao.get("checks") or {})
    checks["cross_chapter_repeat"] = "ok" if ay_ok else "failed"
    annotations = build_annotations(text, issues)
    return {
        "ok": bool(ak.get("ok")) and bool(ao.get("ok")) and bool(ay_ok),
        "available": True,
        "status": "ok" if (ak.get("ok") and ao.get("ok") and ay_ok) else "partial",
        "p0": 0,
        "p1": 0,
        "p2": len(issues),
        "issues": issues,
        "result": issues,
        "annotations": annotations,
        "counts": counts,
        "checks": checks,
        "ak_counts": ak.get("counts") or {},
        "ao_counts": ao.get("counts") or {},
        "cross_chapter_stats": ay_stats,
        "note": "全部是 P2 定位提示（不阻断采纳、不自动修复）：位置/道具瞬移、数字/钱流/专名/整句重复、跨章复读等交给旁注标出；人物生死、因果翻转、物理常识、反派退场仍需人眼终审。",
    }