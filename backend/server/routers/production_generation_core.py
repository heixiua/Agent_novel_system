"""production 的生成核心：task step / worker runner / 异步生成实体。

从 production.py 拆出（2026-12-14 安全重构）。路由仍在 production.py，
这里只保留“后台生成”这一条链，避免单文件继续膨胀。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.models import Book, Chapter
from lib.path_safety import safe_join
from server.routers.production_context import LEAN_BUDGET, assemble_context, assemble_lean
from server.routers.production_assembly import (
    DEFAULT_BUDGET,
    _diff_canon,
    _snapshot_canon,
)

async def _set_step(
    session: AsyncSession,
    task_id: str,
    step: str,
    progress: int,
    checkpoint: dict,
    event: str = "",
) -> None:
    """写 task 的 step 级 checkpoint（崩溃可续跑）。"""
    from lib.models import Task, TaskEvent

    t = (await session.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
    if t is None:
        return
    t.step = step
    t.progress = progress
    t.checkpoint = json.dumps(checkpoint, ensure_ascii=False)
    if event:
        session.add(TaskEvent(task_id=task_id, message=event))
    await session.commit()


def _register_worker_runners() -> None:
    """把生成任务注册到后台 worker（豆包审查 B-P0：真消费端）。"""
    from server.services import book_bootstrap_service, task_worker

    def _run_generate(payload: dict, hooks) -> dict:
        """后台线程里执行的生成任务：装配 → 生成 → 落盘草稿 → 质检。"""
        import asyncio

        return asyncio.run(_async_generate(payload, hooks))

    def _run_bootstrap(payload: dict, hooks) -> dict:
        """后台线程里执行的一键开书：开书材料 → 第 1 章 → 质检/采纳。"""
        import asyncio

        return asyncio.run(book_bootstrap_service.run(payload, hooks))

    task_worker.register("generate_chapter", _run_generate)
    task_worker.register("book_bootstrap", _run_bootstrap)


def ensure_generation_worker() -> None:
    """给书库等路由用：确保 worker 和两类 runner 都已注册/启动。"""
    from server.services import task_worker

    _register_runners_once()
    task_worker.start_worker()


async def _async_generate(payload: dict, hooks) -> dict:
    """异步生成实体（在 worker 线程的独立事件循环里跑）。"""
    from lib.db import get_session_factory
    from lib.models import Book, User
    from server.services import idempotency_service as idem
    from server.services import llm_service
    from server.prompting.style_library import QUANT as _STYLE_Q

    # 单章字数上限：唯一真源是 style_library.QUANT（T7），这里只读不改。
    # 2026-12-11 修 bug2：修复/扩写轮原先没有上限，越修越长（2359→2899→4007）仍被采纳。
    WORD_LO = int(_STYLE_Q["chapter_words_lo"])
    WORD_HI = int(_STYLE_Q["chapter_words_hi"])

    book_id = payload.get("book_id") or ""
    number = int(payload.get("chapter") or 1)
    instruction = payload.get("instruction") or ""
    idem_key = payload.get("idem_key") or ""
    user_id = payload.get("user_id") or ""
    auto_apply = bool(payload.get("auto_apply"))
    expand_short = bool(payload.get("expand_short"))
    # 阶段AS：结构模式（默认 onebrain 单脑直出；显式 production/full/minimal 才走旧链路）。
    from server.services.structure_mode import is_minimal, is_onebrain, is_production, normalize_structure

    structure = normalize_structure(payload.get("structure"))
    auto_card = bool(payload.get("auto_card"))
    lean_context = bool(payload.get("lean_context"))  # 阶段18：默认关，True 才走分层投喂
    polish = bool(payload.get("polish"))  # 阶段24：B 方案章后精修 pass，默认关
    # 阶段AJ：C1 读感统稿开关（默认开；关闭时不调统稿、不写审计文件，链路与旧版逐字一致）
    from lib.config import settings as _settings
    unify_enabled = bool(getattr(_settings, "chapter_unify_enabled", True))
    unify_info: dict = {"requested": False, "ok": False, "applied": False, "model": "",
                        "prompt_id": "", "prompt_version": "", "error": ""}
    try:
        repair_rounds = max(0, min(3, int(payload.get("repair_rounds") or 0)))
    except Exception:
        repair_rounds = 0

    factory = get_session_factory()
    async with factory() as session:
        book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
        if book is None:
            return {"_failed": True, "error": "小说不存在"}
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None:
            return {"_failed": True, "error": "用户不存在"}

        llm_service.set_user_context(user.id)
        llm_service.set_book_context(book_id)
        # P1-04：清洁机没有凭证时，任务里也先给可操作的提示，不产生“全部档位失败”的红记录
        ready = await llm_service.generation_readiness(user.id, "writer")
        if not ready.get("ready"):
            return {"_failed": True, "code": "NO_MODEL", "error": ready.get("hint")}
        root = Path(book.content_root)

        def _cancel(note: str = "用户取消") -> dict:
            return {"_failed": True, "error": note}

        draft_path = None

        def _cancel_and_cleanup(note: str) -> dict:
            """取消：删掉本次已落的草稿，不留孤儿文件。"""
            nonlocal draft_path
            if draft_path is not None:
                try:
                    draft_path.unlink()
                except Exception:
                    pass
                draft_path = None
            return _cancel(note)

        if hooks.cancelled():
            return _cancel()

        resume_from = str(payload.get("_resume_from_pause") or "")
        pause_at = [str(x) for x in (payload.get("pause_at") or [])]
        if resume_from == "check":
            # 阶段E：作者确认停点后从 check 续跑 —— 不重新生成，直接载入暂停时落盘的草稿
            rel = str(payload.get("_resume_draft") or "")
            resume_path = safe_join(root, rel) if rel else None
            if resume_path is None or not resume_path.is_file():
                return {"_failed": True, "error": f"续跑失败：找不到暂停时保存的草稿 {rel or '（空路径）'}"}
            try:
                dpayload = json.loads(resume_path.read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                return {"_failed": True, "error": f"续跑失败：暂停草稿读取异常 {e}"}
            text = str(dpayload.get("text") or "")
            if not text.strip():
                return {"_failed": True, "error": "续跑失败：暂停草稿正文为空"}
            draft_path = resume_path
            words = llm_service.word_count(text)
            instruction = str(dpayload.get("instruction") or instruction or "")
            expand_history = dpayload.get("expand_history") or []
            expand_target = 2200
            auto_card_info: dict = {"generated": False}
            polish_info = dpayload.get("polish") or {"requested": False, "ok": False, "applied": False, "model": ""}
            unify_info = dpayload.get("unify") or unify_info
            onebrain_info = dpayload.get("onebrain") or None
            production_info = dpayload.get("production") or None
            if lean_context:
                ctx = await assemble_lean(book_id, number, LEAN_BUDGET, user, session)
            else:
                ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
            gen = {"model": dpayload.get("model"), "tier": dpayload.get("tier"),
                   "degraded": dpayload.get("degraded"), "scene_sim": dpayload.get("scene_sim")}
            writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
            qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
            hooks.progress("check", 84, f"作者已确认，从 check 接着跑（草稿 {rel}，{words} 字）")
        else:
            # 1A：一键下一章缺章纲卡时，先在 worker 里补卡并落盘。
            # 不覆盖已有卡；卡的结构校验/读回都在 chapter_card_service 内。
            auto_card_info: dict = {"generated": False}
            if auto_card:
                from server.services.chapter_card_service import ensure_chapter_card

                auto_card_info = await ensure_chapter_card(book, number, instruction, hooks, structure=structure)
                if not auto_card_info.get("ok"):
                    if auto_card_info.get("cancelled") or hooks.cancelled():
                        return _cancel("用户取消（自动章纲卡）")
                    return {
                        "_failed": True,
                        "error": str(auto_card_info.get("error") or "自动生成章纲卡失败"),
                        "auto_card": auto_card_info,
                    }
                if auto_card_info.get("generated"):
                    hooks.checkpoint({
                        "chapter": number,
                        "auto_card": auto_card_info,
                    })

            hooks.progress("plan", 10, "装配上下文…")
            if lean_context:
                ctx = await assemble_lean(book_id, number, LEAN_BUDGET, user, session)
            else:
                ctx = await assemble_context(book_id, number, DEFAULT_BUDGET, user, session)
            hooks.checkpoint({"chapter": number, "context_bytes": ctx["total_bytes"],
                              "context_missing": ctx["missing"],
                              "lean_context": lean_context})
            hooks.progress("plan", 25, f"装配完成：{ctx['total_bytes']}B，缺 {len(ctx['missing'])} 项")

            # 空上下文拦截：没指令、也没装配到任何正文/章纲，模型只会回一段「你什么都没给我」，
            # 既烧 token 又产出一份看着像草稿的垃圾。这里直接报可操作的错，不调模型。
            meaningful = sum(len(str(p.get("text") or "").strip()) for p in ctx.get("parts", []))
            if not instruction.strip() and meaningful < 100:
                return {
                    "_failed": True,
                    "error": "本章没有可写的输入：既没有章纲卡/设定/上文，也没有给指令。"
                             "先在生成框里写一句「这一章要写什么」，或先补章纲卡。",
                }

            if hooks.cancelled():
                return _cancel()

            production_info: dict | None = None
            onebrain_info: dict | None = None
            if is_onebrain(structure):
                # 阶段AS A'' 默认单脑直出：一次调用、无返工；温度 0.8 硬校验；AK/AO 只记 P2 提示
                writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
                qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
                from server.services import onebrain_service as obs

                card_text = next((p["text"] for p in ctx.get("parts", [])
                                  if str(p.get("label") or "").startswith("章纲卡")), "")
                hooks.progress("draft", 40, "默认单脑直出：一次成稿（温度 0.8 硬校验）…")
                _canon_before = _snapshot_canon(root)
                ob = obs.run_onebrain_from_context(
                    book_name=book.name, chapter=number, instruction=instruction,
                    ctx=ctx, card_text=card_text, book_root=root,
                    model=obs.resolve_onebrain_model(writer_model),
                    trace_messages=True, cancel_check=hooks.cancelled,
                )
                if ob.get("cancelled") or hooks.cancelled():
                    return _cancel("用户取消（默认单脑直出中）")
                if not ob.get("ok"):
                    return {
                        "_failed": True,
                        "error": str(ob.get("error") or "默认单脑出稿失败"),
                        "temperature_verified": bool(ob.get("temperature_verified")),
                        "temperature_expected": ob.get("temperature_expected"),
                        "temperature_actual": ob.get("temperature_actual") or [],
                        "temperature_warning": ob.get("temperature_warning") or "",
                        "temperature_audit": ob.get("temperature_audit") or [],
                    }
                text = str(ob.get("final_text") or "")
                if not text.strip():
                    return {"_failed": True, "error": "默认单脑出稿返回空文本"}
                _canon_changed = _diff_canon(_canon_before, _snapshot_canon(root))
                if _canon_changed:
                    hooks.progress("draft", 42,
                                   f"⚠ 生成期间 canon 被改动 {len(_canon_changed)} 处（已记录，未回滚）")
                onebrain_info = {
                    "structure": "onebrain",
                    "mode": ob.get("mode") or "单脑一次成稿+AK六类/AO账本仅P2提示+temperature0.8硬校验",
                    "temperature_expected": ob.get("temperature_expected"),
                    "temperature_verified": bool(ob.get("temperature_verified")),
                    "temperature_actual": ob.get("temperature_actual") or [],
                    "temperature_audit": ob.get("temperature_audit") or [],
                    "temperature_warning": ob.get("temperature_warning") or "",
                    "calls_count": ob.get("calls_count"),
                    "prompt_id": ob.get("prompt_id"),
                    "prompt_version": ob.get("prompt_version"),
                    "p2_hint_count": ob.get("p2_hint_count") or 0,
                    "p2_hints": ob.get("p2_hints") or [],
                    "final_debug_counts": (ob.get("final_debug") or {}).get("counts"),
                    "final_ledger_counts": (ob.get("final_ledger") or {}).get("counts"),
                    "cross_chapter_stats": ob.get("cross_chapter_stats") or {},
                    "cross_chapter_repeat_count": len(ob.get("cross_chapter_issues") or []),
                    "mental_template_repeat_count": ob.get("mental_template_repeat_count") or 0,
                    "amount_motif_repeat_count": ob.get("amount_motif_repeat_count") or 0,
                    "total_elapsed_s": ob.get("total_elapsed_s"),
                }
                gen = {
                    "ok": True, "text": text, "model": ob.get("model") or writer_model,
                    "tier": ob.get("tier") or "", "degraded": False,
                    "scene_sim": None, "onebrain": onebrain_info,
                }
            elif is_production(structure):
                # 阶段AQ轮A（可选实验）：AM 三内核 + AK 六类捉虫 + AO 跨场账本 + temperature=0.8 硬校验
                writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
                qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
                from server.services import production_mode_service as pms

                card_text = next((p["text"] for p in ctx.get("parts", [])
                                  if str(p.get("label") or "").startswith("章纲卡")), "")
                hooks.progress("draft", 40, "默认轮A生成中：5 拍章纲 → 成稿 → 定向返工（温度 0.8 硬校验）…")
                _canon_before = _snapshot_canon(root)
                prod = pms.run_production_from_context(
                    book_name=book.name, chapter=number, instruction=instruction,
                    ctx=ctx, card_text=card_text,
                    model=pms.resolve_production_model(writer_model),
                    trace_messages=True, cancel_check=hooks.cancelled,
                )
                if prod.get("cancelled") or hooks.cancelled():
                    return _cancel("用户取消（默认轮A生成中）")
                if not prod.get("ok"):
                    return {
                        "_failed": True,
                        "error": str(prod.get("error") or "默认轮A出稿失败"),
                        "temperature_verified": bool(prod.get("temperature_verified")),
                        "temperature_expected": prod.get("temperature_expected"),
                        "temperature_actual": prod.get("temperature_actual") or [],
                        "temperature_warning": prod.get("temperature_warning") or "",
                        "temperature_audit": prod.get("temperature_audit") or [],
                    }
                text = str(prod.get("final_text") or "")
                if not text.strip():
                    return {"_failed": True, "error": "默认轮A出稿返回空文本"}
                _canon_changed = _diff_canon(_canon_before, _snapshot_canon(root))
                if _canon_changed:
                    hooks.progress("draft", 42,
                                   f"⚠ 生成期间 canon 被改动 {len(_canon_changed)} 处（已记录，未回滚）")
                production_info = {
                    "structure": "production",
                    "mode": "AM三内核+AK六类捉虫+AO跨场账本+temperature0.8",
                    "temperature_expected": prod.get("temperature_expected"),
                    "temperature_verified": bool(prod.get("temperature_verified")),
                    "temperature_actual": prod.get("temperature_actual") or [],
                    "temperature_audit": prod.get("temperature_audit") or [],
                    "temperature_warning": prod.get("temperature_warning") or "",
                    "calls_count": prod.get("calls_count"),
                    "echo_all_ok": prod.get("echo_all_ok"),
                    "debug_rounds": prod.get("debug_rounds") or [],
                    "debug_total_issues": prod.get("debug_total_issues"),
                    "ledger_rounds": prod.get("ledger_rounds") or [],
                    "ledger_total_issues": prod.get("ledger_total_issues"),
                    "mental_template_repeat_count": prod.get("mental_template_repeat_count"),
                    "amount_motif_repeat_count": prod.get("amount_motif_repeat_count"),
                    "final_debug_counts": (prod.get("final_debug") or {}).get("counts"),
                    "final_ledger_counts": (prod.get("final_ledger") or {}).get("counts"),
                    "total_elapsed_s": prod.get("total_elapsed_s"),
                }
                gen = {
                    "ok": True, "text": text, "model": prod.get("model") or writer_model,
                    "tier": prod.get("tier") or "", "degraded": False,
                    "scene_sim": None, "production": production_info,
                }
            else:
                writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
                qc_model = await llm_service.resolve_model_for_role(user.id, "qc")
                hooks.progress("draft", 40, "生成中…")
                # 取消检查透传到 api_client：用户取消后不再继续尝试下一档，少烧 token
                # 2026-12-09 加：生成前后给 canon/outlines 拍快照（缺口 #3 写入权限隔离）
                _canon_before = _snapshot_canon(root)
                # 2026-12-13：单写手整章生成已删除（用户口径：旧方式写的第一章不要了）。
                # 章节正文只能走多角色场景模拟：角色 agent 出回合 → 叙述者合成。
                # payload 里的 scene_sim 字段保留只为兼容旧客户端，不再有第二条路。
                from server.services import scene_sim_service

                hooks.progress("draft", 40, "场景模拟：拆场 → 角色回合 → 叙述者合成…")
                gen = scene_sim_service.run_scene_sim(
                    ctx, root, number,
                    instruction=instruction,
                    model=writer_model,
                    hooks=hooks,
                    structure=structure,
                )
                _canon_changed = _diff_canon(_canon_before, _snapshot_canon(root))
                if _canon_changed:
                    # 2026-12-13 修：这里原来写 ckpt[...]，但 ckpt 只存在于同步路由，
                    # 异步生成链没有这个变量——scene_sim 会回写档案（canon 必变），
                    # 于是每次场景模拟都在合成后 NameError 失败。改成事件留痕，不碰 checkpoint。
                    hooks.progress("draft", 42,
                                   f"⚠ 生成期间 canon 被改动 {len(_canon_changed)} 处（已记录，未回滚）")
                if not gen.get("ok"):
                    if gen.get("cancelled") or hooks.cancelled():
                        return _cancel("用户取消（生成已中止）")
                    return {"_failed": True, "error": str(gen.get("error") or "生成失败"),
                            "node_retries": gen.get("node_retries") or []}

                # 取消发生在生成期间：模型已跑完但结果不要了，不落草稿
                if hooks.cancelled():
                    return _cancel("用户取消（未落草稿）")

                text = gen["text"]
            # 阶段AJ：C1 读感统稿（默认开，settings.chapter_unify_enabled 可关）。
            # 阶段AS：默认 onebrain（单脑直出）与显式 production（轮A）都是一次/终稿，不再叠旧统稿/精修。
            # 调 self_refine_service.refine_chapter rounds=1：messages 里带真实上一稿（scene_sim 合成稿），
            # review_prompt 用 chapter_unify.md（只给读感任务，不喂机检 issues / 数字阈值）。
            # 失败/空返回/异常都回退原稿不阻断；审计文件（初稿 + messages_trace）落 drafts/unify_*.json。
            if unify_enabled and not production_info and not onebrain_info:
                if hooks.cancelled():
                    return _cancel("用户取消（统稿前）")
                hooks.progress("draft", 68, "统稿中：通读草稿，修重复/道具/称呼/规则代价…")
                from server.prompting.registry import get_prompt as _get_prompt
                from server.services import self_refine_service

                unify_info = {
                    "requested": True, "ok": False, "applied": False, "model": "",
                    "prompt_id": self_refine_service.UNIFY_PROMPT_ID, "prompt_version": "",
                    "error": "", "partial_error": "", "refine_rounds": 0,
                    "initial_han": llm_service.word_count(text), "final_han": llm_service.word_count(text),
                    "elapsed_s": None, "messages_trace_calls": 0, "assistant_echo_equals_prev": None,
                    "audit_file": "",
                }
                try:
                    unify_asset = _get_prompt(self_refine_service.UNIFY_PROMPT_ID)
                    unify_info["prompt_version"] = str(unify_asset.version)
                except Exception as e:  # noqa: BLE001  # prompt 不可用只回退原稿
                    unify_info["error"] = f"统稿 prompt 不可用：{type(e).__name__}: {e}"
                ref: dict = {}
                if not unify_info["error"]:
                    try:
                        ref = self_refine_service.refine_chapter(
                            text, ctx, gate_issues=None, model=writer_model, rounds=1,
                            chapter=number, book_dir=root,
                            cancel_check=hooks.cancelled, trace_messages=True,
                            review_prompt_id=self_refine_service.UNIFY_PROMPT_ID,
                        ) or {}
                    except Exception as e:  # noqa: BLE001  # 统稿异常只回退原稿，不阻断主链
                        ref = {"ok": False, "error": f"统稿异常：{type(e).__name__}: {e}",
                               "final_text": text, "calls": [], "drafts": [], "messages_trace": None}
                if ref.get("cancelled") or hooks.cancelled():
                    return _cancel("用户取消（统稿中止）")
                initial_unify_text = text
                final_unify_text = str(ref.get("final_text") or "").strip()
                # partial_error = 统稿调用失败后 refine_chapter 保留上一稿：不算生效，按回退原稿记
                applied = bool(ref.get("ok") and final_unify_text and not ref.get("partial_error"))
                if applied:
                    text = final_unify_text
                trace_list = ref.get("messages_trace") or []
                echo_vals = [c.get("assistant_echo_equals_prev") for c in (ref.get("calls") or [])
                             if c.get("stage") == "self_review"]
                unify_info.update({
                    "ok": bool(ref.get("ok")),
                    "applied": applied,
                    "model": ref.get("model") or "",
                    "error": str(ref.get("error") or unify_info["error"] or ""),
                    "partial_error": str(ref.get("partial_error") or ""),
                    "refine_rounds": int(ref.get("refine_rounds") or 0),
                    "elapsed_s": ref.get("total_elapsed_s"),
                    "final_han": llm_service.word_count(text),
                    "messages_trace_calls": len(trace_list),
                    "assistant_echo_equals_prev": (bool(echo_vals[0]) if echo_vals else None),
                })
                # 审计落盘：初稿全文 + 统稿稿 + messages_trace（不覆盖正式章，供人工/回执核对）
                try:
                    ts_u = datetime.now().strftime("%Y%m%d_%H%M%S")
                    rel_unify = f"drafts/unify_ch{number:02d}_{ts_u}.json"
                    audit_payload = {
                        "chapter": number, "created_at": datetime.now().isoformat(),
                        "prompt_id": self_refine_service.UNIFY_PROMPT_ID,
                        "prompt_version": unify_info["prompt_version"],
                        "initial_text": initial_unify_text,
                        "final_text": text,
                        "unify": dict(unify_info),
                        "calls": ref.get("calls") or [],
                        "drafts_meta": [
                            {k: d.get(k) for k in ("round", "stage", "han", "chars", "sha256",
                                                   "skipped_llm", "model")}
                            for d in (ref.get("drafts") or [])
                        ],
                        "messages_trace": ref.get("messages_trace"),
                    }
                    llm_service.save_draft_file(root, rel_unify, audit_payload)
                    unify_info["audit_file"] = rel_unify
                except Exception as e:  # noqa: BLE001  # 审计失败只记错，不影响正文
                    unify_info["audit_error"] = f"{type(e).__name__}: {e}"
                hooks.checkpoint({
                    "chapter": number,
                    "context_bytes": ctx["total_bytes"],
                    "context_missing": ctx["missing"],
                    "lean_context": lean_context,
                    "unify": {k: unify_info.get(k) for k in ("requested", "ok", "applied", "model", "error")},
                })
                hooks.progress(
                    "draft", 71 if unify_info["applied"] else 70,
                    f"统稿完成：{llm_service.word_count(text)} 字" if unify_info["applied"]
                    else f"统稿未生效，已保留原稿：{unify_info['error'] or unify_info.get('partial_error') or '未知原因'}",
                )
            # 阶段24：B 方案精修 pass（默认关）。结构稿事实已定，只让单写手改表达补爽感；
            # 调 chapter_polish（只改表达不改事实），成功替换 text，失败/空返回回退原稿不阻断。
            polish_info: dict = {"requested": False, "ok": False, "applied": False, "model": ""}
            if polish and not production_info and not onebrain_info:
                if hooks.cancelled():
                    return _cancel("用户取消（精修前）")
                hooks.progress("draft", 70, "精修中：补爽感语感…")
                from server.services.chapter_polish_service import build_facts_boundary

                try:
                    facts_boundary = build_facts_boundary(gen, root=root)
                    pol = llm_service.polish_chapter(
                        ctx, text, facts_boundary, model=writer_model, root=root,
                        instruction=instruction, cancel_check=hooks.cancelled,
                    )
                except Exception as e:  # noqa: BLE001  # 精修异常只回退原稿，不阻断主链
                    pol = {"ok": False, "text": text, "model": "",
                           "error": f"精修异常，已回退原稿：{type(e).__name__}: {e}"}
                if pol.get("cancelled") or hooks.cancelled():
                    return _cancel("用户取消（精修中止）")
                polish_info = {
                    "requested": True,
                    "ok": bool(pol.get("ok")),
                    "applied": False,
                    "model": pol.get("model") or "",
                    "error": str(pol.get("error") or ""),
                }
                pol_text = str(pol.get("text") or "").strip()
                if pol.get("ok") and pol_text:
                    text = pol_text
                    polish_info["applied"] = True
                hooks.checkpoint({
                    "chapter": number,
                    "context_bytes": ctx["total_bytes"],
                    "context_missing": ctx["missing"],
                    "lean_context": lean_context,
                    "polish": polish_info,
                })
                hooks.progress(
                    "draft", 71,
                    f"精修完成：{llm_service.word_count(text)} 字"
                    if polish_info["applied"]
                    else f"精修失败，已回退原稿：{polish_info['error'] or '未知错误'}",
                )
            words = llm_service.word_count(text)
            hooks.progress("draft", 72 if (polish or unify_info.get("applied")) else 70, f"生成完成：{words} 字")

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            rel = f"drafts/ch{number:02d}_{ts}.json"
            dpayload = {
                "chapter": number, "text": text, "instruction": instruction,
                "model": gen.get("model"), "tier": gen.get("tier"),
                "degraded": gen.get("degraded"),
                "created_at": datetime.now().isoformat(),
                "task_id": hooks.task_id,
                "context_bytes": ctx["total_bytes"], "context_missing": ctx["missing"],
                "scene_sim": gen.get("scene_sim"),
                "polish_applied": bool(polish_info.get("applied")),
                "polish": polish_info if polish else None,
            }
            if onebrain_info:
                dpayload["onebrain"] = onebrain_info
            if production_info:
                dpayload["production"] = production_info
            if unify_enabled and not production_info and not onebrain_info:
                # 开关关闭时不写这几个键：draft JSON 与旧版逐字一致
                dpayload.update({
                    "unify_applied": bool(unify_info.get("applied")),
                    "unify": unify_info,
                    "unify_audit_file": unify_info.get("audit_file") or "",
                })
            draft_path = llm_service.save_draft_file(root, rel, dpayload)

            if hooks.cancelled():
                return _cancel_and_cleanup("用户取消（草稿已撤）")

            # 一键开书：首稿低于 2200 字时只扩写一轮；扩写稿必须重新走
            # LLM 质检 + 机检，质量不合格就不自动采纳，不用短稿凑“完成”。
            expand_history: list[dict] = []
            expand_target = 2200
            if expand_short and words < expand_target and not production_info and not onebrain_info:
                if hooks.cancelled():
                    return _cancel_and_cleanup("用户取消（扩写前）")
                hooks.progress("draft", 76, f"字数不足：{words}，扩写中…")
                before_words = words
                exp = llm_service.expand_chapter(
                    ctx, text, target_words=expand_target, model=writer_model,
                    cancel_check=hooks.cancelled,
                )
                if exp.get("cancelled") or hooks.cancelled():
                    return _cancel_and_cleanup("用户取消（扩写中止）")
                if exp.get("ok"):
                    exp_text = str(exp.get("text") or "").strip()
                    exp_words = llm_service.word_count(exp_text)
                    # 扩写不能把稿子顶穿上限（长稿越扩越长同样是失控）
                    if exp_text and exp_words > before_words and exp_words <= WORD_HI:
                        text = exp_text
                        words = exp_words
                        expand_history.append({
                            "ok": True, "before_words": before_words,
                            "after_words": exp_words, "model": exp.get("model"),
                        })
                    elif exp_text and exp_words > WORD_HI:
                        expand_history.append({
                            "ok": False, "rejected": "over_limit",
                            "before_words": before_words, "after_words": exp_words,
                            "limit": WORD_HI, "note": "扩写后超上限，已拒收，保留原稿",
                        })
                    else:
                        expand_history.append({"ok": False, "error": "扩写没有增加字数"})
                else:
                    expand_history.append({"ok": False, "error": exp.get("error") or "扩写失败"})
                dpayload.update({"text": text, "words": words,
                                 "expand_history": expand_history})
                draft_path = llm_service.save_draft_file(root, rel, dpayload)

            # 阶段E：流程停点 —— pause_at 含 "check" 时，草稿落盘后停在质检前等作者确认
            if "check" in pause_at and resume_from != "check":
                dpayload.update({"text": text, "words": words, "expand_history": expand_history})
                draft_path = llm_service.save_draft_file(root, rel, dpayload)
                ckpt = {"paused_at": "check", "chapter": number, "draft": rel, "words": words,
                        "instruction": instruction, "context_bytes": ctx["total_bytes"]}
                hooks.checkpoint(ckpt)
                hooks.progress("check", 85, "已停在 check 步（质检前），等待作者确认后继续")
                return {"_paused": True, "paused_at": "check", "chapter": number, "draft": rel,
                        "words": words, "task_id": hooks.task_id,
                        "note": "已停在 check 步（质检前），等待作者确认；点「继续」从 check 接着跑"}
        hooks.progress("check", 85, "质检中…")
        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（质检未开始）")
        check = llm_service.check_chapter(ctx, text, model=qc_model,
                                          cancel_check=hooks.cancelled)
        if check.get("cancelled") or hooks.cancelled():
            return _cancel_and_cleanup("用户取消（质检中止）")
        dpayload["check"] = check
        dpayload["repair_history"] = []
        dpayload["expand_history"] = expand_history
        draft_path = llm_service.save_draft_file(root, rel, dpayload)

        # 自动修复：只修 LLM 质检的 P1；最多 repair_rounds 轮，每轮重新质检。
        # 修不动就保留上一稿并标 needs_attention，不静默当通过（T2）。
        repair_history: list[dict] = []
        for rnd in range(1, repair_rounds + 1):
            if hooks.cancelled():
                return _cancel_and_cleanup("用户取消（自动修稿前）")
            if not check.get("ok") or check.get("pass"):
                break
            p1_items = [
                i for i in (check.get("issues") or [])
                if isinstance(i, dict) and str(i.get("level", "")).upper() == "P1"
            ]
            if not p1_items:
                break
            hooks.progress("check", 85 + min(3, rnd), f"自动修稿第 {rnd} 轮…")
            before_words = words
            rep = llm_service.repair_chapter(
                ctx, text, p1_items, model=writer_model, cancel_check=hooks.cancelled
            )
            if rep.get("cancelled") or hooks.cancelled():
                return _cancel_and_cleanup("用户取消（自动修稿中止）")
            if not rep.get("ok"):
                repair_history.append({"round": rnd, "ok": False, "error": rep.get("error")})
                break
            rep_text = str(rep.get("text") or "")
            rep_words = llm_service.word_count(rep_text)
            # 2026-12-11 修 bug2：修复轮不许把字数顶穿上限。
            # 实测一键下一章越修越长（2359→2899→4007），原实现照收，最后仍自动采纳超长稿。
            # 现在超上限的修复稿直接拒收、保留上一稿并停止修复（不静默变形）。
            if rep_words > WORD_HI:
                repair_history.append({
                    "round": rnd, "ok": False, "rejected": "over_limit",
                    "before_words": before_words, "after_words": rep_words,
                    "limit": WORD_HI, "note": "修复稿超上限，已拒收，保留上一稿并停止修复",
                })
                break
            text = rep_text
            words = rep_words
            check = llm_service.check_chapter(ctx, text, model=qc_model,
                                              cancel_check=hooks.cancelled)
            if check.get("cancelled") or hooks.cancelled():
                return _cancel_and_cleanup("用户取消（修复后质检中止）")
            repair_history.append({
                "round": rnd,
                "ok": True,
                "before_words": before_words,
                "after_words": words,
                "p1": check.get("p1_count"),
                "pass": check.get("pass"),
            })
            dpayload.update({
                "text": text, "words": words, "check": check,
                "repair_history": repair_history,
            })
            draft_path = llm_service.save_draft_file(root, rel, dpayload)

        # 机检闸门（含番茄必查；对最终稿跑）
        gates: dict = {}
        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（机检未开始）")
        try:
            from server.services import gate_service

            task_card = next((p["text"] for p in ctx.get("parts", [])
                              if p["label"].startswith("章纲卡")), "")
            baseline = next((p["text"] for p in ctx.get("parts", [])
                             if p["label"].startswith("文风")), "")
            gates = gate_service.run_all(text=text, task=task_card, book_dir=root,
                                         book_slug=book.slug, baseline=baseline,
                                         chapter=number)
            # 2026-12-11：字数上限并进机检（标 P1），让 gate 自己也拦住超长稿
            gates = gate_service.apply_word_window(gates, text)
            if hooks.cancelled():
                return _cancel_and_cleanup("用户取消（机检后）")
            dpayload["gates"] = gates
            draft_path = llm_service.save_draft_file(root, rel, dpayload)
        except Exception as e:  # noqa: BLE001
            gates = {"error": str(e)[:200]}

        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（提交前）")

        # 一键下一章：LLM 质检或机检仍有 P1（或质检失败）时不自动写正文，
        # 草稿保留待人工复核；只有“两条轨道都无 P1”才自动写入。
        # 写入前再查一次目标章，防并发覆盖。
        machine_p1, machine_p2 = gate_service.count_gate_levels(gates)
        machine_p0 = gate_service.count_gate_p0(gates)
        # 机检本身失败/不可用也必须阻断自动写入：不能把“没跑起来”当成“没问题”。
        machine_failed = not bool(gates.get("ok"))
        p1_remaining = 0 if (check.get("ok") and check.get("pass")) else int(check.get("p1_count") or 0)
        length_short = bool(expand_short and words < expand_target)
        # 2026-12-11 修 bug2：超上限是硬问题，不再是"记一条 P2 就放行"
        length_over = bool(words > WORD_HI)
        needs_attention = ((not check.get("ok")) or bool(p1_remaining)
                           or bool(machine_p0) or bool(machine_p1) or length_over
                           or machine_failed or length_short)
        auto_adopted = False
        adopted_to = ""
        auto_apply_blocked = bool(auto_apply and needs_attention)
        if auto_apply and not auto_apply_blocked:
            old = (
                await session.execute(
                    select(Chapter).where(Chapter.book_id == book_id, Chapter.number == number)
                )
            ).scalar_one_or_none()
            if old is not None:
                old_path = safe_join(root, old.rel_path)
                if old_path.is_file() and old_path.stat().st_size > 0:
                    return {"_failed": True, "error": f"第 {number} 章已有正文，未自动写入（草稿保留：{rel}）"}
            try:
                from server.routers.production import adopt_draft
                ar = await adopt_draft(book_id, rel, user, session)
                auto_adopted = bool(ar.get("ok"))
                adopted_to = str(ar.get("adopted_to") or "")
            except HTTPException as e:
                return {"_failed": True, "error": f"自动写入失败：{e.detail}（草稿保留：{rel}）"}

        hooks.progress("commit", 98, "完成")
        result = {
            "chapter": number, "draft": rel, "words": words,
            "model": gen.get("model"), "tier": gen.get("tier"),
            "check_pass": check.get("pass"),
            # 结果面板要展示的东西：不返回正文/问题，用户只能看到一个文件名
            "preview": text[:800],
            "p1": check.get("p1_count"),
            "p2": check.get("p2_count"),
            "summary": check.get("summary") or "",
            "issues": [
                {"level": i.get("level"), "why": i.get("why") or i.get("detail") or ""}
                for i in (check.get("issues") or [])[:20]
            ],
            "gates_available": gates.get("all_available"),
            # 与草稿 JSON 同一份 gates：前端不再显示一个“另一套”计数
            "gates": gates,
            "scene_sim": gen.get("scene_sim"),
            "machine_p1": machine_p1,
            "machine_p2": machine_p2,
            "repair_rounds": repair_rounds,
            "repair_history": repair_history,
            "expand_history": expand_history,
            "polish": polish_info,
            "auto_card": auto_card_info,
            **({"unify": unify_info} if (unify_enabled and not production_info and not onebrain_info) else {}),
            **({"onebrain": onebrain_info} if onebrain_info else {}),
            **({"production": production_info} if production_info else {}),
            **({"debug_hints": onebrain_info.get("p2_hints") or []} if onebrain_info else {}),
            "needs_attention": needs_attention,
            "auto_adopted": auto_adopted,
            "adopted_to": adopted_to,
            "word_limit": {"lo": WORD_LO, "hi": WORD_HI},
            "length_over": length_over,
            "auto_apply_blocked": auto_apply_blocked,
            "auto_apply_note": (
                "质检仍有 P1，草稿已保留，未自动写入正文；请人工复核后再采纳"
                if auto_apply_blocked and ((not check.get("ok")) or p1_remaining)
                else (f"正文 {words} 汉字，超单章上限 {WORD_HI}（越修越长被拒收），"
                      "草稿已保留，未自动写入正文；请人工删改后再采纳"
                      if auto_apply_blocked and length_over
                      else ("扩写后字数仍低于 2200，草稿已保留，未自动写入正文；请人工复核后再采纳"
                            if auto_apply_blocked and length_short
                            else ("机检有不可用项/执行失败，草稿已保留，未自动写入正文；请人工复核后再采纳"
                                  if auto_apply_blocked and machine_failed
                                  else ("机检仍有 P1，草稿已保留，未自动写入正文；请人工复核后再采纳"
                                        if auto_apply_blocked else ""))))
            ),
        }
        if hooks.cancelled():
            return _cancel_and_cleanup("用户取消（记结果前）")
        if idem_key:
            idem.remember(idem_key, "succeeded", hooks.task_id, result=result)
        return result


def _register_runners_once() -> None:
    from server.services import task_worker

    need = {"generate_chapter", "book_bootstrap"}
    if need - set(task_worker.status()["registered_kinds"]):
        _register_worker_runners()
