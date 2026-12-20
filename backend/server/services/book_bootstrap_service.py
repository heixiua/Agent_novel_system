"""一键开书：从零生成书级材料 + 第 1 章章纲卡，再调用现有章节生成链路写第 1 章。

2026-12-14 安全重构：材料生成与校验拆到 book_bootstrap_content.py；
本文件只保留任务编排 run()，并原样 re-export 原有名字，调用方不用改。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from lib.db import get_session_factory
from lib.models import Book, User
from server.prompting.registry import get_prompt
from server.prompting.style_library import read_style_contract, render_style_contract
from server.services import llm_service
from server.services.book_consistency import (
    BIG_PAYOFF_MAX_GAP,
    check_card_hook,
    check_chapter1_design,
    check_tone_leaks,
    format_issues,
    main_chapter_positions,
    payoff_chapter_positions,
    validate_book_consistency,
)

from server.services.book_bootstrap_content import (
    _CARD_REQUIRED,
    _FORESHADOW_REQUIRED,
    _STORY_LINES,
    _STORY_REQUIRED,
    _STORY_ROLES,
    _WORLD_BLOCKS,
    _append_card_foreshadows,
    _append_foreshadows,
    _as_list,
    _book_json,
    _brief,
    _cast_md,
    _characters_json,
    _check_foreshadow,
    _check_graph_forces,
    _check_graph_places,
    _check_graph_power,
    _check_sections,
    _check_storyline,
    _check_suspense,
    _foreshadow_json,
    _foreshadow_md,
    _han_count,
    _has_five_stage_foreshadow,
    _items_json,
    _locations_json,
    _normalize_card,
    _normalize_core,
    _normalize_graph,
    _normalize_world,
    _parse_foreshadow_text,
    _parse_storyline_text,
    _parse_suspense_text,
    _parse_world_text,
    _pick,
    _require,
    _require_fields,
    _roles_md,
    _save_raw,
    _section_body,
    _seed_blocked_chapter,
    _setting_md,
    _storyline_markdown,
    _text,
    _write_verified,
    check_world_era_naming,
    foreshadow_for_chapter,
    write_card,
    write_core,
    write_foreshadow,
    write_numbers_skeleton,
    write_storyline,
    write_suspense,
    write_world,
)



_SLUG_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")

# 阶段I：第 1 卷卷纲独立成 prompt，分 6 次调用（骨架 ①②③ 一次 + ④⑤⑥⑦⑧ 各一次）。
# 阈值/段结构常量只在这里一处定义（单一来源）；测试直接 import 这些常量。
VOLUME_OUTLINE_SECTIONS = (
    "## 〇、卷契约与对标回看",
    "## 一、卷级核心问题（八项）",
    "## 二、卷内章位表（逐章一行）",
    "## 三、阶段设计（四阶段）",
    "## 四、卷纲→章纲接口（四块×九项）",
    "## 五、群像背景声音",
    "## 六、本卷严禁提前释放的底牌",
    "## 七、写手硬口径",
)
VOLUME_OUTLINE_MIN_HAN = 3000
VOLUME_CHAPTERS_DEFAULT = 40
_VOLUME_PARTS: tuple[tuple[str, str, str], ...] = (
    ("skeleton", "〇卷契约与对标回看 + 一卷级核心问题（八项） + 二卷内章位表（逐章一行）",
     "一次写前三段，卷内章位表必须逐章一行、恰好覆盖全卷章数"),
    ("stage_design", "三阶段设计（四阶段）",
     "按章位表把全卷分成四个连续阶段，每阶段写满核心目标/推进的线/释放的信息/阶段末悬念状态/阶段末衔接问题/本段不写的"),
    ("interface", "四卷纲→章纲接口（四块×九项）",
     "为四个阶段各写一个接口块，每块写满 9 项，窗口与阶段完全对齐"),
    ("voices", "五群像背景声音",
     "写 5 人表格：声音｜在哪出没｜口头禅｜固定动作"),
    ("cards", "六本卷严禁提前释放的底牌",
     "写 6 条“只许露 X、不许出现 Y”，标明适用章段，与总纲终局储备一致"),
    ("rules", "七写手硬口径",
     "写 8–12 条可检查的写手硬口径，覆盖年龄/数字账/章末纪律/每3-4章动账/视角/毒舌边界/七人记忆点"),
)


def _volume_chapter_count(book) -> int:
    """按目标字数估第 1 卷章数（默认 40 章；12–40 章封顶），只用于卷纲规格。"""
    tw = int(getattr(book, "target_words", 0) or 0)
    if tw <= 0:
        return VOLUME_CHAPTERS_DEFAULT
    return max(12, min(VOLUME_CHAPTERS_DEFAULT, round(tw / 2500)))


def _strip_code_fence(text: str) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    t = re.sub(r"^```[A-Za-z0-9_-]*\s*\n?", "", t)
    t = re.sub(r"\n?```\s*$", "", t)
    return t.strip()


def _merge_volume_parts(parts: list[str]) -> str:
    """合并 6 段卷纲：骨架带总标题，其余段只保留各自的二级标题正文。"""
    if not parts:
        return ""
    skeleton = parts[0].strip()
    if "# 第 1 卷卷纲" not in skeleton:
        skeleton = "# 第 1 卷卷纲\n\n" + skeleton
    out = [skeleton]
    for p in parts[1:]:
        body = re.sub(r"^#\s*第\s*1\s*卷卷纲\s*\n+", "", p.strip())
        out.append(body.strip())
    return "\n\n".join(x for x in out if x).rstrip() + "\n"


def _volume_outline_problem(text: str) -> str:
    """卷纲确定性机检：八段齐全 + 汉字下限（不靠模型自觉）。"""
    t = (text or "").strip()
    if not t:
        return "卷纲为空"
    missing = [h for h in VOLUME_OUTLINE_SECTIONS if h not in t]
    if missing:
        return "卷纲缺段：" + "、".join(missing)
    n = _han_count(t)
    if n < VOLUME_OUTLINE_MIN_HAN:
        return f"卷纲汉字数 {n} < {VOLUME_OUTLINE_MIN_HAN}"
    return ""


def _generate_volume_outline(book, core: dict, world: dict, style_contract: str,
                             premise: str, writer_model: str, hooks) -> dict:
    """阶段I：独立 prompt 分 6 次调用生成第 1 卷卷纲，合并后确定性校验。"""
    chapter_count = _volume_chapter_count(book)
    # 阶段I2：节点编号与大兑现章位由代码确定（T1），prompt 只负责照抄，
    # 避免模型在 40 行表里自己数错 主线/支线/大兑现间隔。
    main_positions = main_chapter_positions(chapter_count)
    main_set = set(main_positions)
    payoff_positions = payoff_chapter_positions(chapter_count)
    node_plan, node_table_rows, mi, bi = [], [], 0, 0
    payoff_set = set(payoff_positions)
    for ch in range(1, chapter_count + 1):
        if ch in main_set:
            mi += 1
            label = f"主线/{mi:02d}"
        else:
            bi += 1
            label = f"支线/{bi:02d}"
        node_plan.append(f"第{ch}章={label}")
        suffix = "（大兑现）" if ch in payoff_set else ""
        node_table_rows.append(
            f"| {ch} | （替换为本章1–3句具体事件，至少含一个数字/价格/物件/动作） | {label}{suffix} |"
        )
    base = {
        "name": book.name,
        "genre": book.genre or "（未指定）",
        "style": book.style or "（未指定）",
        "style_contract": style_contract,
        "premise": premise or core["chapter_seed"]["opening_event"],
        "setting": core["setting"],
        "protagonist": json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
        "characters": json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
        "chapter_seed": json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        "worldview": world["worldview_md"],
        "canon": world["canon_md"],
        "outline": world["outline_md"],
        "arc": world["arc_md"],
        "chapter_count": str(chapter_count),
        "max_payoff_gap": str(BIG_PAYOFF_MAX_GAP),
        "min_payoffs": str(len(payoff_positions)),
        "main_nodes": str(len(main_positions)),
        "branch_nodes": str(chapter_count - len(main_positions)),
        "node_label_plan": "；".join(node_plan),
        "node_label_table": "\n".join(node_table_rows),
        "payoff_points": "、".join(f"第{x}章" for x in payoff_positions),
    }
    parts: list[str] = []
    part_stats: list[dict] = []
    models: list[str] = []
    for idx, (part, part_name, part_goal) in enumerate(_VOLUME_PARTS, start=1):
        if hooks.cancelled():
            raise ValueError("用户取消（卷纲生成中）")
        previous = _merge_volume_parts(parts) if parts else "（这是第一部分，尚无前文；请先写骨架。）"
        if len(previous) > 8000:
            previous = previous[-8000:]
        prompt = get_prompt("book_volume_outline").render(
            **base, part=part, part_name=part_name, part_goal=part_goal, previous=previous,
        )
        last_err, last_raw, txt, used_model = "", "", "", ""
        accepted = False
        for attempt in (1, 2):
            body = prompt if attempt == 1 else (
                prompt + "\n\n## 上次输出不合格（只修下面列出的问题，只输出本轮指定段）\n"
                + last_err + "\n\n## 上次输出（供对照，不要照抄错误）\n"
                + last_raw[:4000] + "\n\n只输出本轮指定段，不要解释。"
            )
            rr = llm_service._chat(
                "writer", [{"role": "user", "content": body}],
                max_tokens=8000, timeout=360,
                model=writer_model, cancel_check=hooks.cancelled,
            )
            if not rr.get("ok"):
                last_err = str(rr.get("error") or "模型调用失败")
                last_raw = rr.get("text") or ""
                if attempt == 2:
                    raise RuntimeError(f"book_volume_outline[{part}] 模型调用失败：{last_err}")
                continue
            txt = _strip_code_fence(rr.get("text") or "")
            last_raw = txt
            if not txt:
                last_err = "模型返回空"
                continue
            if part == "skeleton":
                miss = [h for h in VOLUME_OUTLINE_SECTIONS[:3] if h not in txt]
                if miss:
                    last_err = "骨架缺段：" + "、".join(miss)
                    continue
                # 阶段I2：骨架先过卷纲自洽机检（章号越界/计数不一致/人名错字），
                # 不合格当场触发本轮重试，避免后面 5 次调用白写。
                sk_report = validate_book_consistency(
                    core=core, arc_md="", outline_md="", volume_md=txt,
                    chapter_count=chapter_count, check_arc=False,
                )
                blocking = sk_report["p1"] + [
                    i for i in sk_report["p2"] if i.get("code") == "name_typo"
                ]
                if blocking:
                    last_err = "骨架一致性机检不通过：" + format_issues(blocking)
                    continue
            else:
                # idx=2 stage_design -> sections[3]；idx=3 interface -> sections[4]；… idx=6 rules -> sections[7]
                want_heading = VOLUME_OUTLINE_SECTIONS[idx + 1]
                if want_heading not in txt:
                    last_err = f"本轮必须且只能写「{want_heading}」，上次输出缺这个标题"
                    continue
            used_model = str(rr.get("model") or "")
            accepted = True
            break
        if not accepted or not txt:
            raise ValueError(f"book_volume_outline[{part}] 输出不合格：{last_err or '空输出'}")
        parts.append(txt)
        models.append(used_model)
        part_stats.append({"part": part, "han": _han_count(txt), "chars": len(txt)})
        hooks.progress("world", 21 + idx,
                       f"第 1 卷卷纲 {idx}/{len(_VOLUME_PARTS)}：{part_name}（{_han_count(txt)} 汉字）")
    merged = _merge_volume_parts(parts)
    problem = _volume_outline_problem(merged)
    if problem:
        raise ValueError(problem)
    merged_report = validate_book_consistency(
        core=core, arc_md="", outline_md=world.get("outline_md", ""),
        volume_md=merged, chapter_count=chapter_count, check_arc=False,
    )
    if merged_report["p1"]:
        raise ValueError("卷纲一致性机检未通过：" + format_issues(merged_report["p1"]))
    return {
        "text": merged,
        "model": next((m for m in reversed(models) if m), ""),
        "models": models,
        "han": _han_count(merged),
        "chars": len(merged),
        "chapter_count": chapter_count,
        "parts": part_stats,
    }
_PLACEHOLDER_NAME_RE = re.compile(
    r"^(新书(实验|测试|试写|稿|本|名)?|未命名|未定|待定|无题|新建小说|新小说|小说|测试书?|占位名?)"
    r"([\s_\-·]*[0-9A-Za-z一二三四五六七八九十]*)?$"
)


def _slugify_book_name(name: str) -> str:
    """与 routers/books.py::_slug 同口径，保证目录名与建书时一致。"""
    s = _SLUG_RE.sub("_", str(name or "").strip())
    return s.strip("_") or "book"


def _is_placeholder_book_name(name: str) -> bool:
    """判断是否占位书名（空 / 新书 / 未命名 / 新书实验 等）。"""
    n = str(name or "").strip()
    if not n:
        return True
    return bool(_PLACEHOLDER_NAME_RE.match(n))


async def _maybe_rename_book_from_title(session, book, core_title: str, force: bool = False) -> dict:
    """阶段28 缺口④：一键开书时用核心卡生成的 title 覆盖占位书名。

    - 占位名（或显式 auto_name=True）才覆盖，用户自己起的真书名不动；
    - 目录真源与 DB 同步：旧目录 rename 到新 slug，book.name/slug/content_root 一起改；
    - 失败时回滚目录移动并抛错，绝不只改一半。
    """
    old_name = str(getattr(book, "name", "") or "")
    new_title = str(core_title or "").strip()
    if not (force or _is_placeholder_book_name(old_name)):
        return {"renamed": False, "reason": "keep_user_name", "name": old_name}
    if not new_title or _is_placeholder_book_name(new_title):
        return {"renamed": False, "reason": "core_title_placeholder", "name": old_name}
    if new_title == old_name:
        return {"renamed": False, "reason": "same_name", "name": old_name}

    from sqlalchemy import select

    old_slug = str(getattr(book, "slug", "") or "")
    old_root = Path(book.content_root)
    base_slug = _slugify_book_name(new_title)
    new_slug = base_slug
    owner_id = getattr(book, "owner_id", "")
    bid = getattr(book, "id", "")
    while True:
        hit = (await session.execute(
            select(Book).where(Book.owner_id == owner_id, Book.slug == new_slug)
        )).scalar_one_or_none()
        if hit is None or getattr(hit, "id", None) == bid:
            break
        new_slug = f"{base_slug}_{str(bid)[-4:] or 'x'}"
        if new_slug == base_slug:
            new_slug = f"{base_slug}_2"
        # 若带后缀还撞（极罕见），换后缀再试
        base_slug = new_slug + "x"

    new_root = old_root.parent / new_slug
    moved = False
    if new_slug != old_slug and old_root.exists() and old_root.resolve() != new_root.resolve():
        if new_root.exists():
            # 目标目录已存在（历史残留 / 并发），不硬覆盖，保持原名不重命名目录
            return {"renamed": False, "reason": "target_exists", "name": old_name}
        old_root.rename(new_root)
        moved = True

    book.name = new_title
    book.slug = new_slug
    book.content_root = str(new_root)
    try:
        await session.commit()
        try:
            await session.refresh(book)
        except Exception:  # noqa: BLE001
            pass
    except Exception:
        if moved and new_root.exists() and not old_root.exists():
            new_root.rename(old_root)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    return {"renamed": True, "from": old_name, "to": new_title,
            "old_slug": old_slug, "new_slug": new_slug, "moved_dir": moved}


def _degraded_entry(node: str, reason: str, raw_path: str) -> dict:
    """阶段K（G-01）：降级但不静默——每个被跳过的节点都留一条可回传记录。

    主设计不变：节点校验失败仍不阻断开书；但必须把「哪个节点 / 为什么 / 原始输出备查路径 / 时间」
    写进任务结果 degraded[]，不再只藏在 hooks 进度文本里。
    """
    return {
        "node": str(node or ""),
        "reason": str(reason or "")[:300],
        "raw_path": str(raw_path or ""),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


async def run(payload: dict, hooks) -> dict:
    """worker runner：核心卡 → 世界观/卷纲 → 第 1 章卡 → 第 1 章正文/质检/采纳。"""
    book_id = str(payload.get("book_id") or "")
    user_id = str(payload.get("user_id") or "")
    premise = str(payload.get("premise") or "").strip()
    degraded: list[dict] = []
    if not book_id or not user_id:
        return {"_failed": True, "error": "一键开书缺 book_id/user_id"}

    factory = get_session_factory()
    async with factory() as session:
        book = (await session.get(Book, book_id))
        user = (await session.get(User, user_id))
        if book is None:
            return {"_failed": True, "error": "小说不存在"}
        if user is None:
            return {"_failed": True, "error": "用户不存在"}

        # 阶段E：停在 check 的一键开书任务，作者点「继续」后直接从 check 接着跑
        # （开书材料与第 1 章草稿已落盘，不重跑前面的材料生成）。
        if str(payload.get("_resume_from_pause") or "") == "check":
            from server.routers.production import _async_generate

            return await _async_generate({
                "book_id": book_id,
                "user_id": user_id,
                "chapter": 1,
                "instruction": "",
                "idem_key": f"bootstrap:{book_id}:ch01",
                "auto_apply": True,
                "repair_rounds": 2,
                "expand_short": True,
                "scene_sim": True,
                "pause_at": payload.get("pause_at") or [],
                "_resume_from_pause": "check",
                "_resume_draft": payload.get("_resume_draft") or "",
                "_resume_of": payload.get("_resume_of") or "",
            }, hooks)

        llm_service.set_user_context(user.id)
        llm_service.set_book_context(book_id)
        ready = await llm_service.generation_readiness(user.id, "writer")
        if not ready.get("ready"):
            return {"_failed": True, "code": "NO_MODEL", "error": ready.get("hint")}
        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消"}

        writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
        qc_model = await llm_service.resolve_model_for_role(user.id, "qc")

        # 2026-12-09 加：节点执行器（记录/评审/产出校验），已抽到 node_runner.py
        # 阶段H：run() 改为读 workflow 模板驱动（engine/workflows/book_bootstrap.json），
        # 节点顺序/契约/出口/评审回流/进度配置都来自模板数据，行为与原写死逻辑一致。
        from server.services.node_contract import load_workflow
        from server.services.node_runner import NodeRunner, ensure_task_nodes

        workflow = load_workflow("book_bootstrap")
        _task_id = str(getattr(hooks, "task_id", "") or payload.get("task_id") or "")
        _runner = NodeRunner(
            book_id=book_id, hooks=hooks, qc_model=qc_model,
            chat=llm_service._chat, get_prompt=get_prompt,
            cancel_check=hooks.cancelled,
            workflow=workflow, task_id=_task_id,
        )
        _record = _runner.record
        _check_outputs = _runner.check_outputs
        _review_node = _runner.review
        if _task_id:
            try:
                await ensure_task_nodes(session, _task_id, book_id=book_id, workflow=workflow)
                await session.commit()
            except Exception:  # noqa: BLE001 - 节点表初始化失败不阻断开书
                await session.rollback()

        def _node_progress(node_id: str, *, step: str, pct: int, note: str) -> None:
            """进度配置也读模板（缺省用调用方给的兜底值）。"""
            spec = workflow.node(node_id)
            pg = (spec.progress if spec else {}) or {}
            hooks.progress(
                str(pg.get("step") or step),
                int(pg["pct"]) if pg.get("pct") is not None else pct,
                str(pg.get("note") or note),
            )

        _node_progress("core", step="bootstrap", pct=6, note="定书名、主角、核心冲突…")
        hooks.checkpoint({"stage": "bootstrap", "book_id": book_id})

        core_prompt = get_prompt("book_bootstrap").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or "（作者未给一句话设定，请按书名与题材自行建立一个能写长的高概念）",
            target_words=str(book.target_words or 200000),
        )
        r1 = llm_service._chat(
            "writer",
            [{"role": "user", "content": core_prompt}],
            max_tokens=6000,
            timeout=300,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r1.get("ok"):
            return {"_failed": True, "error": str(r1.get("error") or "核心卡模型调用失败")}
        raw_core = llm_service.parse_json_loose(r1.get("text") or "")
        if not isinstance(raw_core, dict):
            raw_path = _save_raw(book, "core", r1.get("text") or "")
            preview = (r1.get("text") or "")[:600].replace("\n", " ")
            return {"_failed": True, "error": f"核心卡没有返回合法 JSON（长度 {len(r1.get('text') or '')}，raw={raw_path}；前 600 字：{preview}）"}

        # 核心卡之后、角色卡之前：风格范式还没落盘，但同一份模板可以先用；
        # 写盘后 `write_core` 会把同一份写到 bible/风格范式.md，后续节点从这里读回。
        style_contract = render_style_contract(book.style or "")

        # 核心卡与角色卡拆成两次短调用：单次 JSON 越长，越容易在 characters 中途截断。
        hooks.progress("bootstrap", 12, "核心已定；生成角色声纹与第 1 章种子…")
        cast_prompt = get_prompt("book_cast").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract,
            premise=premise or "（作者未给一句话设定，请按书名与题材建立一个能写长的高概念）",
            setting=_text(raw_core.get("setting")) or "（核心卡未给世界一句话，按书名与设定补一条能逼主角做选择的规则）",
            protagonist=json.dumps(raw_core.get("protagonist") or {}, ensure_ascii=False, indent=2),
        )
        r1b = llm_service._chat(
            "writer",
            [{"role": "user", "content": cast_prompt}],
            max_tokens=16000,
            timeout=420,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r1b.get("ok"):
            # 旧格式核心卡可能已自带 characters / chapter_seed；有就继续，没有才失败。
            if not (isinstance(raw_core.get("characters"), list) and raw_core.get("characters")):
                return {"_failed": True, "error": str(r1b.get("error") or "角色卡模型调用失败")}
            raw_cast = {}
        else:
            raw_cast = llm_service.parse_json_loose(r1b.get("text") or "")
            if not isinstance(raw_cast, dict):
                raw_path = _save_raw(book, "cast", r1b.get("text") or "")
                preview = (r1b.get("text") or "")[:600].replace("\n", " ")
                return {"_failed": True, "error": f"角色卡没有返回合法 JSON（长度 {len(r1b.get('text') or '')}，raw={raw_path}；前 600 字：{preview}）"}

        merged = dict(raw_core)
        merged.update(raw_cast or {})
        try:
            core = _normalize_core(merged)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡不完整：{e}"}

        # 阶段28 缺口④：占位书名 / auto_name=True → 用核心卡 title 改名，DB 与目录同步。
        rename_info = {"renamed": False}
        try:
            rename_info = await _maybe_rename_book_from_title(
                session, book, str(core.get("title") or ""),
                force=bool(payload.get("auto_name")),
            )
            if rename_info.get("renamed"):
                hooks.progress("bootstrap", 13,
                               f"书名按核心卡改为《{rename_info.get('to')}》（原占位「{rename_info.get('from')}」）")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"书名/目录改名失败：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（核心卡写盘前）"}
        try:
            core_files = write_core(book, core)
            _check_outputs("core", list(core_files))
            _record("core", True, list(core_files),
                    summary=f"书名《{core.get('title')}》；主角 {str((core.get('protagonist') or {}).get('name') or '')}"
                            + (f"；改名《{rename_info.get('from')}》→《{rename_info.get('to')}》"
                               if rename_info.get("renamed") else ""))
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡写盘失败：{e}"}

        style_contract = read_style_contract(book.content_root) or style_contract
        _node_progress("world", step="world", pct=20,
                       note="核心卡已落盘；生成世界观、口径表与第 1 卷卷纲…")
        hooks.checkpoint({"stage": "world", "book_id": book_id, "files": sorted(core_files)})

        world_prompt = get_prompt("book_world").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract,
            premise=premise or core["chapter_seed"]["opening_event"],
            setting=core["setting"],
            protagonist=json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
            chapter_count=str(_volume_chapter_count(book)),
        )
        r2 = llm_service._chat(
            "writer",
            [{"role": "user", "content": world_prompt}],
            max_tokens=12000,
            timeout=360,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r2.get("ok"):
            return {"_failed": True, "error": str(r2.get("error") or "世界观模型调用失败")}
        world_text = r2.get("text") or ""
        raw_world = llm_service.parse_json_loose(world_text)
        try:
            world = _normalize_world(raw_world if isinstance(raw_world, dict) and raw_world.get("worldview_md")
                                     else world_text)
        except Exception as e:  # noqa: BLE001
            raw_path = _save_raw(book, "world", world_text)
            preview = world_text[:600].replace("\n", " ")
            return {"_failed": True, "error": f"世界观不完整：{e}（raw={raw_path}；前 600 字：{preview}）"}

        # 阶段I：卷纲从 book_world 拆出，独立 prompt 分 6 次调用（骨架①②③ + ④⑤⑥⑦⑧ 各一次）。
        # 旧格式（书级材料自带 volume_md）仅作为兼容兜底；新生成优先独立卷纲。
        legacy_volume = str(world.get("volume_md") or "").strip()
        volume_info: dict = {}
        try:
            volume_info = _generate_volume_outline(
                book, core, world, style_contract,
                premise or core["chapter_seed"]["opening_event"], writer_model, hooks,
            )
            world["volume_md"] = volume_info["text"]
            hooks.progress("world", 28, f"第 1 卷卷纲已分步生成：{volume_info['han']} 汉字（{volume_info['chapter_count']} 章）")
            hooks.checkpoint({"stage": "volume_outline", "book_id": book_id,
                              "han": volume_info["han"], "parts": volume_info["parts"]})
        except Exception as e:  # noqa: BLE001
            if legacy_volume:
                world["volume_md"] = legacy_volume
                hooks.progress("world", 28,
                               f"独立卷纲未合格，沿用书级材料里的旧卷纲：{str(e)[:60]}")
            else:
                _save_raw(book, "volume_outline_fail", str(e))
                return {"_failed": True, "error": f"第 1 卷卷纲生成失败：{e}"}

        # 阶段I2：书级一致性机检（卷弧覆盖 1..N / 章号不越界 / 节奏密度自洽 / 人名错字）。
        # P1 直接拦下，不再把错稿写进后续故事线与第 1 章章纲卡。
        book_chapter_count = int(volume_info.get("chapter_count") or _volume_chapter_count(book))
        consistency_report = validate_book_consistency(
            core=core,
            arc_md=world.get("arc_md", ""),
            outline_md=world.get("outline_md", ""),
            volume_md=world.get("volume_md", ""),
            chapter_count=book_chapter_count,
        )
        if consistency_report["p1"]:
            _save_raw(book, "book_consistency_fail",
                      json.dumps(consistency_report, ensure_ascii=False, indent=1))
            return {
                "_failed": True,
                "error": "书级材料一致性机检未通过（P1）："
                         + format_issues(consistency_report["p1"]),
            }
        if consistency_report["p2"]:
            hooks.progress("world", 29,
                           "书级材料一致性提示（P2）：" + format_issues(consistency_report["p2"]))

        # 阶段Z1：书级命名纪年提示（P2，不阻断）——书内用虚构纪年时，口径表/价目道具/世界观等
        # 命名不得夹带真实朝代或纪年词（阶段Y 实证：架空「宁和」书里物件叫「民国座钟」→ 正文纪年打架）。
        try:
            era_naming = check_world_era_naming(world)
        except Exception:  # noqa: BLE001
            era_naming = []
        if era_naming:
            hooks.progress("world", 29,
                           "书级命名纪年提示（P2）：" + "；".join(str(i.get("detail") or "")
                                                              for i in era_naming[:3]))

        hooks.progress("world", 29, "书级材料已生成；正在压结构化世界图谱…")
        hooks.checkpoint({"stage": "graph", "book_id": book_id})

        def _graph_part(prompt_name: str, stage: str, validator, **vars_) -> dict:
            """一块一块生成：单次输出短、校验失败只重试这一块，不拖垮整本开书。"""
            prompt = get_prompt(prompt_name).render(**vars_)
            last_error, last_raw, raw_path = "", "", ""
            for attempt in (1, 2):
                body = prompt if attempt == 1 else (
                    prompt
                    + "\n\n## 上次输出不合格（只修下面列出的问题，重新输出完整 JSON）\n"
                    + last_error
                    + "\n\n## 上次输出（供你对照，不要照抄错误）\n"
                    + last_raw[:4000]
                    + "\n\n只输出修好的完整 JSON，不要解释。"
                )
                rr = llm_service._chat(
                    "writer",
                    [{"role": "user", "content": body}],
                    max_tokens=3000,
                    timeout=240,
                    model=writer_model,
                    cancel_check=hooks.cancelled,
                )
                if not rr.get("ok"):
                    last_error = str(rr.get("error") or "模型调用失败")
                    last_raw = rr.get("text") or ""
                    if attempt == 2:
                        raw_path = _save_raw(book, f"{stage}_fail", last_raw)
                        raise RuntimeError(f"{stage} 模型调用失败：{last_error}")
                    continue
                raw = rr.get("text") or ""
                try:
                    return validator(llm_service.parse_json_loose(raw))
                except Exception as e:  # noqa: BLE001
                    last_error, last_raw = str(e), raw
                    raw_path = _save_raw(book, f"{stage}_try{attempt}", raw)
            raise ValueError(f"{stage} 不合格：{last_error}（raw={raw_path}）")

        base = {
            "name": book.name,
            "genre": book.genre or "（未指定）",
            "style": book.style or "（未指定）",
            "setting": core["setting"],
            "protagonist": json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            "characters": json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            "worldview_md": world["worldview_md"],
            "canon_md": world["canon_md"],
            "volume_md": world["volume_md"],
        }
        graph = {}
        try:
            graph.update(_graph_part("book_world_graph_power", "world_graph_power",
                                     _check_graph_power, **base))
            forces_part = _graph_part("book_world_graph_forces", "world_graph_forces",
                                      _check_graph_forces, **base)
            graph.update(forces_part)
            force_names = {_text(f.get("name")) for f in forces_part["forces"] if _text(f.get("name"))}
            forces_json = json.dumps(
                [{"name": _text(f.get("name")), "type": _text(f.get("type"))}
                 for f in forces_part["forces"]], ensure_ascii=False, indent=1)
            places_part = _graph_part("book_world_graph_places", "world_graph_places",
                                      lambda pkg: _check_graph_places(pkg, force_names),
                                      forces_json=forces_json, **base)
            graph.update(places_part)
            graph = _normalize_graph(graph)
        except Exception as e:  # noqa: BLE001
            # 2026-12-09 改：图谱不合格不再整体失败。
            # 六块书级材料（世界观/口径表/总纲/卷纲/卷弧/时间线）已经生成成功，
            # 那是这次开书最贵的一次调用产物；图谱是可后补的（canon_sync / outline_roll 都会碰），
            # 六块是不可再生的。降级策略：保存六块，图谱留空，把失败原因落盘备查。
            raw_path = _save_raw(book, "world_graph_fail", f"世界图谱未合格：{e}")
            degraded.append(_degraded_entry("world_graph", str(e), raw_path))
            graph = {}
            hooks.progress("world", 26, f"世界图谱未合格，已保留六块书级材料；图谱待补（{str(e)[:60]}）")

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（世界观写盘前）"}
        try:
            world_files = write_world(book, world, graph)
            _check_outputs("world", list(world_files))
            _record("world", True, list(world_files),
                    summary=f"七块书级材料；图谱 {'有' if graph else '降级（无图谱）'}")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"世界观写盘失败：{e}"}

        # ---------- 故事线 + 信息悬念地图（2026-12-09 新增）----------
        # 位置：world 落盘之后、章纲卡之前。理由：章纲卡要引用故事线节点，
        # 而故事线又要靠卷纲弧表定位章号。
        _node_progress("storyline", step="storyline", pct=30,
                       note="书级材料已落盘；生成故事线节点…")

        def _call_txt(prompt_id: str, max_tokens: int = 8000, timeout: int = 300, **kw) -> str:
            """跑一次模型拿纯文本；失败重试 1 次。"""
            last = ""
            for attempt in (1, 2):
                pr = get_prompt(prompt_id).render(**kw)
                rr = llm_service._chat("writer", [{"role": "user", "content": pr}],
                                       max_tokens=max_tokens, timeout=timeout,
                                       model=writer_model, cancel_check=hooks.cancelled)
                if rr.get("ok") and (rr.get("text") or "").strip():
                    return rr.get("text") or ""
                last = str(rr.get("error") or "模型返回空")
            raise ValueError(f"{prompt_id} 模型调用失败：{last}")

        story_md = ""
        first_story_md = ""
        first_story_blocks: dict[str, list[dict]] = {}
        first_story_files: dict = {}
        first_n = 0
        try:
            raw_story = _call_txt(
                "book_storyline", max_tokens=16000, timeout=420,
                name=book.name,
                genre=book.genre or "（未指定）",
                style=book.style or "（未指定）",
                premise=premise or core["chapter_seed"]["opening_event"],
                worldview=world["worldview_md"],
                volume=world["volume_md"],
                arc=world["arc_md"],
                characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
                chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
            )
            story_blocks = _parse_storyline_text(raw_story)
            _check_storyline(story_blocks, require_extended=True)
            story_files = write_storyline(book, story_blocks)
            final_story_blocks = story_blocks
            first_story_blocks = story_blocks
            first_story_files = story_files
            first_story_md = _storyline_markdown(story_blocks)
            first_n = sum(len(v) for v in story_blocks.values())
            _check_outputs("storyline", list(story_files))
            _old_n = len(getattr(story_files, "removed", []) or [])
            _record("storyline", True, list(story_files),
                    summary=f"{first_n} 个节点"
                            + (f"；清理旧节点 {_old_n} 个" if _old_n else ""))

            # 2026-12-09 加：故事线评审（对标官方「故事线评审」节点）
            # 注意：这里必须现场生成评审内容——story_md 在 try 块末尾才赋值，
            # 早调用会传空字符串（2026-12-09 实跑踩过：评审报"提交内容为空"）。
            _rv = _review_node("storyline", "故事线节点",
                               _storyline_markdown(story_blocks), attempt=1)
            # 阶段H：评审退回后的去向读模板 exits（storyline:review 修改 → storyline）
            _retry_target = workflow.exit_target("storyline:review", str(_rv.get("exit") or ""))
            if str(_rv.get("exit") or "") == "修改" and _retry_target == "storyline":
                hooks.progress("storyline", 30, f"故事线评审退回，重做一次：{str(_rv.get('summary'))[:50]}")
                # 阶段O：重做稿必须先在内存里通过解析+硬校验，再覆盖磁盘；
                # 任何一步失败都回退保留首次通过版 story_blocks/story_md，不再置空。
                try:
                    raw_story2 = _call_txt(
                        "book_storyline", max_tokens=16000, timeout=420,
                        name=book.name, genre=book.genre or "（未指定）", style=book.style or "（未指定）",
                        premise=premise or core["chapter_seed"]["opening_event"],
                        worldview=world["worldview_md"], volume=world["volume_md"], arc=world["arc_md"],
                        characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
                        chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
                    )
                    sb2 = _parse_storyline_text(raw_story2)
                    _check_storyline(sb2, require_extended=True)
                    story_files = write_storyline(book, sb2)
                    final_story_blocks = sb2
                    n_story2 = sum(len(v) for v in sb2.values())
                    _old_n2 = len(getattr(story_files, "removed", []) or [])
                    _record("storyline", True, list(story_files),
                            summary=f"评审退回后重做：{n_story2} 个节点"
                                    + (f"；清理旧节点 {_old_n2} 个" if _old_n2 else ""), attempt=2)
                    # 重做稿也要过评审；attempt=2 时 parse_review 会强制改判通过，
                    # 避免评审-重做无限循环，同时把二次评审写进节点链。
                    _rv2 = _review_node("storyline", "故事线节点",
                                        _storyline_markdown(sb2), attempt=2)
                    if _rv2.get("exit") == "修改":
                        hooks.progress("storyline", 30,
                                       f"故事线二次评审仍退回，按重做稿继续：{str(_rv2.get('summary'))[:50]}")
                except Exception as e2:  # noqa: BLE001
                    raw_path = _save_raw(book, "storyline_fail",
                                         f"评审退回后重做稿不合格，已回退到上一版（{first_n} 个节点）：{e2}")
                    degraded.append(_degraded_entry(
                        "storyline",
                        f"重做稿不合格，已回退到上一版（评审前首次通过版，{first_n} 个节点）：{e2}",
                        raw_path,
                    ))
                    final_story_blocks = first_story_blocks
                    story_files = first_story_files
                    hooks.progress("storyline", 30,
                                   f"故事线重做稿未合格，已回退保留上一版（{first_n} 个节点；{str(e2)[:50]}）")
            story_md = _storyline_markdown(final_story_blocks)
            n_story = sum(len(v) for v in final_story_blocks.values())
        except Exception as e:  # noqa: BLE001
            # 故事线首次生成失败不阻断开书（同图谱降级策略）：留 raw 备查，继续往下走。
            raw_path = _save_raw(book, "storyline_fail", str(e))
            if first_story_md:  # 首次已通过，后续意外异常也回退保留上一版，不置空
                degraded.append(_degraded_entry(
                    "storyline",
                    f"重做/评审异常，已回退到上一版（评审前首次通过版，{first_n} 个节点）：{e}",
                    raw_path,
                ))
                final_story_blocks = first_story_blocks
                story_files = first_story_files
                story_md = first_story_md
                n_story = first_n
                hooks.progress("storyline", 30,
                               f"故事线后续异常，已回退保留上一版（{first_n} 个节点；{str(e)[:50]}）")
            else:
                degraded.append(_degraded_entry("storyline", str(e), raw_path))
                story_files = {}
                n_story = 0
                story_md = ""
                _record("storyline", False, [],
                        summary="故事线首次未合格，已降级跳过", error=str(e)[:200])
                try:
                    _record("storyline:review", False, [],
                            summary="故事线上游未生成，评审跳过", error=str(e)[:200])
                except Exception:  # noqa: BLE001 - 节点记录失败不阻断开书
                    pass
                hooks.progress("storyline", 30, f"故事线未合格，已跳过（{str(e)[:60]}）")

        # 阶段I2：故事线也纳入人名错字机检（P2 只提示，不阻断开书）。
        try:
            consistency_report = validate_book_consistency(
                core=core,
                arc_md=world.get("arc_md", ""),
                outline_md=world.get("outline_md", ""),
                volume_md=world.get("volume_md", ""),
                chapter_count=book_chapter_count,
                story_md=story_md,
            )
        except Exception as e:  # noqa: BLE001
            consistency_report["story_name_check_error"] = str(e)[:160]

        _node_progress("suspense", step="suspense", pct=31,
                       note=f"故事线 {n_story} 个节点；生成信息悬念地图…")
        try:
            raw_susp = _call_txt(
                "book_suspense",
                name=book.name,
                genre=book.genre or "（未指定）",
                style=book.style or "（未指定）",
                premise=premise or core["chapter_seed"]["opening_event"],
                worldview=world["worldview_md"],
                volume=world["volume_md"],
                storyline=story_md or "（故事线缺失，按卷纲弧表自行排章）",
                characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            )
            susp_pkg = _parse_suspense_text(raw_susp)
            _check_suspense(susp_pkg)
            susp_files = write_suspense(book, susp_pkg)
            _check_outputs("suspense", list(susp_files))
            _record("suspense", True, list(susp_files), summary="信息悬念地图四块齐")
            susp_md = (Path(book.content_root) / "canon" / "信息悬念地图.md").read_text(encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            raw_path = _save_raw(book, "suspense_fail", str(e))
            degraded.append(_degraded_entry("suspense", str(e), raw_path))
            susp_files = {}
            susp_md = ""
            _record("suspense", False, [], summary="信息悬念地图未合格，已降级跳过", error=str(e)[:200])
            hooks.progress("suspense", 31, f"悬念地图未合格，已跳过（{str(e)[:60]}）")

        # ---------- 伏笔五段式（2026-12-09 新增）----------
        # 依赖故事线 + 悬念地图（知道哪些必须扣留，才知道伏笔能埋多深）。
        _node_progress("foreshadow", step="foreshadow", pct=31, note="生成伏笔五段式…")
        try:
            raw_fore = _call_txt(
                "book_foreshadow",
                name=book.name,
                genre=book.genre or "（未指定）",
                style=book.style or "（未指定）",
                premise=premise or core["chapter_seed"]["opening_event"],
                worldview=world["worldview_md"],
                volume=world["volume_md"],
                storyline=story_md or "（故事线缺失）",
                suspense_map=susp_md or "（悬念地图缺失）",
                characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            )
            fore_pkg = _parse_foreshadow_text(raw_fore)
            _check_foreshadow(fore_pkg)
            fore_files = write_foreshadow(book, fore_pkg)
            _check_outputs("foreshadow", list(fore_files))
            _record("foreshadow", True, list(fore_files),
                    summary=f"{len(fore_pkg['items'])} 条五段式伏笔")
        except Exception as e:  # noqa: BLE001
            raw_path = _save_raw(book, "foreshadow_fail", str(e))
            degraded.append(_degraded_entry(
                "foreshadow",
                f"五段式伏笔未合格，已降级；由章纲卡兜底生成基础伏笔（canon/foreshadow.json + canon/伏笔.md）：{e}",
                raw_path,
            ))
            fore_files = {}
            # 阶段O：章纲卡会兜底写 canon/foreshadow.json + canon/伏笔.md（简单格式，非五段式）。
            # 节点统一记为 done（带降级说明），不再留在 todo 造成“todo 但盘上有文件”的悬挂态。
            _record("foreshadow", True, ["canon/foreshadow.json", "canon/伏笔.md"],
                    summary="五段式未合格，已降级；由章纲卡兜底基础伏笔（非五段式）")
            hooks.progress("foreshadow", 31,
                           f"伏笔五段式未合格，已降级；将由章纲卡兜底基础伏笔（{str(e)[:60]}）")

        _node_progress("card", step="plan", pct=32,
                       note="书级材料已落盘；生成第 1 章章纲卡…")
        hooks.checkpoint({"stage": "plan", "book_id": book_id,
                          "files": sorted(core_files) + sorted(world_files)
                          + sorted(story_files) + sorted(susp_files) + sorted(fore_files)})

        card_prompt = get_prompt("chapter_bootstrap").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=read_style_contract(book.content_root) or "（本书风格范式未提供；按风格名执行）",
            premise=premise or core["chapter_seed"]["opening_event"],
            worldview=world["worldview_md"],
            canon=world["canon_md"],
            volume=world["volume_md"] + "\n\n" + world["arc_md"],
            protagonist=json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        )
        r3 = llm_service._chat(
            "writer",
            [{"role": "user", "content": card_prompt}],
            max_tokens=6000,
            timeout=240,
            model=writer_model,
            cancel_check=hooks.cancelled,
        )
        if not r3.get("ok"):
            return {"_failed": True, "error": str(r3.get("error") or "章纲卡模型调用失败")}
        raw_card = llm_service.parse_json_loose(r3.get("text") or "")
        if not isinstance(raw_card, dict):
            raw_path = _save_raw(book, "card", r3.get("text") or "")
            preview = (r3.get("text") or "")[:600].replace("\n", " ")
            return {"_failed": True, "error": f"章纲卡没有返回合法 JSON（长度 {len(r3.get('text') or '')}，raw={raw_path}；前 600 字：{preview}）"}
        try:
            card = _normalize_card(raw_card, core)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"章纲卡不完整：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（章纲卡写盘前）"}
        try:
            card_files = write_card(book, card)
            _check_outputs("card", list(card_files))
            # 阶段28 缺口①：章纲卡落盘后把章纲卡提到的数字并进 canon/numbers.json；
            # 失败不阻断（world 阶段已落过一份合法空骨架/价目骨架）。
            try:
                write_numbers_skeleton(book, world, card)
            except Exception as e:  # noqa: BLE001
                hooks.progress("card", 42, f"数字骨架补充失败（保留世界阶段骨架）：{str(e)[:60]}")
            _record("card", True, list(card_files),
                    summary=f"第 1 章《{card.get('chapter_title')}》")

            # 2026-12-09 加：章纲卡评审（12 维度是否真的写了、能不能照着写）
            _card_txt = str(card.get("chapter_card_md") or "")
            # 2026-12-20 阶段Q（方案1/2）：章纲卡声纹/硬规则段口气指令机检（P2，不阻断）。
            _card_tone_leaks = check_tone_leaks(chapter_card_md=_card_txt)
            if _card_tone_leaks:
                consistency_report["issues"].extend(_card_tone_leaks)
                consistency_report["p2"].extend(_card_tone_leaks)
                hooks.progress("card", 42,
                               f"章纲卡声纹告警（P2）：{_card_tone_leaks[0]['message'][:60]}")
            # 2026-12-20 阶段U：第1章设计机检（三条 P2 告警，不阻断）——
            # 大兑现章不得纯被夺 / 第1章要有主角做成 / 第1章同场至少 2 个具名角色。
            _ch1_cast = [
                c.get("name") for c in (card.get("chapter_cast") or [])
                if isinstance(c, dict) and c.get("name")
            ]
            _ch1_known = [
                str(c.get("name")).strip()
                for c in ([core.get("protagonist")] + list(core.get("characters") or []))
                if isinstance(c, dict) and c.get("name")
            ]
            _ch1_design = check_chapter1_design(
                volume_md=world.get("volume_md", ""),
                chapter_card_md=_card_txt,
                chapter1_cast=_ch1_cast,
                known_names=_ch1_known,
            )
            if _ch1_design:
                consistency_report["issues"].extend(_ch1_design)
                consistency_report["p2"].extend(_ch1_design)
                hooks.progress("card", 42,
                               f"第1章设计告警（P2）：{format_issues(_ch1_design)}")
            # 阶段V（V5）：章末钩子机检（第三节停在收束动作 → P2，不阻断）。
            _hook_issues = check_card_hook(_card_txt)
            if _hook_issues:
                consistency_report["issues"].extend(_hook_issues)
                consistency_report["p2"].extend(_hook_issues)
                hooks.progress("card", 42,
                               f"章末钩子告警（P2）：{format_issues(_hook_issues)}")
            _rv2 = _review_node("card", "第 1 章章纲卡", _card_txt, attempt=1)
            _card_exit = str(_rv2.get("exit") or "")
            _card_target = workflow.exit_target("card:review", _card_exit)
            # 现有行为：章纲卡评审修改只记录提示，出口仍去 draft（见模板 card:review）
            if _card_exit == "修改" and _card_target == "draft":
                hooks.progress("card", 42, f"章纲卡评审退回（草稿已落盘，继续生成正文）：{str(_rv2.get('summary'))[:46]}")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"章纲卡写盘失败：{e}"}

        # 书级/章级 canon 文件已经落盘，但资产面板读的是 DB 索引。
        # 这里不建索引，一键开书后“设定/角色/悬念”会全是 0（2026-12-07 实拍）。
        try:
            from server.services.canon_sync import sync_assets

            assets_sync = await sync_assets(session, book)
        except Exception as e:  # noqa: BLE001
            assets_sync = {"ok": False, "error": str(e)[:300]}

        hooks.progress("card", 42, "章纲卡已落盘；开始写第 1 章…")
        hooks.checkpoint({"stage": "card", "book_id": book_id,
                          "files": sorted(card_files), "assets_sync": assets_sync})

    # 复用现有生成/质检/采纳链路：不重复实现 gates，也不绕过 P1 阻断。
    from server.routers.production import _async_generate

    gen = await _async_generate({
        "book_id": book_id,
        "user_id": user_id,
        "chapter": 1,
        "instruction": "",
        "idem_key": f"bootstrap:{book_id}:ch01",
        "auto_apply": True,
        "repair_rounds": 2,
        "expand_short": True,
        # 2026-12-13：默认走多角色场景模拟（MiroFish 路线），
        # 对白由角色 agent 出、叙述者合成；单写手不再是一键开书主路径。
        "scene_sim": True,
        "pause_at": payload.get("pause_at") or [],
    }, hooks)
    if isinstance(gen, dict) and gen.get("_failed"):
        gen["degraded"] = degraded
        return gen
    if isinstance(gen, dict) and gen.get("_paused"):
        gen["degraded"] = degraded
        return gen
    gen = dict(gen or {})
    gen["degraded"] = degraded
    gen["book_id"] = book_id
    seeded = {}
    if gen.get("auto_apply_blocked") and gen.get("draft"):
        try:
            seeded = await _seed_blocked_chapter(
                session, book_id, 1, str(gen["draft"]), Path(book.content_root),
                str(card.get("chapter_title") or ""),
            )
            gen["seeded_draft"] = seeded
            gen["auto_apply_note"] = (
                str(gen.get("auto_apply_note") or "")
                + "；已把草稿写入第 1 章（status=draft），P1 未修，打开即可继续改"
            ).strip("；")
        except Exception as e:  # noqa: BLE001
            gen["seed_error"] = str(e)[:300]
    # 2026-12-09 加：draft / commit 两个节点也要留痕（它们由 _async_generate 内部完成）
    try:
        _record("draft", bool(gen.get("draft")), [str(gen.get("draft") or "")],
                summary=f"草稿 {gen.get('words') or '?'} 字；质检 {'过' if gen.get('check_pass') else '未过'}")
        _record("commit", bool(gen.get("chapter_written") or gen.get("seeded_draft")),
                ["chapters/第01章.md"],
                summary=("已采纳第 1 章" if gen.get("chapter_written")
                         else "草稿已落盘（P1 未过，未采纳）" if gen.get("seeded_draft")
                         else "未写入"))
    except Exception:  # noqa: BLE001
        pass

    # 阶段H：把节点链结果落进 node_runs 表（6 态状态机数据层）；失败不阻断开书
    if _task_id:
        try:
            from server.services.node_runner import persist_results

            async with factory() as _node_s:
                await persist_results(
                    _node_s, _task_id, _runner.results,
                    book_id=book_id, workflow=workflow,
                )
                await _node_s.commit()
        except Exception as e:  # noqa: BLE001
            gen["node_runs_error"] = str(e)[:200]

    gen["bootstrap"] = {
        # 2026-12-09 加：节点链报告（对标官方 9 agent 的 session + 交接摘要）
        "node_chain": _runner.report(),
        "title": core.get("title"),
        "book_name": book.name,
        "rename_info": rename_info,
        "logline": core.get("logline"),
        "model": r1.get("model"),
        "world_model": r2.get("model"),
        "volume_outline": volume_info or None,
        "book_consistency": consistency_report,
        "card_tone_leaks": _card_tone_leaks,
        # 阶段K（G-01）：降级但不静默；全绿场景为 []
        "degraded": degraded,
        "card_model": r3.get("model"),
        "files": sorted(core_files) + sorted(world_files) + sorted(card_files),
        "world_graph": "canon/世界观图谱.json",
        "world_graph_counts": graph.get("assessment", {}).get("counts"),
        "chapter_title": card.get("chapter_title"),
        "chapter_card": "outlines/02_章纲卡/第01章.md",
        "assets_sync": assets_sync,
    }
    return gen
