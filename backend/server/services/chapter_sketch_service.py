"""阶段S：单 agent 速写通道（一次 writer 调用写完第 N 章）。

与现有 scene_sim 多节点链路并存，默认不接入一键开书/下一章；
输入从现有 assemble_context() 的返回（ctx["parts"]）取，不新造装配。
不注入量化阈值、态度词表、正反例或 beat 日志，只留 3 条红线（见 chapter_sketch.md）。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable

from server.prompting.registry import get_prompt
from server.services import llm_service

SKETCH_PROMPT_ID = "chapter_sketch"
SKETCH_PROMPT_VERSION = "1"
VOLUME_LIMIT = 800
PREV_TAIL_LIMIT = 300
DEFAULT_TARGET_WORDS = 2500


def _pick(ctx: dict[str, Any], key: str) -> str:
    """从 assemble_context() 的 parts 里按 label 子串取正文（与 scene_sim._pick 同口径）。"""
    for p in ctx.get("parts") or []:
        if key in str(p.get("label") or "") and str(p.get("text") or "").strip():
            return str(p["text"])
    return ""


def style_display_name(style_value: str) -> str:
    """把 style id/别名归一成 STYLES 的可读名称；未知风格原样返回。"""
    try:
        from server.prompting.style_library import find_style

        s = find_style(style_value or "")
        if s:
            return str(s.get("name") or style_value)
    except Exception:  # noqa: BLE001
        pass
    return (style_value or "").strip() or "（未指定）"


def volume_relevant_text(volume_text: str, chapter: int, limit: int = VOLUME_LIMIT) -> str:
    """取卷纲相关段 ≤ limit 字：开头卷契约/目标 + 含本章号或本章章位表行的片段。"""
    text = (volume_text or "").strip()
    if not text:
        return "（无）"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    hits: list[str] = []
    for ln in lines:
        if f"第{chapter}章" in ln or re.match(rf"^\|\s*{chapter}\s*\|", ln):
            if ln not in hits:
                hits.append(ln)
        if len(hits) >= 3:
            break
    head = text[: max(0, limit - 40)].strip()
    extra = ("\n本章相关：" + "；".join(h[:120] for h in hits)) if hits else ""
    out = (head + extra).strip()
    return out[:limit] if out else "（无）"


def _tone_from_voices(voices_text: str) -> str:
    """取本章人物的口气（阶段T 2026-12-20：优先「生计口气」，回退「脾气钩子」）。

    - 生计口气 = 角色卡里「这人靠什么吃饭 + 这话怎么从生计里长出来」的一句；
      最多取前 3 个角色的生计口气，带角色名，拼进 sketch 的 {{tone}}。
    - 旧角色卡没有生计口气时，回退到原来的「脾气钩子」提取，再回退首行前 120 字。
    """
    lines = [ln.strip() for ln in (voices_text or "").splitlines() if ln.strip()]
    if not lines:
        return "（按角色卡自然说话）"
    live: list[str] = []
    for ln in lines:
        m = re.search(r"生计口气\s*[「『\"“]([^」』\"”]+)[」』\"”]", ln)
        if m:
            name = re.split(r"[：:]", ln, maxsplit=1)[0].strip()
            tone = m.group(1).strip()
            live.append(f"{name}：{tone}" if name else tone)
        if len(live) >= 3:
            break
    if live:
        return "；".join(live)[:240]
    for ln in lines:
        m = re.search(r"脾气钩子\s*[「『\"“]([^」』\"”]+)[」』\"”]", ln)
        if m:
            name = re.split(r"[：:]", ln, maxsplit=1)[0].strip()
            hook = m.group(1).strip()
            return f"{name}：{hook}"[:120] if name else hook[:120]
    return lines[0][:120]


def _core_card_from_root(root: Path | None) -> str:
    """首章没有上一章时给核心卡：从书元数据取主角/一句话/开场事件（缺则空）。"""
    if root is None:
        return ""
    p = Path(root) / "outlines" / "00_元数据" / "book.json"
    if not p.is_file():
        return ""
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return ""
    bits: list[str] = []
    if d.get("protagonist"):
        bits.append(f"主角：{d['protagonist']}")
    if d.get("one_line_idea"):
        bits.append(f"一句话：{d['one_line_idea']}")
    seed = d.get("chapter_seed") if isinstance(d.get("chapter_seed"), dict) else {}
    if seed.get("opening_event"):
        bits.append(f"开场事件：{seed['opening_event']}")
    if seed.get("ending_hook"):
        bits.append(f"章末钩子：{seed['ending_hook']}")
    return "\n".join(bits)[:500]


def _prev_tail(root: Path | None, chapter: int, limit: int = PREV_TAIL_LIMIT) -> str:
    """上一章结尾最后 limit 字（只取正文）。"""
    if root is None or chapter <= 1:
        return ""
    p = Path(root) / "chapters" / f"第{chapter - 1:02d}章.md"
    if not p.is_file():
        return ""
    try:
        text = p.read_text(encoding="utf-8-sig").strip()
    except Exception:  # noqa: BLE001
        return ""
    return text[-limit:] if len(text) > limit else text


def prepare_sketch_inputs(
    ctx: dict[str, Any],
    chapter: int,
    *,
    style_name: str = "",
    target_words: int = DEFAULT_TARGET_WORDS,
    root: Path | str | None = None,
    tone: str = "",
) -> dict[str, Any]:
    """把 assemble_context() 结果裁成速写 prompt 的 6 项输入（确定性，不调模型）。"""
    root_p = Path(root) if root else None
    card = _pick(ctx, "章纲卡") or "（无）"
    vol = volume_relevant_text(_pick(ctx, "卷纲"), chapter)
    voices = _pick(ctx, "声纹")
    tone_line = (tone or "").strip() or _tone_from_voices(voices)
    if chapter <= 1:
        core = _core_card_from_root(root_p)
        prev_or_core = "核心卡（首章）：\n" + (core or "（无）")
    else:
        tail = _prev_tail(root_p, chapter)
        if not tail:
            tail = _pick(ctx, "上一章状态") or "（无）"
            if len(tail) > PREV_TAIL_LIMIT:
                tail = tail[-PREV_TAIL_LIMIT:]
        prev_or_core = "上一章结尾：\n" + tail
    return {
        "chapter": str(chapter),
        "volume": vol,
        "chapter_card": card,
        "prev_or_core": prev_or_core,
        "style_name": style_display_name(style_name),
        "target_words": str(int(target_words)),
        "tone": tone_line,
    }


def generate_chapter_sketch(
    ctx: dict[str, Any],
    chapter: int,
    *,
    style_name: str = "",
    target_words: int = DEFAULT_TARGET_WORDS,
    root: Path | str | None = None,
    tone: str = "",
    model: str = "",
    chat_fn: Callable[..., dict] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_tokens: int = 16000,
    timeout: int = 360,
) -> dict[str, Any]:
    """一次 writer 调用写完第 N 章正文；不写盘（调用方决定落哪）。"""
    chat_fn = chat_fn or llm_service._chat
    inputs = prepare_sketch_inputs(
        ctx, chapter, style_name=style_name, target_words=target_words,
        root=root, tone=tone,
    )
    prompt = get_prompt(SKETCH_PROMPT_ID).render(**inputs)
    t0 = time.time()
    r = chat_fn(
        "writer", [{"role": "user", "content": prompt}],
        max_tokens=max_tokens, timeout=timeout, model=model,
        cancel_check=cancel_check,
    )
    elapsed = round(time.time() - t0, 2)
    if r.get("cancelled"):
        return {"ok": False, "cancelled": True, "error": "用户取消", "text": "",
                "calls": 1, "elapsed_s": elapsed, "inputs": inputs}
    if not r.get("ok"):
        return {"ok": False, "error": str(r.get("error") or "速写模型调用失败"), "text": "",
                "calls": 1, "elapsed_s": elapsed, "model": r.get("model"),
                "tier": r.get("tier_used"), "inputs": inputs}
    text = llm_service.strip_code_fence((r.get("text") or "").strip())
    if not text:
        return {"ok": False, "error": "速写返回空文本", "text": "",
                "calls": 1, "elapsed_s": elapsed, "model": r.get("model"),
                "tier": r.get("tier_used"), "inputs": inputs}
    return {
        "ok": True,
        "text": text,
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
        "calls": 1,
        "elapsed_s": elapsed,
        "prompt_id": SKETCH_PROMPT_ID,
        "prompt_version": SKETCH_PROMPT_VERSION,
        "prompt": prompt,
        "inputs": inputs,
    }