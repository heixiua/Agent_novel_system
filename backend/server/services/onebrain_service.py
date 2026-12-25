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
from pathlib import Path
from typing import Any, Callable

from server.prompting.registry import get_prompt
from server.services import llm_service

ONEBRAIN_PROMPT_ID = "chapter_onebrain"
ONEBRAIN_PROMPT_VERSION = "4"
ONEBRAIN_MAX_OUTLINE_CHARS = 400
ONEBRAIN_MAX_TOKENS = 8000
ONEBRAIN_PREV_TAIL_CHARS = 300
DEFAULT_TARGET_WORDS = 3000
ONEBRAIN_TEMPERATURE = 0.8
ONEBRAIN_DEFAULT_MODEL = "DeepSeek-V4.1-Flash"
NEUTRAL_TONE_FALLBACK = "（按主角处境自然生长，不贴通用口语）"
TEMP_VERIFY_FAIL_MSG = "温度硬校验失败：实际请求体未按 0.8 发送 temperature，已拦截出稿"
EFFORT_NOTE = "workbuddy / OpenAI 兼容通道 body 未暴露 reasoning_effort；本服务不传 effort"

_INPUT_KEYS = (
    "title", "chapter", "outline", "chapter_event", "ending_stop", "tone", "target_words",
    "prev_state", "prev_tail", "prev_facts", "prev_block", "rule_cost_note",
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


def _chapter_number(value: Any) -> int:
    try:
        return max(1, int(value or 1))
    except Exception:  # noqa: BLE001
        return 1


def _compact_ws(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _tail_chars(text: Any, limit: int = ONEBRAIN_PREV_TAIL_CHARS) -> str:
    """上一章末尾：压掉多余空白，最多保留最后 limit 字（不截开头成残句也接受，确保是末尾）。"""
    compact = _compact_ws(text)
    if limit and len(compact) > limit:
        return compact[-limit:].lstrip()
    return compact


def build_rule_cost_note(chapter: Any) -> str:
    """按章口径生成规则代价提示：第1章硬要求首次亮相；第2+章仅新规则/首次规则要求。"""
    ch = _chapter_number(chapter)
    if ch == 1:
        return (
            "硬要求：若本章金手指/核心规则首次亮相，必须在正文里写清至少一个触发条件或代价/边界"
            "（会耗什么、有什么不能查、查错会怎样），哪怕一句话。只给效果不给代价不算立住规则。"
        )
    return (
        "按需：只有本章首次引入新的金手指/核心规则，或某条规则第一次在正文亮相时，"
        "才必须写清至少一个触发条件或代价/边界（会耗什么、有什么不能查、查错会怎样），哪怕一句话；"
        "已经立住的规则不要重复解释，也不要让角色重新介绍一遍。只给效果不给代价不算立住规则。"
    )


def build_prev_block(
    *, chapter: Any, prev_state: Any = "", prev_tail: Any = "", prev_facts: Any = "",
) -> str:
    """第2+章跨章衔接块；第1章或状态/硬事实/末尾全空时返回空串（空安全，不渲染）。

    prev_facts：上一章已人工确认的硬事实卡（confirm facts）编号列表；作为最高优先
    衔接依据并入 prev_block。
    """
    ch = _chapter_number(chapter)
    if ch < 2:
        return ""
    state = _clean(prev_state)
    tail = _tail_chars(prev_tail)
    facts = str(prev_facts or "").strip()
    if not state and not tail and not facts:
        return ""
    bits: list[str] = []
    if state:
        bits.append("【上一章状态（衔接）】\n" + state)
    if facts:
        bits.append("【上一章已确认硬事实】\n" + facts)
    if tail:
        bits.append("【上一章末尾（原文）】\n" + tail)
    bits.append(
        "【承接要求】\n"
        "接着上一章写：人物位置、道具在谁手里/什么状态、时间天色、称呼与身份要和上一章末尾一致，"
        "并严格遵守【上一章已确认硬事实】（称呼、时间、身份、道具归属以硬事实为准，不得矛盾）；"
        "不要复述上一章已发生的内容，直接推进本章。"
    )
    return "\n\n".join(bits)


def _read_prev_confirmed_facts(book_root: Any, chapter: int) -> str:
    """阶段BE：读 canon/confirmed_facts.json 里 <= chapter-1 的累积已确认条目 → 编号列表文本。

    第 2+ 章才读；无书根/无文件/无条目返回空串（空安全，不报错）。
    """
    ch = _chapter_number(chapter)
    if ch < 2 or not book_root:
        return ""
    try:
        from server.services.confirmed_facts_service import (
            format_confirmed_facts, load_cumulative_facts,
        )

        items = load_cumulative_facts(Path(str(book_root)), ch - 1)
        return format_confirmed_facts(items)
    except Exception:  # noqa: BLE001
        return ""


def _read_prev_chapter_tail(book_root: Any, chapter: int) -> str:
    """读上一章正文末尾 300 字（读不到返回空串，不报错）。不硬编码书根。"""
    ch = _chapter_number(chapter)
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
            if not p.is_file():
                continue
            raw = p.read_text(encoding="utf-8-sig", errors="replace").strip()
            if raw:
                return _tail_chars(raw)
        except Exception:  # noqa: BLE001
            continue
    return ""


def _normalize_prepared_inputs(inputs: dict[str, Any]) -> dict[str, str]:
    """把已备好的输入规整为 prompt 变量（只保留白名单键，不喂 JSON 块/阈值）。"""
    raw = inputs or {}
    d = {k: _clean(raw.get(k)) for k in _INPUT_KEYS}
    if not d["chapter_event"]:
        raise ValueError("本章 1 件事不能为空")
    if not d["outline"]:
        raise ValueError("精简总纲不能为空（至少给题材/核心种子/主角处境/能力规则之一）")
    d["title"] = d["title"] or "未命名"
    d["chapter"] = str(_chapter_number(d["chapter"]))
    ch = int(d["chapter"])
    d["ending_stop"] = d["ending_stop"] or "（无）"
    first_tone = next((ln.strip() for ln in d["tone"].splitlines() if ln.strip()), "")
    d["tone"] = (first_tone or NEUTRAL_TONE_FALLBACK)[:160]
    try:
        words = max(500, min(12000, int(d["target_words"] or DEFAULT_TARGET_WORDS)))
    except Exception:  # noqa: BLE001
        words = DEFAULT_TARGET_WORDS
    d["target_words"] = str(words)
    if ch == 1:
        d["prev_state"] = ""
        d["prev_tail"] = ""
        d["prev_facts"] = ""
    else:
        d["prev_state"] = _clean(d["prev_state"])
        d["prev_tail"] = _tail_chars(d["prev_tail"])
        d["prev_facts"] = str(d["prev_facts"] or "").strip()
    d["prev_block"] = build_prev_block(
        chapter=ch, prev_state=d["prev_state"], prev_tail=d["prev_tail"], prev_facts=d["prev_facts"],
    )
    d["rule_cost_note"] = build_rule_cost_note(ch)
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
    prev_state: Any = "",
    prev_tail: Any = "",
    prev_facts: Any = "",
) -> dict[str, str]:
    """确定性组装 onebrain prompt 输入（不调模型、不读盘、不带任何 JSON 块）。"""
    event = _clean(chapter_event)
    if not event:
        raise ValueError("本章 1 件事不能为空")
    outline = build_outline_text(genre=genre, seed=seed, protagonist=protagonist, rule=rule)
    if not outline:
        raise ValueError("精简总纲不能为空（至少给题材/核心种子/主角处境/能力规则之一）")
    return _normalize_prepared_inputs({
        "title": _clean(title) or "未命名",
        "chapter": _chapter_number(chapter),
        "outline": outline,
        "chapter_event": event,
        "ending_stop": _clean(ending_stop) or "（无）",
        "tone": _clean(tone),
        "target_words": target_words,
        "prev_state": prev_state,
        "prev_tail": prev_tail,
        "prev_facts": prev_facts,
    })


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
    book_root: Any = None,
) -> dict[str, str]:
    """把生成链装配好的上下文折成单脑直出的输入（确定性，不调模型）。

    chapter>=2 时从 ctx 的「上一章状态（衔接）」取 prev_state，从 book_root 的上一章正文取末尾
    200–300 字作 prev_tail，并从 canon/confirmed_facts.json 读 <= chapter-1 的累积已确认硬事实作 prev_facts；
    第 1 章三者均为空（空安全）。
    """
    parts = list((ctx or {}).get("parts") or [])
    ch = _chapter_number(chapter)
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
    outline_src = total_txt or world_txt or _part_text("口径表") or card or str(instruction or "").strip() or f"《{book_name}》第{ch}章"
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
        event = instr or f"《{book_name}》第{ch}章：本章开篇推进"
    event = _clean(event, 1200)

    ending = _card_section(card, "章末钩子", "章末停点") or "（无）"

    tone_src = _card_section(card, "给写手的口气与拍感")
    style_text = _part_text("文风指纹", "风格范式")
    tone = next((ln.strip() for ln in tone_src.splitlines() if ln.strip()), "")
    if not tone:
        tone = next((ln.strip() for ln in style_text.splitlines() if ln.strip()), "")
    if not tone:
        tone = NEUTRAL_TONE_FALLBACK

    prev_state = _part_text("上一章状态") if ch > 1 else ""
    prev_tail = _read_prev_chapter_tail(book_root, ch) if ch > 1 else ""
    prev_facts = _read_prev_confirmed_facts(book_root, ch) if ch > 1 else ""

    return _normalize_prepared_inputs({
        "title": _clean(book_name) or "未命名",
        "chapter": ch,
        "outline": outline,
        "chapter_event": event,
        "ending_stop": _clean(ending),
        "tone": tone[:160],
        "target_words": target_words,
        "prev_state": prev_state,
        "prev_tail": prev_tail,
        "prev_facts": prev_facts,
    })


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
    prev_text: str = "",
    book_root: Any = None,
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
        # 阶段AY：跨章复读只比上一章和本章；第1章不跑；只记 P2 提示，不进返工
        cross_issues: list[dict[str, Any]] = []
        cross_stats: dict[str, Any] = {}
        try:
            if with_debug and int(chapter_number) > 1 and str(prev_text or "").strip():
                from server.services.cross_chapter_repeat import (
                    check_cross_chapter_repeat, cross_chapter_stats,
                )
                cross_issues = check_cross_chapter_repeat(final_text, prev_text) or []
                cross_stats = cross_chapter_stats(final_text, prev_text) or {}
        except Exception as e:  # noqa: BLE001
            cross_issues = []
            cross_stats = {"error": str(e)[:200]}
        # 阶段BA：章纲卡 C3 定位器（切拍/钩子/新硬事实），只记 P2 提示，不阻断、不进返工
        card_c3_issues: list[dict[str, Any]] = []
        try:
            if with_debug and str(card_text or "").strip():
                from server.services.chapter_card_c3_check import (
                    check_card_landing, extract_card_c3,
                )
                c3 = extract_card_c3(card_text)
                prev_facts_list = [
                    re.sub(r"^\s*\d+[.、)]\s*", "", ln).strip()
                    for ln in str(inputs.get("prev_facts") or "").splitlines()
                    if ln.strip()
                ]
                skip_new_facts = int(chapter_number) <= 1 and not prev_facts_list
                card_c3_issues = check_card_landing(
                    final_text, c3, prev_facts_list, book_root=book_root,
                    chapter=int(chapter_number),
                    skip_new_facts=skip_new_facts,
                ) or []
        except Exception as e:  # noqa: BLE001
            card_c3_issues = []
        p2_hints: list[dict[str, Any]] = []
        for it in debug_issues + ledger_issues + cross_issues + card_c3_issues:
            if isinstance(it, dict):
                hint = {
                    "level": "P2",
                    "kind": str(it.get("kind") or ""),
                    "code": str(it.get("code") or ""),
                    "detail": str(it.get("detail") or it.get("why") or ""),
                    "quotes": list(it.get("quotes") or [])[:4],
                    "hint": str(it.get("hint") or ""),
                    "source": str(it.get("source") or ""),
                }
                if "para" in it:
                    hint["para"] = it.get("para")
                p2_hints.append(hint)
        res["final_debug"] = final_debug
        res["final_ledger"] = final_ledger
        res["cross_chapter_issues"] = cross_issues
        res["cross_chapter_stats"] = cross_stats
        res["card_c3_issues"] = card_c3_issues
        res["p2_hints"] = p2_hints[:60]
        res["p2_hint_count"] = len(p2_hints)
        counts = dict(final_debug.get("counts") or {})
        res["mental_template_repeat_count"] = int(counts.get("mental_template_repeat") or 0)
        res["amount_motif_repeat_count"] = int(counts.get("amount_motif_repeat") or 0)
    else:
        res.setdefault("final_debug", {})
        res.setdefault("final_ledger", {})
        res.setdefault("cross_chapter_issues", [])
        res.setdefault("cross_chapter_stats", {})
        res.setdefault("card_c3_issues", [])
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
    book_root: Any = None,
    trace_messages: bool = False,  # 保留参数位，与 production 调用口径对齐（prompt 已全量记录）
    cancel_check: Callable[[], bool] | None = None,
    base_chat_fn: Callable[..., dict] | None = None,
    with_debug: bool = True,
    with_ledger: bool = True,
) -> dict[str, Any]:
    """生成链接线用：从装配上下文折输入后走默认单脑直出。"""
    inp = inputs_from_context(
        book_name=book_name, chapter=chapter, instruction=instruction,
        ctx=ctx, card_text=card_text, target_words=target_words, book_root=book_root,
    )
    prev_text = ""
    try:
        if int(chapter) > 1 and book_root:
            from server.services.cross_chapter_repeat import load_prev_chapter_text
            prev_text = load_prev_chapter_text(book_root, chapter)
    except Exception:  # noqa: BLE001
        prev_text = ""
    return run_onebrain_chapter(
        inp, model=model, chat_fn=base_chat_fn, cancel_check=cancel_check,
        card_text=card_text, chapter_number=chapter, prev_text=prev_text,
        book_root=book_root, with_debug=with_debug, with_ledger=with_ledger,
    )