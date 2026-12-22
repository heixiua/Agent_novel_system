"""单脑自规划 + 一次成稿服务（阶段AS A'' 起为默认出稿模式）。

一个模型在同一次 writer 调用里：先在心里按 5 拍想清楚（每拍：事与物理状态 / 看到什么与规则露出 /
怎么掂量 / 说了什么），再直接写正文。只喂：精简总纲（≤400 字）+ 本章 1 件事（含章末停点）+ 一句口气。
默认出稿走 `run_onebrain_from_context`：温度硬校验 0.8（实际请求体未证实则拦截出稿）；
AK 六类 + AO 跨场账本保留运行，只记 P2 提示、不注入返工、不阻断（单脑一次成稿没有返工环节）。
不写盘、不覆盖正式章（调用方决定落哪）。
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from server.prompting.registry import get_prompt
from server.services import llm_service

ONEBRAIN_PROMPT_ID = "chapter_onebrain"
ONEBRAIN_PROMPT_VERSION = "2"
ONEBRAIN_MAX_OUTLINE_CHARS = 400
ONEBRAIN_MAX_TOKENS = 8000
DEFAULT_TARGET_WORDS = 3000
ONEBRAIN_TEMPERATURE = 0.8
ONEBRAIN_DEFAULT_MODEL = "DeepSeek-V4.1-Flash"
TEMP_VERIFY_FAIL_MSG = "温度硬校验失败：实际请求体未按 0.8 发送 temperature，已拦截出稿"
EFFORT_NOTE = "workbuddy / OpenAI 兼容通道 body 未暴露 reasoning_effort；本服务不传 effort"

_INPUT_KEYS = (
    "title", "chapter", "outline", "chapter_event", "ending_stop", "tone", "target_words",
)


def _clean(value: Any, limit: int = 0) -> str:
    s = str(value or "").strip()
    if limit and len(s) > limit:
        s = s[:limit].rstrip()
    return s


def build_outline_text(
    *,
    genre: Any = "",
    seed: Any = "",
    protagonist: Any = "",
    rule: Any = "",
    limit: int = ONEBRAIN_MAX_OUTLINE_CHARS,
) -> str:
    """把题材/核心种子/主角处境/能力规则拼成统一口径的精简总纲，总长 ≤ limit 字。"""
    parts = [
        ("题材", _clean(genre)),
        ("核心种子", _clean(seed)),
        ("主角处境", _clean(protagonist)),
        ("能力规则", _clean(rule)),
    ]
    text = "\n".join(f"{k}：{v}" for k, v in parts if v).strip()
    if limit and len(text) > limit:
        text = text[: max(1, limit - 1)].rstrip() + "…"
    return text


def _normalize_prepared_inputs(inputs: dict[str, Any]) -> dict[str, str]:
    """把已备好的 7 项输入规整为 prompt 变量（只保留 7 键，不喂 JSON 块/阈值）。"""
    raw = inputs or {}
    d = {k: _clean(raw.get(k)) for k in _INPUT_KEYS}
    if not d["chapter_event"]:
        raise ValueError("本章 1 件事不能为空")
    if not d["outline"]:
        raise ValueError("精简总纲不能为空（至少给题材/核心种子/主角处境/能力规则之一）")
    d["title"] = d["title"] or "未命名"
    try:
        d["chapter"] = str(max(1, int(d["chapter"] or 1)))
    except Exception:  # noqa: BLE001
        d["chapter"] = "1"
    d["ending_stop"] = d["ending_stop"] or "（无）"
    first_tone = next((ln.strip() for ln in d["tone"].splitlines() if ln.strip()), "")
    d["tone"] = (first_tone or "（按主角处境自然生长，不贴通用口语）")[:160]
    try:
        words = max(500, min(12000, int(d["target_words"] or DEFAULT_TARGET_WORDS)))
    except Exception:  # noqa: BLE001
        words = DEFAULT_TARGET_WORDS
    d["target_words"] = str(words)
    return d


def prepare_onebrain_inputs(
    *,
    title: Any,
    genre: Any = "",
    seed: Any = "",
    protagonist: Any = "",
    rule: Any = "",
    chapter_event: Any,
    ending_stop: Any = "",
    tone: Any = "",
    chapter: int = 1,
    target_words: int = DEFAULT_TARGET_WORDS,
) -> dict[str, str]:
    """确定性组装 onebrain prompt 的 7 项输入（不调模型、不读盘、不带任何 JSON 块）。"""
    event = _clean(chapter_event)
    if not event:
        raise ValueError("本章 1 件事不能为空")
    outline = build_outline_text(genre=genre, seed=seed, protagonist=protagonist, rule=rule)
    if not outline:
        raise ValueError("精简总纲不能为空（至少给题材/核心种子/主角处境/能力规则之一）")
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
        "title": _clean(title) or "未命名",
        "chapter": str(ch),
        "outline": outline,
        "chapter_event": event,
        "ending_stop": _clean(ending_stop) or "（无）",
        "tone": tone_line[:160],
        "target_words": str(words),
    }


def _card_section(card_text: str, *keywords: str) -> str:
    """从章纲卡 Markdown 里取指定二级标题下的正文（找不到返回空串）。"""
    lines = str(card_text or "").splitlines()
    start = -1
    for i, line in enumerate(lines):
        if line.lstrip().startswith("## ") and any(k in line for k in keywords):
            start = i
            break
    if start < 0:
        return ""
    body: list[str] = []
    for line in lines[start + 1:]:
        if line.lstrip().startswith("## "):
            break
        body.append(line)
    return "\n".join(body).strip()


def inputs_from_context(
    *,
    book_name: str,
    chapter: int,
    instruction: str = "",
    ctx: dict[str, Any] | None = None,
    card_text: str = "",
    target_words: int = DEFAULT_TARGET_WORDS,
) -> dict[str, str]:
    """把生成链装配好的上下文折成单脑直出的 7 项输入（确定性，不调模型）。"""
    parts = list((ctx or {}).get("parts") or [])
    card = str(card_text or "").strip()
    if not card:
        card = next((str(p.get("text") or "") for p in parts
                     if str(p.get("label") or "").startswith("章纲卡")), "")

    def _part_text(*prefixes: str) -> str:
        return next((str(p.get("text") or "").strip() for p in parts
                     if any(str(p.get("label") or "").startswith(x) for x in prefixes)
                     and str(p.get("text") or "").strip()), "")

    total_txt = _part_text("总纲")
    world_txt = _part_text("世界观设定")
    rule_txt = _card_section(world_txt, "规则与代价", "规则", "代价") if world_txt else ""
    outline_src = total_txt or world_txt or _part_text("口径表") or card or str(instruction or "").strip() or f"《{book_name}》第{chapter}章"
    if total_txt and rule_txt:
        # 精简总纲必须给核心规则的代价/限制留位置（哪怕一句话）；规则段优先占位，避免被总纲挤出 400 字
        outline = _clean(total_txt, 240) + "\n规则与代价：" + _clean(rule_txt, 150)
    else:
        outline = _clean(outline_src, ONEBRAIN_MAX_OUTLINE_CHARS)
        if len(outline_src) > ONEBRAIN_MAX_OUTLINE_CHARS:
            outline = outline[: max(1, ONEBRAIN_MAX_OUTLINE_CHARS - 1)].rstrip() + "…"
    if len(outline) > ONEBRAIN_MAX_OUTLINE_CHARS:
        outline = outline[: max(1, ONEBRAIN_MAX_OUTLINE_CHARS - 1)].rstrip() + "…"

    event = _card_section(card, "本章必发生的", "本章必发生")
    instr = str(instruction or "").strip()
    if event and instr and instr not in event:
        event = event + "\n补充要求：" + instr
    elif not event:
        event = instr or f"《{book_name}》第{chapter}章：本章开篇推进"
    event = _clean(event, 1200)

    ending = _card_section(card, "章末钩子", "章末停点") or "（无）"

    tone_src = _card_section(card, "给写手的口气与拍感")
    style_text = _part_text("文风指纹", "风格范式")
    tone = next((ln.strip() for ln in tone_src.splitlines() if ln.strip()), "")
    if not tone:
        tone = next((ln.strip() for ln in style_text.splitlines() if ln.strip()), "")
    if not tone:
        tone = "冷、实、带一点自嘲的盘算"

    return {
        "title": _clean(book_name) or "未命名",
        "chapter": str(max(1, int(chapter))),
        "outline": outline,
        "chapter_event": event,
        "ending_stop": _clean(ending),
        "tone": tone[:160],
        "target_words": str(max(500, min(12000, int(target_words)))),
    }


def render_onebrain_prompt(inputs: dict[str, str]) -> str:
    """按注册制取 chapter_onebrain 模板并渲染。"""
    return get_prompt(ONEBRAIN_PROMPT_ID).render(**inputs)


def resolve_onebrain_model(configured_model: str = "") -> str:
    """默认单脑出稿模型：优先显式配置；空配置且 AMD 启用时取轮A同款模型。"""
    m = str(configured_model or "").strip()
    if m:
        return m
    if llm_service.amd_enabled():
        return ONEBRAIN_DEFAULT_MODEL
    return ""


def generate_chapter_onebrain(
    *,
    title: Any,
    genre: Any = "",
    seed: Any = "",
    protagonist: Any = "",
    rule: Any = "",
    chapter_event: Any,
    ending_stop: Any = "",
    tone: Any = "",
    chapter: int = 1,
    target_words: int = DEFAULT_TARGET_WORDS,
    model: str = "",
    chat_fn: Callable[..., dict] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_tokens: int = ONEBRAIN_MAX_TOKENS,
    timeout: int = 360,
    temperature: float | None = None,
    inputs_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """一次 writer 调用写完一章；不写盘。记录模型/温度/effort 供排查隐藏变量。"""
    chat_fn = chat_fn or llm_service._chat
    if inputs_override is not None:
        inputs = _normalize_prepared_inputs(inputs_override)
    else:
        inputs = prepare_onebrain_inputs(
            title=title, genre=genre, seed=seed, protagonist=protagonist, rule=rule,
            chapter_event=chapter_event, ending_stop=ending_stop, tone=tone,
            chapter=chapter, target_words=target_words,
        )
    prompt = render_onebrain_prompt(inputs)
    t0 = time.time()
    r = chat_fn(
        "writer", [{"role": "user", "content": prompt}],
        max_tokens=max_tokens, timeout=timeout, model=model,
        temperature=temperature, cancel_check=cancel_check,
    )
    elapsed = round(time.time() - t0, 2)
    meta = {
        "calls": 1,
        "elapsed_s": elapsed,
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "requested_temperature": temperature,
        "temperature": r.get("temperature"),
        "effort": r.get("effort"),
        "effort_note": EFFORT_NOTE,
        "prompt_id": ONEBRAIN_PROMPT_ID,
        "prompt_version": ONEBRAIN_PROMPT_VERSION,
        "prompt": prompt,
        "inputs": inputs,
        "input_keys": list(inputs.keys()),
    }
    if r.get("cancelled"):
        return {"ok": False, "cancelled": True, "error": "用户取消", "text": "", **meta}
    if not r.get("ok"):
        return {"ok": False, "error": str(r.get("error") or "onebrain 模型调用失败"), "text": "", **meta}
    text = llm_service.strip_code_fence((r.get("text") or "").strip())
    if not text:
        return {"ok": False, "error": "onebrain 返回空文本", "text": "", **meta}
    return {
        "ok": True,
        "text": text,
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
        **meta,
    }


def run_onebrain_chapter(
    inputs: dict[str, Any],
    *,
    model: str = "",
    chat_fn: Callable[..., dict] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    card_text: str = "",
    chapter_number: int = 1,
    with_debug: bool = True,
    with_ledger: bool = True,
    max_tokens: int = ONEBRAIN_MAX_TOKENS,
    timeout: int = 360,
) -> dict[str, Any]:
    """默认单脑直出（一次调用）：温度 0.8 硬校验 + AK 六类/AO 账本只记 P2 提示（不返工）。

    chat_fn 默认 llm_service._chat；单测可注入假通道模拟静默回落。
    """
    t0 = time.time()
    base_chat = chat_fn or llm_service._chat
    audit: list[dict[str, Any]] = []
    blocked_by_temp = False

    def _ob_chat(role: str, messages: list[dict], **kw: Any) -> dict[str, Any]:
        nonlocal blocked_by_temp
        kw.pop("temperature", None)
        r = base_chat(role, messages, temperature=ONEBRAIN_TEMPERATURE, **kw) or {}
        v = llm_service.verify_temperature_result(r, ONEBRAIN_TEMPERATURE)
        last = {}
        if base_chat is llm_service._chat:
            last = llm_service.get_last_request_temperature() or {}
        actual = r.get("request_temperature")
        if last and last.get("request_temperature") is not None:
            actual = last.get("request_temperature")
        entry = {
            "role": role,
            "ok": bool(r.get("ok")),
            "tier_used": r.get("tier_used") or "",
            "model": r.get("model") or model,
            "temperature_expected": ONEBRAIN_TEMPERATURE,
            "temperature_sent": r.get("temperature_sent"),
            "request_temperature": actual,
            "verified": bool(v.get("verified")),
            "reason": str(v.get("reason") or ""),
        }
        audit.append(entry)
        if r.get("ok") and not v.get("verified"):
            blocked_by_temp = True
            return {
                **r, "ok": False, "text": "",
                "error": f"{TEMP_VERIFY_FAIL_MSG}（{v.get('reason') or '未知原因'}）",
                "temperature_verified": False,
                "_temp_blocked": True,
            }
        return r

    use_model = resolve_onebrain_model(model)
    res = generate_chapter_onebrain(
        title="", genre="", seed="", protagonist="", rule="",
        chapter_event="", ending_stop="", tone="",
        chapter=chapter_number, model=use_model, chat_fn=_ob_chat,
        cancel_check=cancel_check, max_tokens=max_tokens, timeout=timeout,
        temperature=ONEBRAIN_TEMPERATURE, inputs_override=inputs,
    ) or {}

    ok_entries = [e for e in audit if e["ok"]]
    temps = sorted({str(e["request_temperature"]) for e in ok_entries})
    temperature_verified = bool(ok_entries) and all(e["verified"] for e in ok_entries)
    warning = ""
    if not temperature_verified:
        if blocked_by_temp or any(e["ok"] and not e["verified"] for e in audit):
            reasons = [
                f"{e['tier_used'] or '未知档'}:{e['reason']}"
                for e in audit if e["ok"] and not e["verified"]
            ]
            warning = TEMP_VERIFY_FAIL_MSG + (f"（{'; '.join(reasons[:3])}）" if reasons else "")
        elif not ok_entries:
            warning = "没有任何成功调用可证实 temperature，不允许出稿"
        else:
            warning = TEMP_VERIFY_FAIL_MSG

    res.update({
        "structure": "onebrain",
        "mode": "单脑一次成稿+AK六类/AO账本仅P2提示+temperature0.8硬校验",
        "temperature_expected": ONEBRAIN_TEMPERATURE,
        "temperature_verified": bool(temperature_verified),
        "temperature_actual": temps,
        "temperature_audit": audit,
        "temperature_warning": warning,
        "calls_count": res.get("calls") or 0,
    })
    res["final_text"] = str(res.get("text") or "") if res.get("ok") else ""

    if res.get("ok") and not temperature_verified:
        res["_unverified_final_text"] = res["final_text"]
        res["final_text"] = ""
        res["ok"] = False
        res["blocked"] = True
        res["error"] = warning or TEMP_VERIFY_FAIL_MSG
    elif not res.get("ok"):
        if blocked_by_temp:
            res["blocked"] = True
        if blocked_by_temp and TEMP_VERIFY_FAIL_MSG not in str(res.get("error") or ""):
            res["error"] = f"{TEMP_VERIFY_FAIL_MSG}（{str(res.get('error') or '')[:200]}）"
        res["final_text"] = ""
        if not res.get("error"):
            res["error"] = warning or "默认单脑出稿失败"

    final_text = str(res.get("final_text") or "")
    if res.get("ok") and final_text:
        # AK 六类 + AO 跨场账本：只记 P2 提示，不注入返工、不阻断（单脑没有返工环节）
        try:
            if with_debug:
                from server.services.manuscript_debug_service import run_manuscript_debug
                final_debug = run_manuscript_debug(final_text) or {}
            else:
                final_debug = {"ok": True, "issues": [], "counts": {}, "p2": 0}
        except Exception as e:  # noqa: BLE001
            final_debug = {"ok": False, "error": str(e)[:200], "issues": [], "counts": {}, "p2": 0}
        try:
            if with_ledger:
                from server.services.cross_scene_ledger import run_cross_scene_ledger
                final_ledger = run_cross_scene_ledger(
                    final_text, card_text=card_text, chapter_number=chapter_number,
                ) or {}
            else:
                final_ledger = {"ok": True, "issues": [], "counts": {}, "p2": 0}
        except Exception as e:  # noqa: BLE001
            final_ledger = {"ok": False, "error": str(e)[:200], "issues": [], "counts": {}, "p2": 0}
        debug_issues = list(final_debug.get("issues") or final_debug.get("result") or [])
        ledger_issues = list(final_ledger.get("issues") or [])
        p2_hints: list[dict[str, Any]] = []
        for it in debug_issues + ledger_issues:
            if isinstance(it, dict):
                p2_hints.append({
                    "level": "P2",
                    "kind": str(it.get("kind") or ""),
                    "code": str(it.get("code") or ""),
                    "detail": str(it.get("detail") or it.get("why") or ""),
                    "quotes": list(it.get("quotes") or [])[:4],
                    "hint": str(it.get("hint") or ""),
                    "source": str(it.get("source") or ""),
                })
        res["final_debug"] = final_debug
        res["final_ledger"] = final_ledger
        res["p2_hints"] = p2_hints[:60]
        res["p2_hint_count"] = len(p2_hints)
        counts = dict(final_debug.get("counts") or {})
        res["mental_template_repeat_count"] = int(counts.get("mental_template_repeat") or 0)
        res["amount_motif_repeat_count"] = int(counts.get("amount_motif_repeat") or 0)
    else:
        res.setdefault("final_debug", {})
        res.setdefault("final_ledger", {})
        res.setdefault("p2_hints", [])
        res.setdefault("p2_hint_count", 0)
        res.setdefault("mental_template_repeat_count", 0)
        res.setdefault("amount_motif_repeat_count", 0)

    res["total_elapsed_s"] = round(time.time() - t0, 2)
    return res


def run_onebrain_from_context(
    *,
    book_name: str,
    chapter: int,
    instruction: str = "",
    ctx: dict[str, Any] | None = None,
    card_text: str = "",
    model: str = "",
    target_words: int = DEFAULT_TARGET_WORDS,
    trace_messages: bool = False,  # 保留参数位，与 production 调用口径对齐（prompt 已全量记录）
    cancel_check: Callable[[], bool] | None = None,
    base_chat_fn: Callable[..., dict] | None = None,
    with_debug: bool = True,
    with_ledger: bool = True,
) -> dict[str, Any]:
    """生成链接线用：从装配上下文折输入后走默认单脑直出。"""
    inp = inputs_from_context(
        book_name=book_name, chapter=chapter, instruction=instruction,
        ctx=ctx, card_text=card_text, target_words=target_words,
    )
    return run_onebrain_chapter(
        inp, model=model, chat_fn=base_chat_fn, cancel_check=cancel_check,
        card_text=card_text, chapter_number=chapter,
        with_debug=with_debug, with_ledger=with_ledger,
    )