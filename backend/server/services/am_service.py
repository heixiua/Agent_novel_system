# -*- coding: utf-8 -*-
"""阶段AM：复现参考实现完整内核的实验服务（可选实验模式，默认链路零改动）。

三约束（用户点名，缺一不可）：
1. 外化 5 拍章纲：第 1 次 writer 调用**输出**（不是心里想）5 拍章纲，每拍写清
   物理状态/光线/关键道具在谁手里、主角这一拍的算盘、规则/伏笔露到哪一层，
   每拍附正文字数预算（600/600/500/700/500），总篇幅约 2200 字；
2. 依据自己的章纲成稿：第 2 次调用 messages=[user: 初写章纲指令, assistant: 章纲原文,
   user: 依据章纲写正文]——user 消息里也贴章纲原文，assistant 是第 1 轮真实输出（不伪造）；
3. 会话级定向自审返工：第 3..2+rounds 次调用逐条对着 4 类硬伤检查清单（物理与时间线 /
   主角动机 / 规则·数字·名词 / 对白模板腔）改，每条引自己正文原句，改完输出整章（不是 patch）；
   messages 里带上一轮正文全文（assistant 真实输出）。

阶段AN（with_debug=True，structure=an）：每轮定向返工前对当前草稿跑
manuscript_debug_service.run_manuscript_debug（AK 四类一致性捉虫：数字自洽 / 钱流权责 /
专名归属 / 整句重复），把 issues 追加进返工 user 消息；只许修物理位置、时间跨度、规则边界、
情绪优先级 + 代码捉虫硬伤，明确不改文风/句式/节奏。with_debug=False（默认）时行为与 AM 一致。

每轮 assistant 都是上一轮真实输出（echo 断言 + sha256）。不写盘、不覆盖正式章。
不动温度/effort/底模：WorkBuddy 通道不传 temperature/effort，本轮未改。
"""
from __future__ import annotations

import copy
import hashlib
import re
import time
from typing import Any, Callable

from server.prompting.registry import get_prompt
from server.services import llm_service
from server.services.manuscript_debug_service import run_manuscript_debug

_BODY_MARK_RE = re.compile(r"【\s*正\s*文\s*】")


def _split_review_notes_and_body(raw: str) -> tuple[str, str, bool]:
    """拆「【自审清单】…【正文】…」：返回 (自审清单, 正文, 是否成功拆开)。

    AM 独立实现；默认链守卫断言禁止该类模块扩散到实验服务。
    """
    text = (raw or "").strip()
    if not text:
        return "", "", False
    m = _BODY_MARK_RE.search(text)
    if m:
        notes = text[: m.start()].strip()
        body = text[m.end():].strip()
        body = re.sub(r"^[ \t=#*_\-]{0,24}[ \t]*(\n|$)", "", body, count=1).strip()
        if body:
            return notes, body, True
    return "", text, False

AM_BEATS_PROMPT_ID = "chapter_beats_out"
AM_FROM_BEATS_PROMPT_ID = "chapter_from_beats"
AM_REVIEW_PROMPT_ID = "chapter_targeted_review"
AM_PROMPT_VERSION = "2"
DEFAULT_TARGET_WORDS = 3000
DEFAULT_REFINE_ROUNDS = 2
AM_MAX_TOKENS = 8000
TEMPERATURE_NOTE = (
    "WorkBuddy 通道不传 temperature/effort，本轮未改（与阶段AL同底模 deepseek-v4.1-flash、同通道 workbuddy）"
)
DEBUG_FEEDBACK_HEADER = "【代码级捉虫结果——只改这些硬伤，不要改文风/句式/已写好的细节】"
DEBUG_FEEDBACK_EMPTY = "本轮捉虫无命中，按 4 类硬伤清单自检即可"
DEBUG_FEEDBACK_BOUNDARY = (
    "只标红：物理位置 / 时间跨度 / 规则边界 / 情绪优先级 + 上述四类代码捉虫；"
    "文风、句式、节奏及已写好的细节一律不动。"
)
_DEBUG_KIND_LABELS = {
    "数字自洽": "数字自洽",
    "钱流/权责对齐": "钱流权责",
    "专名归属": "专名归属",
    "整句重复": "整句重复",
    "心理模板复读": "心理模板复读",
    "账目复读": "账目复读",
}
LEDGER_FEEDBACK_HEADER = "【跨场状态账本硬伤——只修下面这些状态/位置/规则/结尾矛盾，不要改文风】"
LEDGER_FEEDBACK_EMPTY = "本轮跨场账本无命中"
LEDGER_FEEDBACK_BOUNDARY = (
    "只标红：人物位置/时间光线/天气/规则代价/收押放人/专名归属/签名动作/结尾套话；"
    "文风、句式、节奏及已写好的细节一律不动。"
)


def format_ledger_feedback(ledger: dict[str, Any] | list[dict[str, Any]]) -> str:
    """把 AO 跨场账本结果格式化成追加到返工 user 消息里的硬伤提示块。"""
    if isinstance(ledger, dict):
        issues = list(ledger.get("issues") or ledger.get("p2") or [])
    else:
        issues = list(ledger or [])
    lines = [LEDGER_FEEDBACK_HEADER]
    if not issues:
        lines.append(LEDGER_FEEDBACK_EMPTY)
    else:
        for it in issues:
            kind = str(it.get("kind") or "").strip() or "跨场账本"
            detail = str(it.get("detail") or "").strip()
            quotes = [str(q).strip() for q in (it.get("quotes") or []) if str(q).strip()]
            hint = str(it.get("hint") or "").strip()
            line = f"- {kind}：{detail}"
            if quotes:
                line += f"（原文：{' / '.join(quotes[:2])}）"
            if hint:
                line += f"；修法：{hint}"
            lines.append(line)
    lines.append(LEDGER_FEEDBACK_BOUNDARY)
    return "\n".join(lines)


def format_debug_feedback(debug: dict[str, Any] | list[dict[str, Any]]) -> str:
    """把 AK 捉虫结果格式化成追加到返工 user 消息里的硬伤提示块。

    只列四类代码捉虫（数字自洽 / 钱流权责 / 专名归属 / 整句重复）；无命中时给
    「本轮捉虫无命中」；末尾钉死边界：只改硬伤，不改文风/句式/已写好的细节。
    """
    if isinstance(debug, dict):
        issues = list(debug.get("issues") or debug.get("result") or [])
    else:
        issues = list(debug or [])
    lines = [DEBUG_FEEDBACK_HEADER]
    if not issues:
        lines.append(DEBUG_FEEDBACK_EMPTY)
    else:
        for it in issues:
            kind = str(it.get("kind") or "").strip()
            label = _DEBUG_KIND_LABELS.get(kind, kind or "捉虫")
            detail = str(it.get("detail") or "").strip()
            quotes = [str(q).strip() for q in (it.get("quotes") or []) if str(q).strip()]
            line = f"- {label}：{detail}"
            if quotes:
                line += f"（原文：{' / '.join(quotes)}）"
            lines.append(line)
    lines.append(DEBUG_FEEDBACK_BOUNDARY)
    return "\n".join(lines)


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _han(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def _clean(value: Any, limit: int = 0) -> str:
    s = str(value or "").strip()
    if limit and len(s) > limit:
        s = s[:limit].rstrip()
    return s


def prepare_loop_inputs(
    *,
    topic: Any,
    core: Any,
    tone: Any = "",
    title: Any = "",
    chapter: int = 1,
    target_words: int = DEFAULT_TARGET_WORDS,
) -> dict[str, str]:
    """确定性组装 beats/from_beats/review 三份 prompt 的公共输入。"""
    topic_s = _clean(topic)
    core_s = _clean(core)
    if not topic_s:
        raise ValueError("topic 不能为空")
    if not core_s:
        raise ValueError("core 不能为空")
    tone_line = ""
    for line in str(tone or "").splitlines():
        if line.strip():
            tone_line = line.strip()
            break
    if not tone_line:
        tone_line = "（按主角处境自然生长，不贴通用口语）"
    try:
        ch = max(1, int(chapter))
    except Exception:  # noqa: BLE001
        ch = 1
    try:
        words = max(500, min(12000, int(target_words)))
    except Exception:  # noqa: BLE001
        words = DEFAULT_TARGET_WORDS
    return {
        "title": _clean(title) or topic_s[:40],
        "chapter": str(ch),
        "topic": topic_s,
        "core": core_s,
        "tone": tone_line[:160],
        "target_words": str(words),
    }


def _last_assistant(messages: list[dict[str, str]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "assistant":
            return str(m.get("content") or "")
    return ""


def generate_with_maliang_loop(
    topic: Any,
    core: Any = "",
    tone: Any = "",
    rounds: int = DEFAULT_REFINE_ROUNDS,
    model: str = "",
    *,
    title: Any = "",
    chapter: int = 1,
    target_words: int = DEFAULT_TARGET_WORDS,
    chat_fn: Callable[..., dict] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_tokens: int = AM_MAX_TOKENS,
    timeout: int = 360,
    trace_messages: bool = False,
    with_debug: bool = False,
    with_ledger: bool = False,
    ledger_card_text: str = "",
    ledger_chapter_number: int = 1,
) -> dict[str, Any]:
    """复现参考实现内核：外化 5 拍章纲 → 依据章纲成稿 → rounds 轮定向自审返工。

    with_debug=True 为阶段AN：每轮返工前先跑 AK 四类一致性捉虫，把结果追加到返工
    user 消息末尾，并记录 debug_issues_count（默认 False，行为与 AM 逐字一致）。
    返回：{beats, drafts[], calls[], model, temperature_note, echo_all_ok, final_text, ...}
    不写盘；每轮 assistant 都是上一轮真实输出（echo 断言 + sha256）。
    """
    chat_fn = chat_fn or llm_service._chat
    t_all = time.time()
    debug_rounds: list[dict[str, Any]] = []
    ledger_rounds: list[dict[str, Any]] = []
    try:
        rv = max(0, min(4, int(rounds)))
    except Exception:  # noqa: BLE001
        rv = DEFAULT_REFINE_ROUNDS

    def _fail(err: str, *, cancelled: bool = False, calls: list | None = None,
              drafts: list | None = None, beats: str = "", beats_meta: dict | None = None,
              partial_error: str = "") -> dict[str, Any]:
        return {
            "ok": False, "cancelled": bool(cancelled), "error": err,
            "partial_error": partial_error,
            "beats": beats, "beats_meta": beats_meta or {},
            "drafts": drafts or [], "final_text": "",
            "calls": calls or [], "calls_count": len(calls or []),
            "rounds": rv, "review_rounds": 0,
            "echo_all_ok": False,
            "model": model or "", "tier": "",
            "temperature_note": TEMPERATURE_NOTE,
            "requested_temperature": None,
            "written_to_disk": False,
            "with_debug": bool(with_debug),
            "with_ledger": bool(with_ledger),
            "debug_rounds": debug_rounds,
            "ledger_rounds": ledger_rounds,
            "debug_total_issues": sum(int(x.get("issues_count") or 0) for x in debug_rounds),
            "ledger_total_issues": sum(int(x.get("issues_count") or 0) for x in ledger_rounds),
            "prompt_ids": {
                "beats_out": AM_BEATS_PROMPT_ID,
                "from_beats": AM_FROM_BEATS_PROMPT_ID,
                "review": AM_REVIEW_PROMPT_ID,
            },
            "total_elapsed_s": round(time.time() - t_all, 2),
            "messages_trace": [] if trace_messages else None,
        }

    if cancel_check is not None and cancel_check():
        return _fail("用户取消", cancelled=True)

    try:
        base = prepare_loop_inputs(
            topic=topic, core=core, tone=tone, title=title,
            chapter=chapter, target_words=target_words,
        )
    except ValueError as e:
        return _fail(str(e))

    calls: list[dict[str, Any]] = []
    drafts: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []
    review_prompts: list[str] = []
    last_meta: dict[str, Any] = {"model": model or "", "tier": "", "temperature": None, "effort": None}

    def _invoke(messages: list[dict[str, str]], *, stage: str, round_no: int,
                expected_prev: str | None, review_round: int = 0) -> dict[str, Any]:
        roles = [m.get("role") for m in messages]
        echo_ok: bool | None = None
        prev_sha = ""
        if expected_prev is not None:
            echoed = _last_assistant(messages)
            echo_ok = echoed == expected_prev
            prev_sha = _sha(expected_prev)
        t0 = time.time()
        r = chat_fn(
            "writer", messages, max_tokens=max_tokens, timeout=timeout,
            model=model, cancel_check=cancel_check,
        ) or {}
        el = round(time.time() - t0, 2)
        ok = bool(r.get("ok"))
        rec: dict[str, Any] = {
            "round": round_no, "stage": stage, "ok": ok,
            "review_round": review_round or None,
            "elapsed_s": el,
            "messages_roles": roles, "messages_count": len(messages),
            "assistant_echo_equals_prev": echo_ok,
            "assistant_sha256": prev_sha,
            "model": r.get("model"), "tier": r.get("tier_used"),
            "prompt_tokens": r.get("prompt_tokens"),
            "completion_tokens": r.get("completion_tokens"),
            "error": "" if ok else str(r.get("error") or "模型调用失败")[:300],
            "cancelled": bool(r.get("cancelled")),
            "debug_issues_count": None,
            "debug_block_injected": False,
            "debug_counts": {},
            "debug_block_sha256": "",
        }
        if r.get("model"):
            last_meta["model"] = r.get("model")
            last_meta["tier"] = r.get("tier_used") or ""
            last_meta["temperature"] = r.get("temperature")
            last_meta["effort"] = r.get("effort")
        calls.append(rec)
        if trace_messages:
            trace.append({"round": round_no, "stage": stage, "review_round": review_round or None,
                          "messages": copy.deepcopy(messages)})
        return {"r": r, "rec": rec, "elapsed_s": el, "echo_ok": echo_ok, "prev_sha": prev_sha}

    # ---------- 第 1 轮：外化 5 拍章纲 ----------
    beats_inputs = {k: base[k] for k in ("title", "chapter", "topic", "core", "tone", "target_words")}
    beats_prompt = get_prompt(AM_BEATS_PROMPT_ID).render(**beats_inputs)
    msgs1 = [{"role": "user", "content": beats_prompt}]
    c1 = _invoke(msgs1, stage="beats_out", round_no=1, expected_prev=None)
    if c1["r"].get("cancelled"):
        return _fail("用户取消（外化章纲）", cancelled=True, calls=calls,
                     drafts=drafts, partial_error="第 1 轮（外化章纲）用户取消")
    if not c1["r"].get("ok"):
        return _fail(f"外化章纲模型调用失败：{c1['r'].get('error') or '未知错误'}", calls=calls)
    beats_raw_http = str(c1["r"].get("text") or "").strip()
    beats_text = llm_service.strip_code_fence(beats_raw_http)
    if not beats_text:
        return _fail("外化章纲返回空文本", calls=calls)
    beats_meta = {"round": 1, "stage": "beats_out", "chars": len(beats_text), "han": _han(beats_text),
                  "sha256": _sha(beats_text), "raw_sha256": _sha(beats_raw_http),
                  "elapsed_s": c1["elapsed_s"], "model": c1["r"].get("model"),
                  "tier": c1["r"].get("tier_used")}
    c1["rec"].update({"output_chars": len(beats_text), "output_han": _han(beats_text),
                      "output_sha256": _sha(beats_text), "raw_sha256": _sha(beats_raw_http)})
    history: list[dict[str, str]] = msgs1 + [{"role": "assistant", "content": beats_text}]
    expected_prev: str = beats_text

    # ---------- 第 2 轮：依据自己的章纲成稿 ----------
    from_inputs = {
        "title": base["title"], "chapter": base["chapter"], "beats": beats_text,
        "tone": base["tone"], "target_words": base["target_words"],
    }
    from_prompt = get_prompt(AM_FROM_BEATS_PROMPT_ID).render(**from_inputs)
    msgs2 = history + [{"role": "user", "content": from_prompt}]
    c2 = _invoke(msgs2, stage="draft_from_beats", round_no=2, expected_prev=expected_prev)
    if c2["r"].get("cancelled"):
        return _fail("用户取消（依据章纲成稿）", cancelled=True, calls=calls, drafts=drafts,
                     beats=beats_text, beats_meta=beats_meta, partial_error="第 2 轮用户取消")
    if not c2["r"].get("ok"):
        return _fail(f"依据章纲成稿模型调用失败：{c2['r'].get('error') or '未知错误'}",
                     calls=calls, beats=beats_text, beats_meta=beats_meta)
    draft_raw = llm_service.strip_code_fence(str(c2["r"].get("text") or "").strip())
    if not draft_raw:
        return _fail("依据章纲成稿返回空文本", calls=calls, beats=beats_text, beats_meta=beats_meta)
    c2["rec"].update({"output_chars": len(draft_raw), "output_han": _han(draft_raw),
                      "output_sha256": _sha(draft_raw), "raw_sha256": _sha(draft_raw)})
    drafts.append({"round": 2, "stage": "draft_from_beats", "text": draft_raw, "raw_text": draft_raw,
                   "chars": len(draft_raw), "han": _han(draft_raw), "sha256": _sha(draft_raw),
                   "elapsed_s": c2["elapsed_s"], "model": c2["r"].get("model")})
    history = msgs2 + [{"role": "assistant", "content": draft_raw}]
    expected_prev = draft_raw
    last_text = draft_raw
    partial_error = ""

    # ---------- 第 3..2+rounds 轮：会话级定向自审返工 ----------
    for r in range(1, rv + 1):
        if cancel_check is not None and cancel_check():
            partial_error = f"第 {r} 轮返工前用户取消，保留上一稿"
            break
        round_no = 2 + r
        review_inputs = {
            "title": base["title"], "chapter": base["chapter"],
            "review_round": str(r), "total_rounds": str(rv),
            "target_words": base["target_words"],
        }
        review_prompt = get_prompt(AM_REVIEW_PROMPT_ID).render(**review_inputs)
        debug_issues_count: int | None = None
        debug_counts: dict[str, int] = {}
        debug_block = ""
        ledger_issues_count: int | None = None
        ledger_codes: list[str] = []
        ledger_block = ""
        if with_debug:
            debug_res = run_manuscript_debug(last_text) or {}
            debug_issues = list(debug_res.get("issues") or debug_res.get("result") or [])
            debug_issues_count = len(debug_issues)
            debug_counts = {str(k): int(v) for k, v in (debug_res.get("counts") or {}).items()}
            debug_block = format_debug_feedback(debug_issues)
            debug_rounds.append({
                "review_round": r,
                "issues_count": debug_issues_count,
                "counts": debug_counts,
                "checks": dict(debug_res.get("checks") or {}),
                "status": debug_res.get("status"),
                "kinds": [str(it.get("kind") or "") for it in debug_issues],
                "input_sha256": _sha(last_text),
                "block_sha256": _sha(debug_block),
                "injected": True,
            })
        if with_ledger:
            from server.services.cross_scene_ledger import run_cross_scene_ledger
            ledger_res = run_cross_scene_ledger(
                last_text, card_text=ledger_card_text,
                chapter_number=ledger_chapter_number,
            ) or {}
            ledger_issues = list(ledger_res.get("issues") or ledger_res.get("p2") or [])
            ledger_issues_count = len(ledger_issues)
            ledger_codes = [str(it.get("code") or "") for it in ledger_issues]
            ledger_block = format_ledger_feedback(ledger_issues)
            ledger_rounds.append({
                "review_round": r,
                "issues_count": ledger_issues_count,
                "codes": ledger_codes,
                "counts": dict(ledger_res.get("counts") or {}),
                "status": ledger_res.get("status"),
                "input_sha256": _sha(last_text),
                "block_sha256": _sha(ledger_block),
                "injected": True,
            })
            if with_debug:
                debug_issues_count = int(debug_issues_count or 0) + ledger_issues_count
        blocks = [b for b in (debug_block, ledger_block) if b]
        if blocks:
            review_prompt = review_prompt + "\n\n" + "\n\n".join(blocks)
        debug_block_all = "\n\n".join(blocks)
        review_prompts.append(review_prompt)
        msgs_r = history + [{"role": "user", "content": review_prompt}]
        cr = _invoke(msgs_r, stage="targeted_review", round_no=round_no,
                     expected_prev=expected_prev, review_round=r)
        cr["rec"].update({
            "debug_issues_count": debug_issues_count,
            "debug_block_injected": bool(with_debug),
            "debug_counts": debug_counts,
            "debug_block_sha256": _sha(debug_block_all) if blocks else "",
            "ledger_issues_count": ledger_issues_count,
            "ledger_codes": ledger_codes,
            "ledger_block_injected": bool(with_ledger),
            "ledger_block_sha256": _sha(ledger_block) if with_ledger else "",
        })
        if cr["r"].get("cancelled"):
            partial_error = f"第 {r} 轮定向自审用户取消，保留上一稿"
            break
        if not cr["r"].get("ok"):
            partial_error = f"第 {r} 轮定向自审失败：{cr['r'].get('error') or '未知错误'}，保留上一稿"
            break
        review_raw = llm_service.strip_code_fence(str(cr["r"].get("text") or "").strip())
        if not review_raw:
            partial_error = f"第 {r} 轮定向自审返回空文本，保留上一稿"
            break
        notes, body, split_ok = _split_review_notes_and_body(review_raw)
        if not body:
            body = review_raw
        cr["rec"].update({"output_chars": len(body), "output_han": _han(body),
                          "output_sha256": _sha(body), "raw_sha256": _sha(review_raw),
                          "split_ok": split_ok})
        drafts.append({"round": round_no, "stage": "targeted_review", "review_round": r,
                       "text": body, "raw_text": review_raw, "notes": notes[:1200],
                       "chars": len(body), "han": _han(body), "sha256": _sha(body),
                       "raw_sha256": _sha(review_raw), "split_ok": split_ok,
                       "debug_issues_count": debug_issues_count,
                       "debug_counts": debug_counts,
                       "ledger_issues_count": ledger_issues_count,
                       "ledger_codes": ledger_codes,
                       "elapsed_s": cr["elapsed_s"], "model": cr["r"].get("model")})
        history = msgs_r + [{"role": "assistant", "content": review_raw}]
        expected_prev = review_raw
        last_text = body

    echo_flags = [c.get("assistant_echo_equals_prev") for c in calls if c.get("round", 0) >= 2]
    echo_all_ok = bool(echo_flags) and all(f is True for f in echo_flags)
    review_calls_done = [c for c in calls if c.get("stage") == "targeted_review" and c.get("ok")]
    return {
        "ok": True, "cancelled": False, "error": "", "partial_error": partial_error,
        "beats": beats_text, "beats_meta": beats_meta,
        "drafts": drafts,
        "final_text": last_text,
        "final_han": _han(last_text), "final_sha256": _sha(last_text),
        "calls": calls, "calls_count": len(calls),
        "rounds": rv,
        "review_rounds": len(review_calls_done),
        "echo_all_ok": echo_all_ok,
        "model": last_meta.get("model") or "",
        "tier": last_meta.get("tier") or "",
        "temperature_note": TEMPERATURE_NOTE,
        "requested_temperature": None,
        "temperature_last": last_meta.get("temperature"),
        "effort_last": last_meta.get("effort"),
        "written_to_disk": False,
        "with_debug": bool(with_debug),
        "with_ledger": bool(with_ledger),
        "debug_rounds": debug_rounds,
        "ledger_rounds": ledger_rounds,
        "debug_total_issues": sum(int(x.get("issues_count") or 0) for x in debug_rounds),
        "ledger_total_issues": sum(int(x.get("issues_count") or 0) for x in ledger_rounds),
        "debug_boundary": DEBUG_FEEDBACK_BOUNDARY,
        "ledger_boundary": LEDGER_FEEDBACK_BOUNDARY,
        "prompt_ids": {
            "beats_out": AM_BEATS_PROMPT_ID,
            "from_beats": AM_FROM_BEATS_PROMPT_ID,
            "review": AM_REVIEW_PROMPT_ID,
        },
        "prompt_versions": {"beats_out": AM_PROMPT_VERSION, "from_beats": AM_PROMPT_VERSION,
                            "review": AM_PROMPT_VERSION},
        "prompts": {"beats_out": beats_prompt, "from_beats": from_prompt,
                    "targeted_review": review_prompts},
        "inputs": {"beats": beats_inputs, "from_beats": from_inputs},
        "total_elapsed_s": round(time.time() - t_all, 2),
        "messages_trace": trace if trace_messages else None,
    }