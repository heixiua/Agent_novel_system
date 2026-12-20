"""统一 AI 会话路由（读全书 + 写逐条确认 + 可撤销）。

挂载在 /api/books 下：
- GET/POST  /{book_id}/chat/sessions          会话列表 / 新建
- GET       /{book_id}/chat/sessions/{sid}    会话详情（含消息）
- PATCH     /{book_id}/chat/sessions/{sid}    更新挂载材料/标题
- POST      /{book_id}/chat/sessions/{sid}/messages   发消息（AI 回复，可能带 proposed）
- POST      /{book_id}/chat/messages/{mid}/confirm    确认一条 proposed 写操作（落盘+备份）
- POST      /{book_id}/chat/reverts/{rid}/undo        撤销一次写操作（备份还原+留痕）
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Asset, Book, ChatMessage, ChatRevert, ChatSession, User
from lib.timefmt import iso_utc
from lib.path_safety import safe_join
from server.auth import get_current_user
from server.services import chat_materials, chat_service, llm_service, persona_service

router = APIRouter()


class SessionIn(BaseModel):
    title: str = Field(default="新会话", max_length=200)
    model: str = Field(default="", max_length=64)
    persona: str = Field(default="默认智能体", max_length=64)
    materials: dict = Field(default_factory=dict)


class MessageIn(BaseModel):
    content: str = Field(..., max_length=20000)
    # 阶段E：技能/智能体 key（assistant|deai|opening|continue|diagnose|...）+ 显式选中的人设 id
    agent: str = Field(default="assistant", max_length=32)
    persona_id: str = Field(default="", max_length=64)


class PersonaIn(BaseModel):
    title: str = Field(..., max_length=200)
    prompt: str = Field(..., max_length=20000)
    agents: list[str] = Field(default_factory=list)
    doc_ids: list[str] = Field(default_factory=list)


class PersonaPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    prompt: str | None = Field(default=None, max_length=20000)
    agents: list[str] | None = None
    doc_ids: list[str] | None = None


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    materials: dict | None = None


async def _own_book(book_id: str, user: User, session: AsyncSession) -> Book:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None or book.owner_id != user.id:
        raise HTTPException(status_code=404, detail="小说不存在")
    return book


async def _get_session(book_id: str, sid: str, session: AsyncSession) -> ChatSession:
    cs = (
        await session.execute(
            select(ChatSession).where(ChatSession.id == sid, ChatSession.book_id == book_id)
        )
    ).scalar_one_or_none()
    if cs is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return cs


def _msg_out(m: ChatMessage) -> dict:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "run_id": m.run_id,
        "proposed": json.loads(m.proposed) if m.proposed and m.proposed != "{}" else [],
        "created_at": iso_utc(m.created_at),
    }


@router.get("/{book_id}/chat/sessions")
async def list_sessions(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """列出该书全部对话会话（按更新时间倒序）。"""
    await _own_book(book_id, user, session)
    rows = (
        await session.execute(
            select(ChatSession).where(ChatSession.book_id == book_id).order_by(ChatSession.updated_at.desc())
        )
    ).scalars().all()
    return {
        "ok": True,
        "sessions": [
            {
                "id": s.id,
                "title": s.title,
                "model": s.model,
                "persona": s.persona,
                "materials": json.loads(s.materials) if s.materials else {},
                "created_at": iso_utc(s.created_at),
                "updated_at": iso_utc(s.updated_at),
            }
            for s in rows
        ],
    }


@router.delete("/{book_id}/chat/sessions/{sid}")
async def delete_session(
    book_id: str,
    sid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除一个会话（级联删消息/revert）。"""
    await _own_book(book_id, user, session)
    cs = await _get_session(book_id, sid, session)
    # 级联删除关联的消息与 revert
    for model in (ChatMessage, ChatRevert):
        rows = (await session.execute(
            select(model).where(model.session_id == sid)
        )).scalars().all()
        for row in rows:
            await session.delete(row)
    await session.delete(cs)
    await session.commit()
    return {"ok": True, "session_id": sid}


@router.post("/{book_id}/chat/sessions")
async def create_session(
    book_id: str,
    body: SessionIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """为该书新建对话会话并返回会话 id 与标题。"""
    await _own_book(book_id, user, session)
    cs = ChatSession(
        book_id=book_id,
        title=body.title,
        model=body.model,
        persona=body.persona,
        materials=json.dumps(body.materials, ensure_ascii=False),
    )
    session.add(cs)
    await session.flush()
    return {"ok": True, "session_id": cs.id, "title": cs.title}


@router.get("/{book_id}/chat/sessions/{sid}")
async def get_session_detail(
    book_id: str,
    sid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """返回会话详情、消息列表与回退记录。"""
    await _own_book(book_id, user, session)
    cs = await _get_session(book_id, sid, session)
    msgs = (
        await session.execute(
            select(ChatMessage).where(ChatMessage.session_id == sid).order_by(ChatMessage.created_at)
        )
    ).scalars().all()
    reverts = (
        await session.execute(
            select(ChatRevert).where(ChatRevert.session_id == sid).order_by(ChatRevert.created_at.desc())
        )
    ).scalars().all()
    return {
        "ok": True,
        "session": {
            "id": cs.id,
            "title": cs.title,
            "model": cs.model,
            "persona": cs.persona,
            "materials": json.loads(cs.materials) if cs.materials else {},
        },
        "messages": [_msg_out(m) for m in msgs],
        "reverts": [
            {
                "id": r.id, "message_id": r.message_id, "target_path": r.target_path,
                "backup_path": r.backup_path, "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in reverts
        ],
    }


@router.patch("/{book_id}/chat/sessions/{sid}")
async def patch_session(
    book_id: str,
    sid: str,
    body: SessionPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """更新会话标题或引用材料，返回更新后的值。"""
    await _own_book(book_id, user, session)
    cs = await _get_session(book_id, sid, session)
    if body.title is not None:
        cs.title = body.title
    if body.materials is not None:
        cs.materials = json.dumps(body.materials, ensure_ascii=False)
    return {"ok": True, "title": cs.title, "materials": json.loads(cs.materials)}


@router.get("/{book_id}/chat/sessions/{sid}/materials")
async def session_materials(
    book_id: str,
    sid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """会话当前挂载清单（与真正注入模型的文本同源）。"""
    book = await _own_book(book_id, user, session)
    cs = await _get_session(book_id, sid, session)
    materials = json.loads(cs.materials) if cs.materials else {}
    ch = materials.get("chapter")
    bundle = chat_materials.build_chat_materials(
        Path(book.content_root), int(ch) if ch else None, materials.get("disabled_materials") or [],
        draft_text=str(materials.get("draft_text") or ""),
    )
    return {
        "ok": True,
        "chapter": ch,
        "items": bundle["items"],
        "budget": bundle["budget"],
        "used_chars": bundle["used_chars"],
        "included_count": bundle["included_count"],
        "missing": bundle["missing"],
        "text_sha256": bundle["text_sha256"],
        "text_chars": bundle["text_chars"],
    }


# ---- 阶段E：自定义 Persona（智能体人设）----
def _persona_or_http(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except persona_service.PersonaError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@router.get("/{book_id}/chat/personas")
async def list_personas(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """用户级智能体人设列表（官方 5 模板 + 自定义），附可绑定 Agent 字典。"""
    await _own_book(book_id, user, session)
    personas = _persona_or_http(persona_service.load_personas, user.id)
    return {"ok": True, "personas": personas, "agents": persona_service.PERSONA_AGENTS}


@router.post("/{book_id}/chat/personas")
async def create_persona(
    book_id: str,
    body: PersonaIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """新建用户 Persona 预设并返回其人设。"""
    await _own_book(book_id, user, session)
    p = _persona_or_http(
        persona_service.create_persona, user.id,
        title=body.title, prompt=body.prompt, agents=body.agents, doc_ids=body.doc_ids,
    )
    return {"ok": True, "persona": p}


@router.patch("/{book_id}/chat/personas/{pid}")
async def update_persona(
    book_id: str,
    pid: str,
    body: PersonaPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """更新指定 Persona 预设并返回更新后内容。"""
    await _own_book(book_id, user, session)
    p = _persona_or_http(
        persona_service.update_persona, user.id, pid,
        title=body.title, prompt=body.prompt, agents=body.agents, doc_ids=body.doc_ids,
    )
    return {"ok": True, "persona": p}


@router.delete("/{book_id}/chat/personas/{pid}")
async def delete_persona(
    book_id: str,
    pid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除指定 Persona 预设并返回其 id。"""
    await _own_book(book_id, user, session)
    _persona_or_http(persona_service.delete_persona, user.id, pid)
    return {"ok": True, "persona_id": pid}


@router.post("/{book_id}/chat/personas/{pid}/duplicate")
async def duplicate_persona(
    book_id: str,
    pid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """复制一个官方模板/自定义人设为新的自定义人设（官方模板本身不可改）。"""
    await _own_book(book_id, user, session)
    p = _persona_or_http(persona_service.duplicate_persona, user.id, pid)
    return {"ok": True, "persona": p}


async def _load_persona_docs(
    session: AsyncSession, root: Path, book_id: str, doc_ids: list[str] | None,
) -> tuple[list[dict], list[str]]:
    """把 persona.doc_ids 解析成本书资产正文（按资产 id 取，单篇/总量截断）。"""
    ids = [str(x) for x in (doc_ids or []) if x][: persona_service.MAX_DOCS]
    if not ids:
        return [], []
    rows = (
        await session.execute(
            select(Asset).where(Asset.book_id == book_id, Asset.id.in_(ids))
        )
    ).scalars().all()
    by_id = {a.id: a for a in rows}
    docs: list[dict] = []
    missing: list[str] = []
    budget = persona_service.MAX_DOCS_TOTAL_CHARS
    for aid in ids:
        a = by_id.get(aid)
        if a is None or not a.rel_path:
            missing.append(aid)
            continue
        content = ""
        try:
            p = safe_join(root, a.rel_path)
            if p.is_file():
                content = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            content = ""
        if not content.strip():
            missing.append(aid)
            continue
        if budget <= 0:
            break
        take = content.strip()[: min(persona_service.MAX_DOC_CHARS, budget)]
        budget -= len(take)
        docs.append({"id": a.id, "title": a.name, "path": a.rel_path, "content": take})
    return docs, missing


@router.post("/{book_id}/chat/sessions/{sid}/messages")
async def post_message(
    book_id: str,
    sid: str,
    body: MessageIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """发消息：装配材料 → 调 LLM → 存 user/assistant 消息（proposed 不自动落盘）。"""
    from server.routers.production import assemble_context, DEFAULT_BUDGET

    book = await _own_book(book_id, user, session)
    cs = await _get_session(book_id, sid, session)
    root = Path(book.content_root)

    # 阶段E：人设解析（显式 persona_id > 自定义绑定本 Agent > 官方模板绑定）。
    agent = (body.agent or "assistant").strip() or "assistant"
    if agent not in persona_service.PERSONA_AGENTS:
        agent = "assistant"
    persona = persona_service.resolve_persona(user.id, agent, body.persona_id)
    if body.persona_id and persona is None:
        raise HTTPException(status_code=404, detail="人设不存在")
    persona_docs, persona_docs_missing = await _load_persona_docs(
        session, root, book_id, (persona or {}).get("doc_ids") or []
    )

    from server.services import quota_service

    await quota_service.assert_quota(session, user)  # 额度：超额直接 402

    # 1) 存用户消息
    user_msg = ChatMessage(session_id=sid, role="user", content=body.content)
    session.add(user_msg)
    await session.flush()

    # 2) 装配书级材料（0 章也挂总纲/卷纲/章纲卡/设定/角色/伏笔；文件真源 + 预算截断）
    materials = json.loads(cs.materials) if cs.materials else {}
    ch = materials.get("chapter")
    bundle = chat_materials.build_chat_materials(
        root, int(ch) if ch else None, materials.get("disabled_materials") or [],
        draft_text=str(materials.get("draft_text") or ""),
    )
    mats_text, available_paths = bundle["text"], bundle["paths"]

    # 工具调用仍需 production 的 6 件装配（章纲卡/上一章/声纹/文风/伏笔/口径表）
    ctx: dict = {"parts": []}
    if ch:
        try:
            ctx = await assemble_context(book_id, int(ch), DEFAULT_BUDGET, user, session)
        except Exception:
            ctx = {"parts": []}

    # 3) 取历史（最近 8 条）做简短 hint
    history = (
        await session.execute(
            select(ChatMessage).where(ChatMessage.session_id == sid).order_by(ChatMessage.created_at.desc()).limit(8)
        )
    ).scalars().all()
    hint = "\n".join(f"{m.role}: {m.content[:160]}" for m in reversed(history))

    # 4) 调 LLM（按用户为 assistant 配置的模型；没配走默认降级链）
    # 必须先设用户上下文：_tier_for_model 靠它查该用户的自定义模型/key。
    # 少了这一行，uid="" 会回退到"所有用户的 custom 模型"，多账号会串 key。
    llm_service.set_user_context(user.id)
    llm_service.set_book_context(book_id)
    base_system = chat_service.build_system_prompt(book.name, mats_text, hint)
    # 注入顺序：人设（最前）→ 该 Agent 原系统提示词 → 关联文档（末尾）
    system, injection_log = persona_service.compose_injection(
        base_system, agent=agent, persona=persona, docs=persona_docs,
    )
    user_model = await llm_service.resolve_model_for_role(user.id, "assistant")
    user_temp = await llm_service.resolve_temperature_for_role(user.id, "assistant")
    r = llm_service._chat("assistant", [
        {"role": "system", "content": system},
        {"role": "user", "content": body.content},
    ], max_tokens=6000, model=user_model, temperature=user_temp)
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=r.get("error") or "AI 回复失败")

    injection_log.update({
        "book_id": book_id,
        "session_id": sid,
        "persona_id": str((persona or {}).get("id") or ""),
        "persona_title": str((persona or {}).get("title") or ""),
        "missing_doc_ids": persona_docs_missing,
        "model": r.get("model") or "",
        "at": datetime.now().isoformat(timespec="seconds"),
    })
    try:
        persona_service.log_injection(user.id, injection_log)
    except Exception:
        pass  # 日志落盘失败不阻断回复；同一份日志同时在响应 injection_log 里返回
    if persona is not None:
        cs.persona = str(persona.get("title") or "默认智能体")[:64]

    raw = (r.get("text") or "").strip()
    clean, proposals, proposal_errors = chat_service.parse_proposals(raw)
    clean, tool_call = chat_service.parse_tool_call(clean)

    # 5) 机器校验提议：非法的不给确认机会（T1）
    valid: list[dict[str, str]] = []
    rejected: list[str] = []
    for p in proposals:
        p = chat_service.normalize_proposal(p)
        ok, why = chat_service.validate_proposal(p, available_paths, root)
        if ok:
            # 内容守卫：角色改名默认阻断；伏笔条目变化生成 diff 供确认卡展示
            p["guard"] = chat_service.guard_proposal(p, root)
        (valid if ok else rejected).append(p if ok else f"{p.get('op')} {p.get('target')}: {why}")

    assistant_msg = ChatMessage(
        session_id=sid,
        role="assistant",
        content=clean or "（AI 未返回正文，只有写操作提议）",
        proposed=json.dumps(valid, ensure_ascii=False) if valid else "{}",
        run_id=r.get("task_id", "") or "",
    )
    session.add(assistant_msg)
    await session.flush()

    # 6) 工具调用：复用现有生成链路，结果作为 tool 消息存会话（不自动落盘，T1）
    tool_result: dict = {}
    if tool_call:
        try:
            tool_result = await _run_chat_tool(
                tool_call, book, book_id, ch, materials, ctx, root, user, session, sid
            )
        except Exception as e:
            tool_result = {"ok": False, "error": str(e)[:300]}

    return {
        "ok": True,
        "user_message": _msg_out(user_msg),
        "message": _msg_out(assistant_msg),
        "rejected_proposals": rejected,
        "proposal_parse_error": proposal_errors[0] if proposal_errors else "",
        "proposal_parse_errors": proposal_errors,
        "model": r.get("model"),
        "agent": agent,
        "persona": (
            {"id": persona.get("id"), "title": persona.get("title"), "official": bool(persona.get("official"))}
            if persona is not None else None
        ),
        "injection_log": injection_log,
        "tool_result": tool_result,
        "materials_used": {
            "items": bundle["items"],
            "budget": bundle["budget"],
            "used_chars": bundle["used_chars"],
            "included_count": bundle["included_count"],
            "missing": bundle["missing"],
            "text_sha256": bundle["text_sha256"],
            "text_chars": bundle["text_chars"],
        },
        "note": "写操作为待确认提议，未落盘；工具结果供参考，采纳需人确认",
    }


async def _run_chat_tool(
    call: dict, book: Book, book_id: str, ch, materials: dict, ctx: dict,
    root: Path, user: User, session: AsyncSession, sid: str,
) -> dict:
    """执行会话工具调用，把结果作为 tool 消息落会话。复用现有服务，不重造。"""
    from server.routers.production import DEFAULT_BUDGET

    llm_service.set_book_context(book_id)
    name = call.get("name", "")
    tool_msg: ChatMessage
    writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
    if name == "continue_chapter":
        # 光标级定向续写：取挂载草稿，光标=全长（章末续写），或 materials.cursor
        draft = str(materials.get("draft_text") or "")
        point = int(materials.get("cursor") or len(draft))
        result = llm_service.continue_at_cursor(
            ctx, intent=str(call.get("intent") or "continue"),
            before=draft[:point], after=draft[point:],
            count=3, instruction=str(call.get("instruction") or ""),
            model=writer_model,
        )
        content = "【定向续写候选】\n" + "\n\n".join(
            f"[{c['label']}] {c['content']}" for c in result.get("candidates", [])
        ) if result.get("ok") else f"续写失败：{result.get('error')}"
        tool_msg = ChatMessage(session_id=sid, role="tool", content=content[:20000], run_id=name)

    elif name == "generate_chapter":
        if not ch:
            tool_msg = ChatMessage(session_id=sid, role="tool", content="未挂载章节，无法整章生成", run_id=name)
        else:
            # 2026-12-13：整章生成只走多角色场景模拟，单写手 generate_chapter 已删除。
            from server.services import scene_sim_service

            gen = scene_sim_service.run_scene_sim(
                ctx, root, int(ch),
                instruction=str(call.get("instruction") or ""), model=writer_model)
            if gen.get("ok"):
                content = "【整章草稿（未落盘，采纳需确认）】\n" + gen["text"]
                # 生成一个待确认的写入提议（人确认才落盘）
                target = f"chapters/第{int(ch):02d}章.md"
                tool_msg = ChatMessage(
                    session_id=sid, role="tool", content=content[:20000], run_id=name,
                    proposed=json.dumps([{
                        "op": "write_chapter", "target": target,
                        "content": gen["text"], "reason": "整章生成草稿，人确认后覆盖",
                    }], ensure_ascii=False),
                )
            else:
                tool_msg = ChatMessage(session_id=sid, role="tool", content=f"生成失败：{gen.get('error')}", run_id=name)

    elif name == "check_chapter":
        from server.services import gate_service
        draft = str(materials.get("draft_text") or "")
        task_card = next((p["text"] for p in ctx.get("parts", []) if p["label"].startswith("章纲卡")), "")
        gates = gate_service.run_all(text=draft, task=task_card, book_dir=root,
                                     book_slug=book.slug, baseline="",
                                     chapter=int(materials["chapter"]) if materials.get("chapter") else None)
        content = "【机检结果】\n" + json.dumps(gates.get("results", {}), ensure_ascii=False)[:8000]
        tool_msg = ChatMessage(session_id=sid, role="tool", content=content[:20000], run_id=name)

    else:
        tool_msg = ChatMessage(session_id=sid, role="tool", content=f"未知工具：{name}", run_id=name)

    session.add(tool_msg)
    await session.flush()
    return {"ok": True, "tool": name, "message": _msg_out(tool_msg)}


@router.post("/{book_id}/chat/messages/{mid}/confirm")
async def confirm_proposal(
    book_id: str,
    mid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """人确认一条 proposed 写操作：写前备份 → 落盘读回 → 记 revert。"""
    from lib.path_safety import safe_join

    book = await _own_book(book_id, user, session)
    msg = (
        await session.execute(select(ChatMessage).where(ChatMessage.id == mid, ChatMessage.role == "assistant"))
    ).scalar_one_or_none()
    if msg is None or not msg.proposed or msg.proposed == "{}":
        raise HTTPException(status_code=404, detail="该消息没有待确认的写操作")
    proposals = json.loads(msg.proposed)
    if not proposals:
        raise HTTPException(status_code=404, detail="没有待确认的写操作")

    p = proposals[0]  # 一次确认一条（逐条确认）
    p = chat_service.normalize_proposal(p)
    root = Path(book.content_root)
    ok, why = chat_service.validate_proposal(p, set(), root)  # 确认阶段不再查 available（已在生成时校验）
    if not ok:
        raise HTTPException(status_code=400, detail=why)

    # 内容守卫（P2-04）：确认时按当前磁盘文件再跑一遍，防消息发出后文件已被改动。
    # 角色名整体改名默认阻断；伏笔条目 diff 只进确认卡展示，不阻断写入。
    guard = chat_service.guard_proposal(p, root)
    if not guard["ok"]:
        raise HTTPException(status_code=409, detail=guard["reason"])

    target = safe_join(root, p["target"])
    content = p["content"]
    existed_before = target.is_file()
    old_bytes = target.read_bytes() if existed_before else b""

    # 写前哈希（preview）；写后读回哈希（written），不等则回滚且不留半写文件（T3）。
    preview_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()

    # 写前备份（T3 + E3）：只备份真实存在的旧文件。
    # 新建文件不写 0 字节“假备份”，撤销时按 existed_before=False 直接删。
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    backup_rel = ""
    backup_sha = ""
    if existed_before:
        backup_rel = f"_backups/chat/{ts}_{target.name}"
        backup = safe_join(root, backup_rel)
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(old_bytes)
        if backup.read_bytes() != old_bytes:
            raise HTTPException(status_code=500, detail="备份写入后读回不一致，已中止")
        backup_sha = hashlib.sha256(old_bytes).hexdigest()

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    written_bytes = target.read_bytes()
    written_sha256 = hashlib.sha256(written_bytes).hexdigest()
    if written_sha256 != preview_sha256:
        # 不留半写文件：旧文件还原旧字节；新建文件直接删掉
        if existed_before:
            target.write_bytes(old_bytes)
        elif target.exists():
            target.unlink()
        raise HTTPException(status_code=500, detail="写入后读回哈希不一致，已中止并还原")

    # 文件是真源；canon 写完后同步 assets 索引，设定视图才看得到（P1-A）。
    if p["target"].replace("\\", "/").startswith("canon/"):
        from server.services.canon_sync import sync_assets
        await sync_assets(session, book)

    rev = ChatRevert(
        session_id=msg.session_id,
        message_id=mid,
        target_path=p["target"],
        backup_path=backup_rel,
        existed_before=existed_before,
        backup_sha256=backup_sha,
    )
    session.add(rev)
    await session.flush()

    # 从 proposed 里移除已确认的这条
    remaining = proposals[1:]
    msg.proposed = json.dumps(remaining, ensure_ascii=False) if remaining else "{}"
    return {
        "ok": True,
        "written_to": p["target"],
        "backup": backup_rel,
        "revert_id": rev.id,
        "remaining_proposals": len(remaining),
        "preview_sha256": preview_sha256,
        "written_sha256": written_sha256,
        "guard": {
            "renames": guard.get("renames", []),
            "f_changed": guard.get("f_changed", []),
        },
    }


@router.post("/{book_id}/chat/reverts/{rid}/undo")
async def undo_revert(
    book_id: str,
    rid: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """撤销：从备份还原目标文件，删除 revert 记录（留痕在 task_event 语义里）。"""
    from lib.path_safety import safe_join

    book = await _own_book(book_id, user, session)
    rev = (
        await session.execute(select(ChatRevert).where(ChatRevert.id == rid))
    ).scalar_one_or_none()
    if rev is None:
        raise HTTPException(status_code=404, detail="撤销记录不存在")
    cs = await session.execute(select(ChatSession).where(ChatSession.id == rev.session_id, ChatSession.book_id == book_id))
    if cs.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    root = Path(book.content_root)
    restore = safe_join(root, rev.target_path)
    backup = safe_join(root, rev.backup_path) if rev.backup_path else None

    # existed_before 是修复后写入的新字段；老记录没有时按备份是否为空推断。
    existed = rev.existed_before
    if existed is None:
        existed = bool(backup and backup.is_file() and backup.stat().st_size > 0)
    if existed:
        if backup is None or not backup.is_file():
            raise HTTPException(
                status_code=409,
                detail="备份文件不存在，无法撤销（不会用空内容覆盖原文件）",
            )
        data = backup.read_bytes()
        if rev.backup_sha256:
            got = hashlib.sha256(data).hexdigest()
            if got != rev.backup_sha256:
                raise HTTPException(
                    status_code=409,
                    detail="备份文件校验失败（可能被截断/改写），已拒绝撤销，不会写入空内容",
                )
        restore.parent.mkdir(parents=True, exist_ok=True)
        restore.write_bytes(data)
        if restore.read_bytes() != data:
            raise HTTPException(status_code=500, detail="还原后读回不一致")
        action = "restored"
    else:
        # 本次是新建文件：撤销的正确动作是删掉它，不能拿 0 字节备份覆盖成空文件
        if restore.exists():
            if not restore.is_file():
                raise HTTPException(status_code=409, detail="目标不是普通文件，无法撤销")
            restore.unlink()
        action = "deleted"

    # 删除/还原 canon 文件后同步索引；文件不存在时清掉指向它的资产行，避免幽灵卡。
    # A 口径（第九轮）：`伏笔.md` 是唯一人源；撤销删除它时，派生快照
    # `foreshadow.json` 必须标 stale，否则 collect_from_canon 会回退派生数据，
    # 重新长出 8 张指向已删源的幽灵卡。
    rel = rev.target_path.replace("\\", "/")
    if rel.startswith("canon/"):
        from lib.models import Asset
        from server.services.canon_sync import (
            FORESHADOW_DERIVED,
            FORESHADOW_SOURCE,
            mark_foreshadow_derived_stale,
            sync_assets,
        )

        stale_paths = {rel}
        if not restore.exists() and rel == FORESHADOW_SOURCE:
            mark_foreshadow_derived_stale(
                root, "undo 撤销删除了 canon/伏笔.md；派生快照不再作为数据源"
            )
            stale_paths.add(FORESHADOW_DERIVED)

        await sync_assets(session, book)
        if not restore.exists():
            stale = (
                await session.execute(
                    select(Asset).where(
                        Asset.book_id == book.id, Asset.rel_path.in_(stale_paths)
                    )
                )
            ).scalars().all()
            for a in stale:
                await session.delete(a)

    await session.delete(rev)
    await session.flush()
    return {"ok": True, "restored": rev.target_path, "action": action}
