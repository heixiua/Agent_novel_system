# -*- coding: utf-8 -*-
"""阶段AY：跨章复读 P2 检测（只提示，不阻断、不返工）。

设计约束（用户/ChatGPT 复审）：
- 不能只做字符串匹配：人物口头禅、关键意象复现、刻意照应都允许重复；
  只有「同一句/同一段动作或心理描写几乎原样搬运」才值得提示。
- 只比较「上一章」与「本章」，不扫全书（长期口头禅不会一直报警）。
- 全部 P2 提示级；口头禅单独统计，不直接扣分；口号/金句频率只做统计。

分类：
- 跨章整句重复：归一后完全相同的非对白叙述句（长度 ≥ 8 字）。
- 跨章动作描写复读：非对白叙述句与上一章句/分句高度相似
  （连续 ≥ 12 字相同 / 整句 difflib ≥ 0.85 / 分句 difflib ≥ 0.85）。
- 跨章心理动作复读：词表中的心理/手部动作在上一章出现且本章 ≥ 2 次。
- catchphrase_stats：引号内本章 ≥ 3 次且上一章出现过的短语（不产生 P2）。
- slogan_stats：本章 ≥ 3 次的句子/短语（长度 ≥ 6；不产生 P2）。
"""
from __future__ import annotations

import difflib
import re
from collections import Counter
from pathlib import Path
from typing import Any

SOURCE = "cross_chapter_repeat"

KIND_EXACT = "跨章整句重复"
KIND_ACTION = "跨章动作描写复读"
KIND_MENTAL = "跨章心理动作复读"

_MIN_EXACT_LEN = 8
_MIN_SIM_LEN = 10
_MIN_CLAUSE_LEN = 8
_MIN_COMMON_LEN = 12
_SIM_RATIO = 0.85
_MIN_SLOGAN_LEN = 6
_SLOGAN_MIN_COUNT = 3
_CATCHPHRASE_MIN_COUNT = 3

# 统一标点后归一化：只保留汉字/数字/字母。比较用。
_PUNCT_RE = re.compile(
    r"[\s，,。.！!？?；;：:、…—“”‘’「」『』\"'（）()《》【】\[\]{}<>·~～|｜/\\-]+"
)
_QUOTE_CHARS = "“”‘’「」『』\""
_QUOTE_RE = re.compile(r"[“「『]([^”」』]{2,36})[”」』]")
_CLAUSE_SPLIT_RE = re.compile(r"[，,；;：:、]+")
_SENT_RE = re.compile(r"[^。！？!?…]+[。！？!?…]*[”’」』\"]*")

_MENTAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("咽回/咽下", re.compile(r"咽回|咽下")),
    ("心里一沉", re.compile(r"心里一沉")),
    ("心口一紧", re.compile(r"心口一紧")),
    ("眼皮跳", re.compile(r"眼皮跳")),
    ("心里咯噔", re.compile(r"心里咯噔")),
    ("手按在纸上", re.compile(r"手按在纸上")),
    ("手心发潮", re.compile(r"手心.{0,6}(?:发潮|潮湿|冒汗)")),
)


def _norm(s: str) -> str:
    return _PUNCT_RE.sub("", str(s or ""))


def _clip(s: str, limit: int = 58) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s if len(s) <= limit else s[:limit] + "…"


def _clean_phrase(raw: str) -> str:
    return (raw or "").strip().strip("“”‘’「」『』\"'，,。.！!？?；;：:、…")


def _has_mental_cue(text_norm: str) -> bool:
    return any(rx.search(text_norm or "") for _label, rx in _MENTAL_PATTERNS)


def _coverage(a: str, b: str) -> float:
    """两串匹配字符数 / 较短串长度：判断是否大段搬运而非偶然短语。"""
    if not a or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    matched = sum(block.size for block in sm.get_matching_blocks())
    return matched / max(1, min(len(a), len(b)))


def _sentences_with_para(text: str) -> list[dict[str, Any]]:
    """按换行分段、按句末标点分句；返回 raw/norm/para（para 0 基）。跳过标题行。"""
    out: list[dict[str, Any]] = []
    paras = [p.strip() for p in str(text or "").splitlines() if p.strip()]
    for pi, para in enumerate(paras):
        if para.startswith("#"):
            continue
        for m in _SENT_RE.finditer(para):
            raw = m.group(0).strip()
            if not raw:
                continue
            out.append({"raw": raw, "norm": _norm(raw), "para": pi})
    return out


def _is_dialogue(sentence: dict[str, Any]) -> bool:
    raw = str(sentence.get("raw") or "")
    return any(ch in raw for ch in _QUOTE_CHARS)


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _lcs_len(a: str, b: str) -> int:
    if not a or not b:
        return 0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    m = sm.find_longest_match(0, len(a), 0, len(b))
    return int(m.size)


def _clauses(raw: str) -> list[str]:
    return [c.strip() for c in _CLAUSE_SPLIT_RE.split(raw or "") if c.strip()]


def _quoted_phrases(text: str) -> list[tuple[str, str]]:
    """返回 (原文短语, 归一短语) 列表。"""
    out: list[tuple[str, str]] = []
    for m in _QUOTE_RE.finditer(str(text or "")):
        raw = m.group(1).strip().strip("，,。.！!？?；;：:、…")
        n = _norm(raw)
        if n:
            out.append((raw, n))
    return out


def _slogan_stats(text: str) -> list[dict[str, Any]]:
    """本章高频口号/金句统计（纯统计，不扣分、不产 issue）。"""
    text = str(text or "")
    norm_full = _norm(text)
    if not norm_full:
        return []
    candidates: dict[str, tuple[str, int]] = {}

    def add(raw: str) -> None:
        raw = _clean_phrase(raw)
        n = _norm(raw)
        if len(n) < _MIN_SLOGAN_LEN or n in candidates:
            return
        count = norm_full.count(n)
        if count >= _SLOGAN_MIN_COUNT:
            candidates[n] = (raw, count)

    for s in _sentences_with_para(text):
        add(s["raw"])
        for c in _clauses(s["raw"]):
            add(c)
    for raw, _n in _quoted_phrases(text):
        add(raw)

    # 短短语被更长短语包含且频次不更高时，只留更长的那条
    kept: list[tuple[str, str, int]] = []
    for n, (raw, count) in candidates.items():
        dominated = any(
            n != n2 and n in n2 and count <= c2
            for n2, (_r2, c2) in candidates.items()
        )
        if dominated:
            continue
        kept.append((n, raw, count))
    kept.sort(key=lambda x: (-x[2], -len(x[0]), x[1]))
    return [{"phrase": raw, "count": count} for _n, raw, count in kept[:20]]


def _catchphrase_stats(text: str, prev_text: str) -> list[dict[str, Any]]:
    """引号内本章 ≥3 次且上一章出现过的短语 → 口头禅统计（不产 issue）。"""
    cur = Counter(n for _raw, n in _quoted_phrases(text))
    prev_norm = _norm(prev_text)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in _QUOTE_RE.finditer(str(text or "")):
        raw = m.group(1).strip().strip("，,。.！!？?；;：:、…")
        n = _norm(raw)
        if not n or n in seen:
            continue
        count = cur.get(n, 0)
        if count >= _CATCHPHRASE_MIN_COUNT and n in prev_norm:
            seen.add(n)
            rows.append({"phrase": raw, "count": count, "in_prev": True})
    rows.sort(key=lambda x: (-x["count"], x["phrase"]))
    return rows


def cross_chapter_stats(text: str, prev_text: str) -> dict[str, Any]:
    """跨章复读统计项：口头禅/口号金句/心理动作词频。不产生 issue。"""
    text = str(text or "")
    prev_text = str(prev_text or "")
    if not text.strip() or not prev_text.strip():
        return {"catchphrase_stats": [], "slogan_stats": [], "mental_action_counts": {}}
    mental: dict[str, dict[str, int]] = {}
    for label, rx in _MENTAL_PATTERNS:
        cur_n = len(rx.findall(text))
        prev_n = len(rx.findall(prev_text))
        if cur_n or prev_n:
            mental[label] = {"current": cur_n, "prev": prev_n}
    return {
        "catchphrase_stats": _catchphrase_stats(text, prev_text),
        "slogan_stats": _slogan_stats(text),
        "mental_action_counts": mental,
    }


def _issue(kind: str, detail: str, quotes: list[str], hint: str, *, para: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "level": "P2",
        "kind": kind,
        "code": "",
        "detail": detail,
        "quotes": [q for q in quotes if q],
        "hint": hint,
        "source": SOURCE,
    }
    if isinstance(para, int) and not isinstance(para, bool):
        out["para"] = para
    return out


def check_cross_chapter_repeat(text: str, prev_text: str) -> list[dict[str, Any]]:
    """只比较上一章与本章，返回 P2 issue 列表（不阻断、不返工）。"""
    text = str(text or "")
    prev_text = str(prev_text or "")
    if not text.strip() or not prev_text.strip():
        return []

    cur_sents = _sentences_with_para(text)
    prev_sents = [s for s in _sentences_with_para(prev_text) if not _is_dialogue(s)]
    if not cur_sents or not prev_sents:
        return []

    slogans = {_norm(x.get("phrase") or "") for x in _slogan_stats(text)}
    prev_by_norm: dict[str, dict[str, Any]] = {}
    for p in prev_sents:
        if p["norm"] and p["norm"] not in prev_by_norm:
            prev_by_norm[p["norm"]] = p
    prev_clause_map: list[tuple[str, dict[str, Any]]] = []
    for p in prev_sents:
        for c in _clauses(p["raw"]):
            cn = _norm(c)
            if len(cn) >= _MIN_CLAUSE_LEN:
                prev_clause_map.append((cn, p))

    issues: list[dict[str, Any]] = []
    reported_norms: set[str] = set()

    for s in cur_sents:
        if _is_dialogue(s):
            continue  # 对白/口头禅不按整句或相似句扣分
        n = s["norm"]
        para = int(s["para"])
        if len(n) < _MIN_EXACT_LEN:
            continue
        if n in slogans:
            continue  # 口号/金句归统计，不报错
        if n in prev_by_norm:
            p = prev_by_norm[n]
            issues.append(_issue(
                KIND_EXACT,
                f"本章第{para + 1}段有一句与上一章完全相同（{len(n)}字）：「{_clip(s['raw'])}」",
                [s["raw"], p["raw"]],
                "相邻两章原样复用同一句叙述；若是刻意照应/回扣可保留，否则改写或删去。",
                para=para,
            ))
            reported_norms.add(n)
            continue
        if len(n) < _MIN_SIM_LEN:
            continue

        best: tuple[float, int, str, str] | None = None
        # 1) 连续 ≥12 字相同 / 整句相似度 ≥0.85
        for p in prev_sents:
            pn = p["norm"]
            if len(pn) < _MIN_SIM_LEN:
                continue
            lcs = _lcs_len(n, pn)
            if lcs >= _MIN_COMMON_LEN:
                sig = (float(lcs), 2, f"连续 {lcs} 字相同", p["raw"])
                if best is None or sig[0] > best[0]:
                    best = sig
            r = _ratio(n, pn)
            if r >= _SIM_RATIO:
                sig = (round(r, 2), 1, f"整句相似度 {r:.2f}", p["raw"])
                if best is None or sig[0] > best[0]:
                    best = sig
        # 2) 分句相似度 ≥0.85（只用于心理/手部动作分句：处理「纸面又被手心焐得发潮」这类
        #    整句换头但核心心理描写照搬；普通动作如「把卷帘门拉到一半」不报，避免误报）
        if len(n) >= _MIN_SIM_LEN:
            for c in _clauses(s["raw"]):
                cn = _norm(c)
                if len(cn) < _MIN_CLAUSE_LEN or cn in slogans or not _has_mental_cue(cn):
                    continue
                for pcn, p in prev_clause_map:
                    if not _has_mental_cue(pcn) or abs(len(cn) - len(pcn)) > 8:
                        continue
                    r = _ratio(cn, pcn)
                    if r < _SIM_RATIO:
                        continue
                    if _coverage(n, p["norm"]) < 0.55:
                        continue
                    sig = (round(r, 2), 0, f"分句「{_clip(c, 24)}」相似度 {r:.2f}", p["raw"])
                    if best is None or sig[0] > best[0]:
                        best = sig
        if best is not None:
            _score, _pri, why, prev_raw = best
            issues.append(_issue(
                KIND_ACTION,
                f"本章第{para + 1}段与上一章动作/描写高度相似（{why}）：「{_clip(s['raw'])}」",
                [s["raw"], prev_raw],
                "相邻两章出现近乎相同的动作/描写；若是刻意照应可保留，否则换一种写法或删去。",
                para=para,
            ))
            reported_norms.add(n)

    # 3) 心理/手部动作词表：上一章出现过，本章 ≥2 次（对话里的同一动作也计入次数）
    for label, rx in _MENTAL_PATTERNS:
        cur_total = len(rx.findall(text))
        prev_total = len(rx.findall(prev_text))
        if cur_total < 2 or prev_total < 1:
            continue
        cur_hits = [s for s in cur_sents if rx.search(s["raw"])]
        if not cur_hits:
            continue
        # 引句优先放非对白句（便于旁注定位），不够再用含对白的叙述句补足
        ordered = [h for h in cur_hits if not _is_dialogue(h)] + [h for h in cur_hits if _is_dialogue(h)]
        quotes: list[str] = []
        for h in ordered:
            if h["raw"] not in quotes:
                quotes.append(h["raw"])
            if len(quotes) >= 3:
                break
        para0 = int(ordered[0]["para"])
        paras_txt = "、".join(str(int(h["para"]) + 1) for h in cur_hits[:4])
        issues.append(_issue(
            KIND_MENTAL,
            f"「{label}」本章出现 {cur_total} 次、上一章出现 {prev_total} 次（本章第{paras_txt}段）",
            quotes,
            "同一心理/手部动作在相邻两章反复出现，连着读像套词；非刻意回响建议减到 1 次或换动作。",
            para=para0,
        ))
    return issues


def load_prev_chapter_text(book_root: Any, chapter: int) -> str:
    """读上一章正文全文（只读；无书根/第1章/缺文件返回空串，不报错）。"""
    try:
        ch = int(chapter)
    except Exception:  # noqa: BLE001
        return ""
    if ch < 2 or not book_root:
        return ""
    try:
        root = Path(str(book_root))
    except Exception:  # noqa: BLE001
        return ""
    prev = ch - 1
    for rel in (f"chapters/第{prev:02d}章.md", f"chapters/第{prev}章.md"):
        try:
            p = root / rel
            if p.is_file():
                raw = p.read_text(encoding="utf-8-sig", errors="replace").strip()
                if raw:
                    return raw
        except Exception:  # noqa: BLE001
            continue
    return ""