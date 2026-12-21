"""阶段AL：单脑自规划 + 一次成稿实验服务（可选实验模式，默认链路零改动）。

一个模型在同一次 writer 调用里：先在心里按 5 拍想清楚（每拍：事 / 看到什么 / 怎么掂量 / 说了什么），
再直接写正文。只喂：精简总纲（≤400 字）+ 本章 1 件事（含章末停点）+ 一句口气。
明确不喂：events.json / plan.json / narration.json / 声纹 JSON / gate 禁令清单 / 态度词表 / 数字阈值。
不写盘、不覆盖正式章（调用方决定落哪）。
"""
from __future__ import annotations

import time
from typing import Any, Callable

from server.prompting.registry import get_prompt
from server.services import llm_service

ONEBRAIN_PROMPT_ID = "chapter_onebrain"
ONEBRAIN_PROMPT_VERSION = "1"
ONEBRAIN_MAX_OUTLINE_CHARS = 400
ONEBRAIN_MAX_TOKENS = 8000
DEFAULT_TARGET_WORDS = 3000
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


def render_onebrain_prompt(inputs: dict[str, str]) -> str:
    """按注册制取 chapter_onebrain 模板并渲染。"""
    return get_prompt(ONEBRAIN_PROMPT_ID).render(**inputs)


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
) -> dict[str, Any]:
    """一次 writer 调用写完一章；不写盘。记录模型/温度/effort 供排查隐藏变量。"""
    chat_fn = chat_fn or llm_service._chat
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