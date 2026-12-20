"""建书辅助：生成书名 / 简介候选（只返回候选，不写书稿、不改表单）。

Prompt 真源迁自 workbench-legacy/prompting/assets/generate.py 的 gen_title / gen_intro，
注册在 backend/server/prompting/prompts/book_generate_title.md 与 book_generate_intro.md。
是否采用由人在前端点选确认（T1：不自动写入）。
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from lib.models import User
from server.auth import get_current_user
from server.prompting.registry import get_prompt
from server.services import llm_service, naming_service
from server.services.llm.json_repair import strip_code_fence

router = APIRouter()

# 与迁移前 ai_helper.gen_title / gen_intro 同口径：brief 截断上限，避免长文塞进提示词
TITLE_BRIEF_MAX = 800
INTRO_BRIEF_MAX = 1500
TITLE_COUNT = 5
INTRO_COUNT = 3


class AssistTitleIn(BaseModel):
    brief: str = Field(default="", max_length=4000)
    genre: str = Field(default="", max_length=64)
    benchmark: str = Field(default="", max_length=128)


class AssistIntroIn(BaseModel):
    brief: str = Field(default="", max_length=4000)
    genre: str = Field(default="", max_length=64)


class AssistNamesIn(BaseModel):
    kind: str = Field(default="角色", max_length=16)
    genre: str = Field(default="", max_length=64)
    preference: str = Field(default="", max_length=200)
    gender: str = Field(default="", max_length=8)


_NUMBERED_RE = re.compile(r"^\s*(?:(\d+)\s*[.、．)）:：]|[①②③④⑤⑥⑦⑧⑨⑩])\s*(.+?)\s*$")
_MARKER_ONLY_RE = re.compile(r"^\s*(?:\d+\s*[.、．)）:：]|[①②③④⑤⑥⑦⑧⑨⑩])\s*$")
_WRAPPERS = "\"'“”‘’"
_TITLE_WRAPPERS = "\"'“”‘’《》"


def _clean_item(text: str, *, title: bool) -> str:
    t = (text or "").strip()
    t = t.strip(_TITLE_WRAPPERS if title else _WRAPPERS).strip()
    return t


def _numbered_blocks(text: str) -> list[str]:
    """把「1. xxx / 2. xxx」或 ①②③ 拆成条目；后续换行归入上一条。"""
    blocks: list[str] = []
    cur: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = _NUMBERED_RE.match(line)
        if m and not _MARKER_ONLY_RE.match(line):
            if cur:
                blocks.append(" ".join(cur).strip())
            cur = [m.group(2).strip()]
        elif cur:
            cur.append(line.strip())
    if cur:
        blocks.append(" ".join(cur).strip())
    return [b for b in blocks if b]


def _parse_title_candidates(raw: str, n: int = TITLE_COUNT) -> list[str]:
    text = strip_code_fence(raw or "").strip()
    if not text:
        return []
    items = _numbered_blocks(text)
    if not items:
        items = [line for line in text.splitlines() if line.strip()]
    out: list[str] = []
    for it in items:
        c = _clean_item(it, title=True)
        if not c or len(c) > 40:
            continue
        if c not in out:
            out.append(c)
        if len(out) >= n:
            break
    return out


def _parse_intro_candidates(raw: str, n: int = INTRO_COUNT) -> list[str]:
    text = strip_code_fence(raw or "").strip()
    if not text:
        return []
    items = _numbered_blocks(text)
    if len(items) < n:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        if len(paras) > len(items):
            items = paras
    out: list[str] = []
    for it in items:
        c = _clean_item(it, title=False)
        # 过滤模型可能带的引导语（如「以下是 3 版简介：」）
        if not c or len(c) < 30:
            continue
        if c not in out:
            out.append(c)
        if len(out) >= n:
            break
    if not out and len(text) >= 30:
        out = [_clean_item(text, title=False)]
    return out


def _prompt_meta(asset) -> dict:
    return {"id": asset.id, "version": asset.version, "fingerprint": asset.fingerprint}


async def _assist_call(
    user: User,
    *,
    prompt_id: str,
    user_content: str,
    max_tokens: int,
    default_temperature: float,
) -> tuple[dict, dict]:
    asset = get_prompt(prompt_id)
    llm_service.set_user_context(user.id)
    model = await llm_service.resolve_model_for_role(user.id, "assistant")
    if not model:
        model = await llm_service.resolve_model_for_role(user.id, "writer")
    temp = await llm_service.resolve_temperature_for_role(user.id, "assistant")
    r = llm_service._chat(
        "assistant",
        [
            {"role": "system", "content": asset.render()},
            {"role": "user", "content": user_content},
        ],
        max_tokens=max_tokens,
        model=model,
        temperature=temp if temp is not None else default_temperature,
    )
    if not r.get("ok"):
        raise HTTPException(status_code=502, detail=f"生成失败：{r.get('error') or '模型无返回'}")
    raw = str(r.get("text") or "")
    if not raw.strip():
        raise HTTPException(status_code=502, detail="生成失败：模型返回为空，请重试")
    return asset, {**r, "text": raw}


@router.post("/assist/title")
async def assist_title(body: AssistTitleIn, user: User = Depends(get_current_user)) -> dict:
    """根据设定/关键词生成 5 个书名候选；只返回候选，不写任何书稿或表单。"""
    brief = (body.brief or "").strip()
    if not brief:
        raise HTTPException(status_code=400, detail="请先填写一句话设定或简介，再生成书名")
    genre = (body.genre or "").strip()
    benchmark = (body.benchmark or "").strip()
    user_content = f"题材：{genre or '不限'}\n对标气质：{benchmark or '不限'}\n关键词/气质描述：\n{brief[:TITLE_BRIEF_MAX]}"
    asset, r = await _assist_call(
        user, prompt_id="book_generate_title", user_content=user_content,
        max_tokens=600, default_temperature=0.9,
    )
    candidates = _parse_title_candidates(r["text"], TITLE_COUNT)
    if not candidates:
        raise HTTPException(status_code=502, detail="生成失败：没有解析到可用书名，请重试")
    return {
        "ok": True,
        "kind": "title",
        "candidates": candidates,
        "text": r["text"],
        "model": r.get("model") or "",
        "prompt": _prompt_meta(asset),
        "note": "仅返回书名候选，未写入任何书稿；是否采用由你点选确认",
    }


@router.post("/assist/intro")
async def assist_intro(body: AssistIntroIn, user: User = Depends(get_current_user)) -> dict:
    """根据一句话设定生成 3 版简介候选；只返回候选，不写任何书稿或表单。"""
    brief = (body.brief or "").strip()
    if not brief:
        raise HTTPException(status_code=400, detail="请先填写一句话设定，再生成简介")
    genre = (body.genre or "").strip()
    user_content = f"题材：{genre or '不限'}\n设定：\n{brief[:INTRO_BRIEF_MAX]}"
    asset, r = await _assist_call(
        user, prompt_id="book_generate_intro", user_content=user_content,
        max_tokens=1600, default_temperature=0.85,
    )
    candidates = _parse_intro_candidates(r["text"], INTRO_COUNT)
    if not candidates:
        raise HTTPException(status_code=502, detail="生成失败：没有解析到可用简介，请重试")
    return {
        "ok": True,
        "kind": "intro",
        "candidates": candidates,
        "text": r["text"],
        "model": r.get("model") or "",
        "prompt": _prompt_meta(asset),
        "note": "仅返回简介候选，未写入任何书稿；是否采用由你点选确认",
    }


def _parse_name_candidates(raw: str, *, kind: str, gender: str) -> list[dict]:
    """解析「1. 名字｜卖点」行；兼容 | 分隔与无卖点行，上限 12。"""
    text = strip_code_fence(raw or "").strip()
    if not text:
        return []
    items = _numbered_blocks(text) or [line for line in text.splitlines() if line.strip()]
    out: list[dict] = []
    seen: set[str] = set()
    for it in items:
        line = it.strip()
        name, sell = line, ""
        for sep in ("｜", "|", "——", " - "):
            if sep in line:
                name, sell = line.split(sep, 1)
                break
        name = _clean_item(name, title=True).strip()
        sell = sell.strip().strip(_WRAPPERS).strip()
        if not name or len(name) > 8 or any(ch.isspace() for ch in name):
            continue
        if kind == naming_service.ROLE_KIND and len(name) > 4:
            continue
        if name in seen:
            continue
        seen.add(name)
        out.append({
            "name": name,
            "from": "AI 生成（未据典故）",
            "quote": "",
            "selling_point": sell[:60],
            "gender": gender or "中性",
            "kind": kind,
            "source": "ai",
        })
        if len(out) >= naming_service.AI_MAX_COUNT:
            break
    return out


@router.post("/assist/names")
async def assist_names(body: AssistNamesIn, user: User = Depends(get_current_user)) -> dict:
    """命名器：本地典故库给 12 个带出处候选；非角色类或偏好非空时再用 AI 扩 8~12 个。

    只返回候选，不写书稿、不改角色卡，是否采用由人点选确认（T1）。
    """
    kind = (body.kind or naming_service.ROLE_KIND).strip()
    if kind not in naming_service.KINDS:
        raise HTTPException(status_code=400, detail=f"不支持的命名类型：{kind}（可选：{'、'.join(naming_service.KINDS)}）")
    gender = (body.gender or "").strip() if kind == naming_service.ROLE_KIND else ""
    if gender and gender not in naming_service.GENDERS:
        raise HTTPException(status_code=400, detail=f"不支持的性别：{gender}（可选：男、女、中性，或留空）")
    genre = (body.genre or "").strip()
    preference = (body.preference or "").strip()

    local = naming_service.local_candidates(
        kind=kind, gender=gender, preference=preference,
        limit=naming_service.LOCAL_CANDIDATE_COUNT,
    )
    should_ai = kind != naming_service.ROLE_KIND or bool(preference)
    ai: list[dict] = []
    ai_error = ""
    raw = ""
    model = ""
    prompt_meta: dict | None = None

    if should_ai:
        prompt_meta = _prompt_meta(get_prompt("book_generate_names"))
        avoid = "、".join(c["name"] for c in local)
        user_content = (
            f"类别：{kind}\n"
            f"题材：{genre or '不限'}\n"
            f"性别：{gender or '不限'}\n"
            f"偏好：{preference or '不限'}\n"
            f"已有本地候选（避免重复）：{avoid or '无'}\n"
            f"请按格式输出 {naming_service.AI_MIN_COUNT}~{naming_service.AI_MAX_COUNT} 个候选。"
        )
        try:
            _asset, r = await _assist_call(
                user, prompt_id="book_generate_names", user_content=user_content,
                max_tokens=1200, default_temperature=0.9,
            )
            raw = r["text"]
            model = r.get("model") or ""
            ai = _parse_name_candidates(raw, kind=kind, gender=gender)
            if not ai:
                ai_error = "生成失败：没有解析到可用候选，可先采用本地候选"
        except HTTPException as exc:
            # 本地 12 个候选始终保留，AI 失败不断档
            ai_error = str(exc.detail)

    note = (
        f"本地典故库返回 {len(local)} 个带出处候选"
        + (f"，AI 扩展 {len(ai)} 个" if ai else "")
        + "；仅返回候选，未写入任何书稿或角色卡，是否采用由你点选确认"
    )
    return {
        "ok": True,
        "kind": kind,
        "genre": genre,
        "gender": gender,
        "preference": preference,
        "candidates": local,
        "ai_candidates": ai,
        "ai_triggered": should_ai,
        "ai_error": ai_error,
        "text": raw,
        "model": model,
        "prompt": prompt_meta,
        "library": naming_service.stats(),
        "note": note,
    }