# -*- coding: utf-8 -*-
"""阶段AQ：默认出稿模式（轮A配置固化）——AM 三内核 + AK 六类捉虫 + AO 跨场账本 + 温度硬校验。

用户 2026-12-22 拍板 A'：
- 轮A（AMD DeepSeek-V4.1-Flash + AM 三内核 + AK 捉虫 + AO 账本 + temperature=0.8）
  从实验配置固化为**默认出稿配置**；full/minimal/onebrain/am/an 保留为可选实验。
- 温度硬校验是硬要求：从实际请求体读出 request_temperature / temperature_sent 并断言 ==0.8；
  tier 静默回落（WorkBuddy/web_gateway 不传温度、include_temperature=False 等）→ 明确报错、
  拦截出稿（final_text 置空），绝不静默出稿。
- 本模块不写死 key、不写盘；密钥仍由 llm_service / api_client 的既有来源解析。

返回结构在 am_service 结果上追加：
  temperature_expected=0.8, temperature_verified(bool), temperature_actual(list),
  temperature_audit(list), temperature_warning(str), final_debug, final_ledger,
  mental_template_repeat_count, amount_motif_repeat_count。
"""
from __future__ import annotations

import time
from typing import Any, Callable

from server.services import llm_service
from server.services.am_service import generate_with_maliang_loop

PRODUCTION_TEMPERATURE = 0.8
PRODUCTION_MODEL_DEFAULT = "DeepSeek-V4.1-Flash"
PRODUCTION_ROUNDS = 2
PRODUCTION_TARGET_WORDS = 3000

TEMP_VERIFY_FAIL_MSG = "温度硬校验失败：实际请求体未按 0.8 发送 temperature，已拦截出稿"


def resolve_production_model(configured_model: str = "") -> str:
    """默认轮A的出稿模型：优先用户/任务显式配置；空配置且 AMD 启用时取轮A模型。"""
    m = str(configured_model or "").strip()
    if m:
        return m
    if llm_service.amd_enabled():
        return PRODUCTION_MODEL_DEFAULT
    return ""


def _context_parts(ctx: dict[str, Any] | None) -> list[dict[str, Any]]:
    return list((ctx or {}).get("parts") or [])


def inputs_from_context(
    *,
    book_name: str,
    chapter: int,
    instruction: str = "",
    ctx: dict[str, Any] | None = None,
    card_text: str = "",
) -> dict[str, str]:
    """把生成链装配好的上下文折成 AM 三内核需要的 topic/core/tone（确定性，不调模型）。"""
    parts = _context_parts(ctx)
    card = str(card_text or "").strip()
    if not card:
        card = next((str(p.get("text") or "") for p in parts
                     if str(p.get("label") or "").startswith("章纲卡")), "")
    style = next((str(p.get("text") or "") for p in parts
                  if str(p.get("label") or "").startswith("文风")), "")

    card_title = ""
    for line in card.splitlines():
        s = line.strip().strip("#").strip()
        if s:
            card_title = s[:60]
            break
    topic = (instruction or "").strip() or card_title or f"《{book_name}》第{chapter}章"

    chunks: list[str] = []
    if card:
        chunks.append("【章纲卡】\n" + card)
    for p in parts:
        label = str(p.get("label") or "")
        text = str(p.get("text") or "").strip()
        if not text or label.startswith("章纲卡"):
            continue
        if instruction and text.strip() == instruction.strip():
            continue
        chunks.append(f"【{label or '上下文'}】\n{text}")
    core = "\n\n".join(chunks).strip()
    if len(core) > 14000:
        core = core[:14000].rstrip()
    if not core:
        core = (instruction or "").strip() or topic

    tone = ""
    for line in style.splitlines():
        if line.strip():
            tone = line.strip()[:160]
            break
    if not tone:
        tone = "冷、实、带一点自嘲的盘算"
    return {"topic": topic, "core": core, "tone": tone, "card_text": card}


def run_production_chapter(
    topic: Any,
    core: Any,
    tone: Any = "",
    *,
    title: Any = "",
    chapter: int = 1,
    target_words: int = PRODUCTION_TARGET_WORDS,
    rounds: int = PRODUCTION_ROUNDS,
    model: str = "",
    card_text: str = "",
    trace_messages: bool = False,
    cancel_check: Callable[[], bool] | None = None,
    base_chat_fn: Callable[..., dict] | None = None,
    with_debug: bool = True,
    with_ledger: bool = True,
) -> dict[str, Any]:
    """默认轮A出稿：AM 三内核 + AK 六类捉虫 + AO 跨场账本 + temperature=0.8 硬校验。

    base_chat_fn 默认 llm_service._chat；单测可注入假通道模拟静默回落。
    """
    t0 = time.time()
    use_model = resolve_production_model(model)
    base_chat = base_chat_fn or llm_service._chat
    audit: list[dict[str, Any]] = []
    blocked_by_temp = False

    def _prod_chat(role: str, messages: list[dict], **kw: Any) -> dict[str, Any]:
        nonlocal blocked_by_temp
        kw.pop("temperature", None)
        # 显式把 0.8 交给 _chat → api_client.call_once 写进请求 body["temperature"]
        r = base_chat(role, messages, temperature=PRODUCTION_TEMPERATURE, **kw) or {}
        v = llm_service.verify_temperature_result(r, PRODUCTION_TEMPERATURE)
        # 从调用链暴露的「最近一次实际请求体温度」再对一遍（不读配置）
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
            "model": r.get("model") or use_model,
            "temperature_expected": PRODUCTION_TEMPERATURE,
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

    res = generate_with_maliang_loop(
        topic, core, tone, rounds=rounds, model=use_model,
        title=title, chapter=chapter, target_words=target_words,
        chat_fn=_prod_chat, cancel_check=cancel_check, trace_messages=trace_messages,
        with_debug=with_debug, with_ledger=with_ledger,
        ledger_card_text=card_text, ledger_chapter_number=chapter,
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
        "structure": "production",
        "temperature_expected": PRODUCTION_TEMPERATURE,
        "temperature_verified": bool(temperature_verified),
        "temperature_actual": temps,
        "temperature_audit": audit,
        "temperature_warning": warning,
    })

    if res.get("ok") and not temperature_verified:
        # 硬拦截：即使 AM 循环产出了文本，也不允许未证实温度的稿子静默流出
        res["_unverified_final_text"] = str(res.get("final_text") or "")
        res["final_text"] = ""
        res["ok"] = False
        res["blocked"] = True
        res["error"] = warning or TEMP_VERIFY_FAIL_MSG
    elif not res.get("ok"):
        if blocked_by_temp and TEMP_VERIFY_FAIL_MSG not in str(res.get("error") or ""):
            res["error"] = f"{TEMP_VERIFY_FAIL_MSG}（{str(res.get('error') or '')[:200]}）"
        res["final_text"] = ""
        if not res.get("error"):
            res["error"] = warning or "默认轮A出稿失败"

    final_text = str(res.get("final_text") or "")
    if res.get("ok") and final_text:
        # 终稿机检：AK 六类（含 AQ 两类复读）+ AO 跨场账本（只记录，不阻断）
        try:
            from server.services.manuscript_debug_service import run_manuscript_debug
            final_debug = run_manuscript_debug(final_text) or {}
        except Exception as e:  # noqa: BLE001
            final_debug = {"error": str(e)[:200]}
        try:
            from server.services.cross_scene_ledger import run_cross_scene_ledger
            final_ledger = run_cross_scene_ledger(
                final_text, card_text=card_text, chapter_number=chapter,
            ) or {}
        except Exception as e:  # noqa: BLE001
            final_ledger = {"error": str(e)[:200]}
        counts = dict(final_debug.get("counts") or {})
        res["final_debug"] = final_debug
        res["final_ledger"] = final_ledger
        res["mental_template_repeat_count"] = int(counts.get("mental_template_repeat") or 0)
        res["amount_motif_repeat_count"] = int(counts.get("amount_motif_repeat") or 0)
    else:
        res.setdefault("final_debug", {})
        res.setdefault("final_ledger", {})
        res.setdefault("mental_template_repeat_count", 0)
        res.setdefault("amount_motif_repeat_count", 0)

    res["production_wall_s"] = round(time.time() - t0, 2)
    return res


def run_production_from_context(
    *,
    book_name: str,
    chapter: int,
    instruction: str = "",
    ctx: dict[str, Any] | None = None,
    card_text: str = "",
    model: str = "",
    trace_messages: bool = False,
    cancel_check: Callable[[], bool] | None = None,
    base_chat_fn: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    """生成链接线用：从装配上下文折输入后走默认轮A。"""
    inp = inputs_from_context(
        book_name=book_name, chapter=chapter, instruction=instruction,
        ctx=ctx, card_text=card_text,
    )
    return run_production_chapter(
        inp["topic"], inp["core"], inp["tone"],
        title=book_name, chapter=chapter,
        model=model, card_text=inp["card_text"],
        trace_messages=trace_messages, cancel_check=cancel_check,
        base_chat_fn=base_chat_fn,
    )