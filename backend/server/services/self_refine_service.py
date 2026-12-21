"""阶段W：无状态 API 上的“会话级 self-refine”（用多轮 messages 模拟豆包会话返工）。

背景（用户 2026-12-20 点破）：豆包会话是“写出→看自己写的→继续返工”的多轮上下文；
产品走的是单次 API 调用，调用一次返回一次，模型看不见自己刚写了什么。
本服务把“看自己上一稿 → 自审列问题 → 整章重写 → 按机检问题再修”固化成代码闭环：
每轮 messages 里都把上一轮 assistant 的**真实输出**放回去。

边界：
- 可选实验通道，**默认不接入**一键开书 / 下一章（与 scene_sim 双轨并存）；
- **不写盘、不覆盖正式章**（T1：写不写由调用方决定）；
- prompt 走注册制：chapter_self_draft（初写）/ chapter_self_review（自审指令 + issues 修）；
- 不给写手加新的数字阈值：交付硬线复用 style_library.WRITER_LIMITS（单一来源）。
"""
from __future__ import annotations

import copy
import hashlib
import re
import time
from pathlib import Path
from typing import Any, Callable

from server.prompting.registry import get_prompt
from server.services import llm_service

DRAFT_PROMPT_ID = "chapter_self_draft"
REVIEW_PROMPT_ID = "chapter_self_review"
UNIFY_PROMPT_ID = "chapter_unify"  # 阶段AJ：C1 读感统稿 prompt（只给读感任务，不堆机检禁令）
DEFAULT_TARGET_WORDS = 2500
CONTEXT_MAX_CHARS = 30000
CONTEXT_PER_PART_CHARS = 3500
# 初写 prompt 里「章纲卡 / 声纹 / 文风指纹」已单独成块，不进 context 摘要，避免重复喂
_CONTEXT_EXCLUDE_KEYS = ("章纲卡", "出场人物声纹", "文风指纹")

_BODY_MARK_RE = re.compile(r"【\s*正\s*文\s*】")


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _han(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def _pick(ctx: dict[str, Any], key: str) -> str:
    """从 assemble_context() 的 parts 里按 label 子串取正文（与 scene_sim / sketch 同口径）。"""
    for p in (ctx or {}).get("parts") or []:
        if key in str(p.get("label") or "") and str(p.get("text") or "").strip():
            return str(p["text"])
    return ""


def _digest_context(ctx: dict[str, Any], exclude_keys: tuple[str, ...] = _CONTEXT_EXCLUDE_KEYS,
                    max_total: int = CONTEXT_MAX_CHARS,
                    per_part: int = CONTEXT_PER_PART_CHARS) -> tuple[str, list[str]]:
    """把装配上下文里除章纲卡/声纹/文风以外的各块拼成带标签的摘要（确定性，不调模型）。"""
    blocks: list[str] = []
    used: list[str] = []
    budget = max(0, int(max_total))
    for p in (ctx or {}).get("parts") or []:
        label = str(p.get("label") or "").strip()
        text = str(p.get("text") or "").strip()
        if not label or not text:
            continue
        if any(k in label for k in exclude_keys):
            continue
        if budget <= 0:
            break
        body = text[: min(per_part, budget)]
        block = f"【{label}】\n{body}"
        blocks.append(block)
        used.append(label)
        budget -= len(block)
    return ("\n\n".join(blocks) if blocks else "（无）"), used


def writer_limits_text() -> str:
    """交付硬线 4 条：直接复用写手现有口径（单一来源，不新增数字阈值）。"""
    try:
        from server.prompting.style_library import _render_quant

        return "\n".join(_render_quant()).strip()
    except Exception:  # noqa: BLE001
        return "（交付硬线不可用）"


def word_target_text() -> str:
    """返回章节目标字数描述文本（取写作上下限）。"""
    try:
        from server.prompting.style_library import WRITER_LIMITS

        lo, hi = WRITER_LIMITS["chapter_words"]
        return f"{lo}–{hi} 个汉字"
    except Exception:  # noqa: BLE001
        return f"约 {DEFAULT_TARGET_WORDS} 个汉字"


def style_display_name(style_value: str) -> str:
    """返回风格值对应的中文显示名。"""
    from server.services.chapter_sketch_service import style_display_name as _sdn

    return _sdn(style_value)


def tone_from_voices(voices_text: str) -> str:
    """从声纹文本提取人物口气提示（优先生计口气）。"""
    from server.services.chapter_sketch_service import _tone_from_voices

    return _tone_from_voices(voices_text)


def _numbers_text(text: str, book_dir: Path | str | None = None) -> str:
    """代码算的该稿实测数字（事实清单，不给判定词、不给写手阈值）。"""
    lines: list[str] = []
    try:
        from server.services.llm.measure import measure_style

        m = measure_style(text)
        lines.append(
            f"- 全章汉字：{m['han']}；段数：{m['paragraphs']}；段长中位：{m['para_median']} 字；"
            f"最长段：{m['para_longest']} 字；感叹号：{m['exclamation']} 个"
        )
        lines.append(
            f"- 对白汉字：{m['dialogue_han']} 字（占 {m['dialogue_ratio']}%）；对白句数：{m['dialogue_lines']}"
        )
    except Exception as e:  # noqa: BLE001
        lines.append(f"- 文风实测不可用：{e}")
    try:
        from server.prompting.style_library import count_cliche_hits

        counts, total = count_cliche_hits(text)
        detail = "、".join(f"{k}×{v}" for k, v in counts.items()) or "无"
        lines.append(f"- 口癖贴片命中：{total} 次（{detail}）")
    except Exception:  # noqa: BLE001
        pass
    if book_dir is not None:
        try:
            from server.services import narrative_quality_service as nq

            r = nq.run_catchphrase_quota_check(text, book_dir)
            cp = r.get("catchphrase_counts") or {}
            sr = r.get("self_ref_counts") or {}
            if cp:
                lines.append("- 口头禅出现次数：" + "；".join(f"{k} {v} 次" for k, v in cp.items()))
            if sr:
                lines.append("- 自称出现次数：" + "；".join(f"{k} {v} 次" for k, v in sr.items()))
            rw = r.get("repeat_words") or []
            if rw:
                lines.append("- 2–3 字词复读（≥8 次）：" + "、".join(f"{x['word']}×{x['count']}" for x in rw[:5]))
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(lines) or "（实测数字不可用）"


_LEVEL_RANK = {"P0": 0, "P1": 1, "P2": 2}


def _issue_sort_key(it: Any) -> tuple[int, int]:
    """机检 issues 排序键：级别优先；同级里「口癖贴片」类问题排最前。

    阶段Y2 实测：gate 一次能报三十多条 P2，alive 的「生机感·口癖贴片过密」
    排在二十名开外，format_issues 截到 24 条时被丢，模型根本看不到这条告警。
    """
    if not isinstance(it, dict):
        return (3, 1)
    lv = str(it.get("level") or "P2").upper()
    if lv not in _LEVEL_RANK:
        lv = "P2"
    text = f"{it.get('kind') or ''}{it.get('detail') or ''}"
    return (_LEVEL_RANK[lv], 0 if "口癖贴片" in text else 1)


def format_issues(issues: Any) -> str:
    """把机检/质检 issues（dict 列表或字符串列表）排成给自审看的清单。"""
    if not issues:
        return "（无）"
    if isinstance(issues, str):
        return issues.strip() or "（无）"
    ordered = sorted(list(issues), key=_issue_sort_key)
    lines: list[str] = []
    for i, it in enumerate(ordered[:24], 1):
        if isinstance(it, str):
            lines.append(f"{i}. {it.strip()[:240]}")
            continue
        if not isinstance(it, dict):
            continue
        lv = str(it.get("level") or "P2").upper()
        kind = str(it.get("kind") or it.get("type") or "问题").strip()
        detail = str(it.get("detail") or it.get("why") or "").strip()
        hint = str(it.get("hint") or it.get("fix") or "").strip()
        line = f"{i}. [{lv}] {kind}：{detail[:220]}"
        if hint:
            line += f"（改法：{hint[:120]}）"
        lines.append(line)
    return "\n".join(lines) or "（无）"


def split_review_output(raw: str) -> tuple[str, str, bool]:
    """拆「【自审清单】…【正文】…」：返回 (自审清单, 正文, 是否成功拆开)。"""
    text = (raw or "").strip()
    if not text:
        return "", "", False
    m = _BODY_MARK_RE.search(text)
    if m:
        notes = text[: m.start()].strip()
        body = text[m.end():].strip()
        # 去掉【正文】同一行/下一行可能带的 ==== / #### 分隔装饰
        body = re.sub(r"^[ \t=#*_\-]{0,24}[ \t]*(\n|$)", "", body, count=1).strip()
        if body:
            return notes, body, True
    return "", text, False


def prepare_self_draft_inputs(ctx: dict[str, Any], chapter: int, *, style_name: str = "",
                              target_words: int = DEFAULT_TARGET_WORDS, tone: str = "",
                              book_dir: Path | str | None = None) -> dict[str, Any]:
    """把 assemble_context() 结果裁成 chapter_self_draft 的输入（确定性，不调模型）。"""
    _ = book_dir  # 预留：与 generate 共用签名
    card = _pick(ctx, "章纲卡") or "（无）"
    voices = _pick(ctx, "出场人物声纹") or _pick(ctx, "声纹") or "（无）"
    context, used = _digest_context(ctx)
    tone_line = (tone or "").strip() or tone_from_voices(voices)
    inputs = {
        "chapter": str(chapter),
        "chapter_card": card,
        "context": context,
        "voices": voices,
        "style_name": style_display_name(style_name),
        "tone": tone_line,
        "numbers": writer_limits_text(),
        "target_words": str(int(target_words)),
    }
    return {"inputs": inputs, "context_labels": used}


def _result_fail(err: str, *, cancelled: bool = False, drafts: list | None = None,
                 calls: list | None = None, elapsed: float = 0.0,
                 review_prompt_id: str = REVIEW_PROMPT_ID) -> dict[str, Any]:
    return {
        "ok": False, "cancelled": bool(cancelled), "error": err,
        "initial_draft": "", "final_text": "",
        "drafts": drafts or [], "calls": calls or [],
        "refine_rounds": len([c for c in (calls or []) if c.get("ok")]),
        "total_elapsed_s": round(elapsed, 2), "model": "",
        "written_to_disk": False,
        "prompt_ids": {"draft": DRAFT_PROMPT_ID, "review": review_prompt_id},
    }


def refine_chapter(
    draft: str,
    ctx: dict[str, Any],
    gate_issues: Any = None,
    model: str = "",
    rounds: int = 2,
    *,
    chapter: int = 1,
    style_name: str = "",
    target_words: int = DEFAULT_TARGET_WORDS,
    tone: str = "",
    must_not_say: Any = None,
    book_dir: Path | str | None = None,
    gate_fn: Callable[[str], Any] | None = None,
    chat_fn: Callable[..., dict] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_tokens: int = 16000,
    timeout: int = 360,
    trace_messages: bool = False,
    review_prompt_id: str = REVIEW_PROMPT_ID,
) -> dict[str, Any]:
    """无状态 API 上的会话级 self-refine：初写 →（自审列问题 + 整章重写）→（按 issues 再整章重写）。

    参数：
    - draft：已有初稿（如 scene_sim 的产物）。非空时跳过第 1 轮初写，直接把它当 assistant 上一稿；
             为空则用 chapter_self_draft 先写一稿（第 1 轮）。
    - ctx：assemble_context() 的返回（parts: [{label, text}]）。
    - gate_issues：机检/质检 issues 清单（dict/str 列表）。用于第 3 轮（rounds>=2 时）。
    - gate_fn：可选 callable(draft_text) -> issues；给了它就在每次 issues 修之前对**当前稿**现算。
    - rounds：refine 轮数（1＝只自审重写；2＝自审重写 + issues 修）。
    - must_not_say：必须扣留项（list/str），缺省「（无）」。
    - 不写盘、不覆盖正式章；返回每稿文本 / 每轮耗时 / model / refine_rounds / sha256。
    """
    t_all = time.time()
    chat_fn = chat_fn or llm_service._chat
    rounds = max(1, min(4, int(rounds or 1)))

    if cancel_check is not None and cancel_check():
        return _result_fail("用户取消", cancelled=True, review_prompt_id=review_prompt_id)

    prep = prepare_self_draft_inputs(
        ctx, chapter, style_name=style_name, target_words=target_words, tone=tone, book_dir=book_dir,
    )
    inputs = prep["inputs"]
    initial_prompt = get_prompt(DRAFT_PROMPT_ID).render(**inputs)

    card = inputs["chapter_card"]
    wt = word_target_text()
    if isinstance(must_not_say, (list, tuple)):
        mns_text = "；".join(str(x).strip() for x in must_not_say if str(x).strip()) or "（无）"
    else:
        mns_text = str(must_not_say or "").strip() or "（无）"

    drafts: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []

    history: list[dict[str, str]] = [{"role": "user", "content": initial_prompt}]
    cur = (draft or "").strip()
    cur_raw = ""            # assistant 消息里放的“上一轮真实输出”
    assistant_source = ""

    def _call(messages: list[dict[str, str]], stage: str, rnd: int) -> dict[str, Any]:
        t0 = time.time()
        r = chat_fn("writer", messages, max_tokens=max_tokens, timeout=timeout, model=model,
                    cancel_check=cancel_check) or {}
        el = round(time.time() - t0, 2)
        return {"r": r, "elapsed_s": el, "stage": stage, "round": rnd}

    # ---------- 第 1 轮：初写（若已有 draft 则跳过） ----------
    if cur:
        drafts.append({"round": 0, "stage": "provided_draft", "text": cur, "han": _han(cur),
                       "chars": len(cur), "sha256": _sha(cur), "elapsed_s": 0.0,
                       "model": "", "skipped_llm": True, "review_notes": ""})
        cur_raw = cur
        assistant_source = "provided_draft"
        calls.append({"round": 0, "stage": "initial_skipped", "ok": True, "elapsed_s": 0.0,
                      "messages_roles": ["user"], "assistant_echo_equals_prev": None,
                      "note": "已有 draft，跳过初写调用"})
        history.append({"role": "assistant", "content": cur_raw})
    else:
        c = _call([{"role": "user", "content": initial_prompt}], "initial", 1)
        r = c["r"]
        if r.get("cancelled"):
            return _result_fail("用户取消（初写）", cancelled=True, drafts=drafts, calls=calls,
                                elapsed=time.time() - t_all, review_prompt_id=review_prompt_id)
        if not r.get("ok"):
            return _result_fail(f"初写模型调用失败：{r.get('error') or '未知错误'}", drafts=drafts,
                                calls=[{"round": 1, "stage": "initial", "ok": False,
                                        "elapsed_s": c["elapsed_s"], "error": str(r.get("error") or "")[:300]}],
                                elapsed=time.time() - t_all, review_prompt_id=review_prompt_id)
        text = llm_service.strip_code_fence((r.get("text") or "").strip())
        calls.append({"round": 1, "stage": "initial", "ok": True, "elapsed_s": c["elapsed_s"],
                      "messages_roles": ["user"], "assistant_echo_equals_prev": None,
                      "model": r.get("model"), "tier": r.get("tier_used"),
                      "han": _han(text), "chars": len(text), "sha256": _sha(text),
                      "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens")})
        if not text:
            return _result_fail("初写返回空文本", drafts=drafts, calls=calls, elapsed=time.time() - t_all,
                                review_prompt_id=review_prompt_id)
        cur, cur_raw, assistant_source = text, text, "llm_initial"
        drafts.append({"round": 1, "stage": "initial", "text": text, "han": _han(text), "chars": len(text),
                       "sha256": _sha(text), "elapsed_s": c["elapsed_s"], "model": r.get("model"),
                       "skipped_llm": False, "review_notes": ""})
        history.append({"role": "assistant", "content": cur_raw})

    # ---------- 第 2..1+rounds 轮：自审重写 / issues 修（每轮 messages 含上轮 assistant 真实输出） ----------
    for rnd in range(1, rounds + 1):
        if cancel_check is not None and cancel_check():
            break
        if rnd == 1:
            issues_used: Any = None
            stage = "self_review"
        else:
            if callable(gate_fn):
                try:
                    issues_used = gate_fn(cur)
                except Exception as e:  # noqa: BLE001
                    issues_used = [{"level": "P2", "kind": "机检不可用", "detail": f"{type(e).__name__}: {e}"}]
            else:
                issues_used = gate_issues
            stage = "issues_fix"
            if not issues_used:
                calls.append({"round": rnd + 1, "stage": stage, "ok": True, "skipped": True,
                              "note": "无 issues，跳过 issues 修"})
                break

        review_asset = get_prompt(review_prompt_id)
        if review_prompt_id == REVIEW_PROMPT_ID:
            review_prompt = review_asset.render(
                draft=cur,
                issues=format_issues(issues_used),
                must_not_say=mns_text,
                numbers=_numbers_text(cur, book_dir),
                chapter_card=card,
                word_target=wt,
            )
        else:
            # 自定义 review prompt（如阶段AJ chapter_unify）：按声明 vars 渲染；
            # 统稿不喂机检 issues / 数字阈值，assistant 上一稿由 messages 历史带入。
            extra_vars = {
                "draft": cur, "issues": format_issues(issues_used), "must_not_say": mns_text,
                "numbers": _numbers_text(cur, book_dir), "chapter_card": card, "word_target": wt,
            }
            review_prompt = review_asset.render(**{k: extra_vars[k] for k in review_asset.vars if k in extra_vars})
        messages = history + [{"role": "user", "content": review_prompt}]
        # 证据：发出去的 messages 里，上一条 assistant 必须是上一轮真实输出（不伪造）
        assistant_msgs = [mm for mm in messages if mm.get("role") == "assistant"]
        echo_ok = bool(assistant_msgs) and assistant_msgs[-1]["content"] == cur_raw
        if trace_messages:
            trace.append({"round": rnd + 1, "stage": stage, "messages": copy.deepcopy(messages)})

        c = _call(messages, stage, rnd + 1)
        r = c["r"]
        if r.get("cancelled"):
            return _result_fail("用户取消（自审重写）", cancelled=True, drafts=drafts, calls=calls,
                                elapsed=time.time() - t_all, review_prompt_id=review_prompt_id)
        if not r.get("ok"):
            out = _result_fail(f"自审模型调用失败：{r.get('error') or '未知错误'}", drafts=drafts,
                               elapsed=time.time() - t_all, review_prompt_id=review_prompt_id)
            out["calls"] = calls + [{"round": rnd + 1, "stage": stage, "ok": False,
                                     "elapsed_s": c["elapsed_s"], "assistant_echo_equals_prev": echo_ok,
                                     "error": str(r.get("error") or "")[:300]}]
            out["final_text"] = cur
            out["ok"] = True  # 保留已有稿，交调用方决定
            out["error"] = ""
            out["partial_error"] = f"第 {rnd + 1} 轮（{stage}）失败：{r.get('error') or '未知错误'}，保留上一稿"
            return out

        raw = llm_service.strip_code_fence((r.get("text") or "").strip())
        notes, body, split_ok = split_review_output(raw)
        if not body:
            body = raw  # 没拆出正文标记时整段当正文（记录 split_ok=False）
        calls.append({
            "round": rnd + 1, "stage": stage, "ok": True, "elapsed_s": c["elapsed_s"],
            "messages_roles": [mm["role"] for mm in messages],
            "assistant_echo_equals_prev": echo_ok,
            "assistant_source": assistant_source,
            "assistant_sha256": _sha(cur_raw),
            "model": r.get("model"), "tier": r.get("tier_used"),
            "raw_chars": len(raw), "raw_sha256": _sha(raw),
            "han": _han(body), "chars": len(body), "sha256": _sha(body),
            "split_ok": split_ok, "review_notes": notes[:600],
            "review_prompt_id": review_prompt_id,
            "issues_fed": format_issues(issues_used)[:1200] if issues_used else "",
            "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens"),
        })
        if not body:
            break
        drafts.append({"round": rnd + 1, "stage": stage, "text": body, "han": _han(body), "chars": len(body),
                       "sha256": _sha(body), "elapsed_s": c["elapsed_s"], "model": r.get("model"),
                       "skipped_llm": False, "review_notes": notes[:1200], "raw_sha256": _sha(raw),
                       "split_ok": split_ok})
        cur, cur_raw, assistant_source = body, raw, f"llm_{stage}"
        # 对话历史 = 本轮实际发出的 messages + 本轮真实输出（下一轮原样带回去）
        history = messages + [{"role": "assistant", "content": cur_raw}]

    done_calls = [c for c in calls if c.get("ok") and not c.get("skipped") and c.get("stage") not in
                  ("initial_skipped",)]
    return {
        "ok": True, "cancelled": False, "error": "",
        "initial_draft": drafts[0]["text"] if drafts else "",
        "final_text": cur,
        "final_han": _han(cur), "final_sha256": _sha(cur),
        "drafts": drafts,
        "calls": calls,
        "refine_rounds": len([c for c in done_calls if c.get("stage") in ("self_review", "issues_fix")]),
        "total_elapsed_s": round(time.time() - t_all, 2),
        "model": next((c.get("model") for c in reversed(calls) if c.get("model")), ""),
        "written_to_disk": False,
        "prompt_ids": {"draft": DRAFT_PROMPT_ID, "review": review_prompt_id},
        "inputs_summary": {"chapter_card_chars": len(card), "context_chars": len(inputs["context"]),
                           "context_labels": prep["context_labels"], "target_words": int(target_words),
                           "tone": inputs["tone"][:120]},
        "messages_trace": trace if trace_messages else None,
    }