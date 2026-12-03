"""用户设置 API：不同 agent/用途配不同模型。

模型候选清单从 engine/config/providers.json 读（真源，一个事实只放一处）；
用户的选择存 DB settings 表（状态，不是内容）。llm_service 按 role 查设置覆盖默认模型。
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.config import settings as cfg
from lib.db import get_session
from lib.models import Setting, User
from server.auth import get_current_user

router = APIRouter()

# 可由用户配置的 agent/用途（对齐 providers.json 的 role_temperature + 会话 assistant）
AGENT_ROLES = {
    "writer": "写手（正文/续写）",
    "qc": "质检（章节审查）",
    "researcher": "研究（资料/考据）",
    "control": "控制（判定/结构化）",
    "assistant": "AI 会话助手",
}


class SettingPatch(BaseModel):
    values: dict[str, str] = Field(default_factory=dict, max_length=50)


def _load_model_catalog() -> dict:
    """读 providers.json，返回 {roles, models:[{provider,model,label}], fallback_chain}。"""
    p = Path(cfg.config_path) / "providers.json"
    if not p.is_file():
        return {"roles": {}, "models": [], "fallback_chain": []}
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    providers = data.get("providers") or {}
    p_labels = data.get("provider_labels") or {}
    m_labels = data.get("model_labels") or {}
    models: list[dict[str, str]] = []
    groups: list[dict] = []
    for pid, pv in providers.items():
        candidates: list[str] = []
        if pv.get("model"):
            candidates.append(str(pv["model"]))
        for m in pv.get("models") or []:
            if str(m) not in candidates:
                candidates.append(str(m))
        group_models = []
        for m in candidates:
            label = m_labels.get(m, m)
            group_models.append({"provider": pid, "model": m, "label": label})
            models.append({"provider": pid, "model": m, "label": label})
        groups.append({
            "id": pid,
            "label": p_labels.get(pid, pid),
            "models": group_models,
        })
    return {
        "roles": {k: v for k, v in AGENT_ROLES.items()},
        "models": models,
        "groups": groups,
        "fallback_chain": data.get("fallback_chain") or [],
        "role_temperature": data.get("role_temperature") or {},
    }


@router.get("/models")
async def available_models(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """可用模型清单（providers.json 真源 + 用户自定义）。"""
    cat = _load_model_catalog()
    # 合并用户自定义模型进 groups / models，保证下拉能看到、校验能通过
    custom = await _load_custom(user.id, session)
    if custom:
        by_prov: dict[str, dict] = {}
        for it in custom:
            pid = it.get("provider") or "custom"
            g = by_prov.setdefault(pid, {"id": pid, "label": f"{pid}（自定义）", "models": []})
            m = {"provider": pid, "model": it.get("model", ""),
                 "label": it.get("label") or it.get("model", "")}
            g["models"].append(m)
            cat["models"].append(m)
        cat["groups"] = list(cat.get("groups") or []) + list(by_prov.values())
    return {"ok": True, **cat}


@router.get("")
async def get_settings(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (await session.execute(select(Setting).where(Setting.user_id == user.id))).scalars().all()
    return {"ok": True, "values": {r.key: r.value for r in rows}}


@router.patch("")
async def patch_settings(
    body: SettingPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """保存用户设置。

    支持两类键：
    - `model.<role>`：模型，值必须在可用清单里
    - `temp.<role>`：温度（0–2），留空表示用默认值
    """
    catalog = _load_model_catalog()
    valid_models = {m["model"] for m in catalog["models"]}
    # 合并用户自定义模型（豆包审查 C-P1：原来没合并，保存 model.writer 直接 400）
    custom_items = await _load_custom(user.id, session)
    valid_models |= {it.get("model", "") for it in custom_items if it.get("model")}
    # 顺带把自定义模型刷进进程缓存，保证重启后也能解析（豆包审查 C-P1）
    try:
        from server.services import llm_service

        llm_service.set_custom_models(custom_items, user_id=user.id)
    except Exception:
        pass
    saved: dict[str, str] = {}
    for key, value in body.values.items():
        if key.startswith("model."):
            if key[6:] not in AGENT_ROLES:
                raise HTTPException(status_code=400, detail=f"不支持的设置项：{key}")
            if value and value not in valid_models:
                raise HTTPException(status_code=400, detail=f"模型不在可用清单：{value}")
        elif key.startswith("temp."):
            if key[5:] not in AGENT_ROLES:
                raise HTTPException(status_code=400, detail=f"不支持的设置项：{key}")
            if value:
                try:
                    t = float(value)
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"温度必须是数字：{value}") from None
                if not (0.0 <= t <= 2.0):
                    raise HTTPException(status_code=400, detail=f"温度必须在 0–2 之间：{value}")
        else:
            raise HTTPException(status_code=400, detail=f"不支持的设置项：{key}")
        row = (await session.execute(
            select(Setting).where(Setting.user_id == user.id, Setting.key == key)
        )).scalar_one_or_none()
        if row is None:
            row = Setting(user_id=user.id, key=key, value=value)
            session.add(row)
        else:
            row.value = value
        saved[key] = value
    # 刷新 llm_service 的温度缓存，让后续 _chat 读到最新值（含 writer/qc/research/control）
    try:
        from server.services import llm_service

        for k, v in saved.items():
            if k.startswith("temp."):
                role = k[5:]
                llm_service.set_user_temp(user.id, role, float(v) if v else None)
    except Exception:
        pass
    await session.flush()
    return {"ok": True, "saved": saved}


# ---------------- 自定义模型（增删） ----------------
# 存 settings 表的 custom_models 键（JSON 数组），结构：
# {"provider":"xxx","model":"yyy","label":"中文名","base_url":"...","api_key":"...","kind":"api|web"}

class CustomModelIn(BaseModel):
    provider: str = Field(..., max_length=60)
    model: str = Field(..., max_length=120)
    label: str = Field(default="", max_length=120)
    base_url: str = Field(default="", max_length=300)
    api_key: str = Field(default="", max_length=300)
    kind: str = Field(default="api", max_length=10)


CUSTOM_KEY = "custom_models"


async def _load_custom(user_id: str, session: AsyncSession) -> list[dict]:
    row = (await session.execute(
        select(Setting).where(Setting.user_id == user_id, Setting.key == CUSTOM_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        return []
    try:
        data = json.loads(row.value)
        return data if isinstance(data, list) else []
    except Exception:
        return []


async def _save_custom(user_id: str, items: list[dict], session: AsyncSession) -> None:
    row = (await session.execute(
        select(Setting).where(Setting.user_id == user_id, Setting.key == CUSTOM_KEY)
    )).scalar_one_or_none()
    val = json.dumps(items, ensure_ascii=False)
    if row is None:
        session.add(Setting(user_id=user_id, key=CUSTOM_KEY, value=val))
    else:
        row.value = val
    # 刷新 llm_service 的进程内缓存，让 _tier_for_model 能立刻认出自定义模型
    try:
        from server.services import llm_service

        llm_service.set_custom_models(items, user_id=user_id)
    except Exception:
        pass


@router.get("/custom-models")
async def list_custom_models(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    items = await _load_custom(user.id, session)
    # 不回传 key（加密或明文都不回），只回 has_key
    out = [{k: v for k, v in it.items() if k != "api_key"} | {"has_key": bool(it.get("api_key"))}
           for it in items]
    return {"ok": True, "items": out}


@router.post("/custom-models")
async def add_custom_model(
    body: CustomModelIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    from lib import secret_store

    items = await _load_custom(user.id, session)
    if any(it.get("provider") == body.provider and it.get("model") == body.model for it in items):
        raise HTTPException(status_code=400, detail="同 provider 下已存在同名模型")
    data = body.model_dump()
    # api_key 用 DPAPI 加密存储（豆包审查 B-P0）
    if data.get("api_key"):
        data["api_key"] = secret_store.encrypt(data["api_key"])
    items.append(data)
    await _save_custom(user.id, items, session)
    await session.flush()
    return {"ok": True, "count": len(items),
            "key_encrypted": secret_store.is_encrypted(data.get("api_key", ""))}


@router.delete("/custom-models")
async def delete_custom_model(
    provider: str,
    model: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    items = await _load_custom(user.id, session)
    kept = [it for it in items if not (it.get("provider") == provider and it.get("model") == model)]
    if len(kept) == len(items):
        raise HTTPException(status_code=404, detail="未找到该自定义模型")
    await _save_custom(user.id, kept, session)
    await session.flush()
    return {"ok": True, "count": len(kept)}
