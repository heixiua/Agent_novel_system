"""用户设置 API：不同 agent/用途配不同模型。

模型候选清单从 engine/config/providers.json 读（真源，一个事实只放一处）；
用户的选择存 DB settings 表（状态，不是内容）。llm_service 按 role 查设置覆盖默认模型。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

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


# 系统内部键：由 auth / 自定义模型 / 配额自己维护，**不属于**设置表单。
# 前端曾把 GET /settings 的全部 values 原样 PATCH 回来，一个 password_changed
# 就让整批保存 400（内测 P2-08）。这里按"跳过并记录"处理，不让它阻塞保存。
INTERNAL_KEYS = {
    "password_changed",   # auth：首次改密标记
    "pwd_ver",            # auth：密码版本号（旧 token 吊销）
    "custom_models",      # user_settings：自定义模型 JSON（走专用接口）
    "quota_tokens",       # usage：每账号额度
}


def _classify_setting_key(key: str) -> tuple[str, str]:
    """返回 (类型, 原因)。类型：writable / internal / invalid。

    可写键只有两类（与前端表单一致）：
    - model.<role>：模型
    - temp.<role>：温度
    """
    if key in INTERNAL_KEYS:
        return "internal", "系统内部键，不由设置表单写入"
    if key.startswith("model."):
        return ("writable", "") if key[6:] in AGENT_ROLES else ("invalid", "没有这个身份/用途")
    if key.startswith("temp."):
        return ("writable", "") if key[5:] in AGENT_ROLES else ("invalid", "没有这个身份/用途")
    return "invalid", "不认识的设置项（只接受 model.<身份> / temp.<身份>）"


def _workbuddy_enabled() -> bool:
    import os

    return os.environ.get("MOAN_ENABLE_WORKBUDDY", "").strip() == "1"


def _load_model_catalog() -> dict:
    """内置模型清单恒为空：不预置任何厂商，由用户自己添加模型或从网页版通道选择。

    providers.json 只留作角色温度等运行真源；role/model 候选来自用户自定义模型
    （available_models 合并）与已登录的网页版通道，不再开箱列举 Agnes/AMD/火山等。
    """
    p = Path(cfg.config_path) / "providers.json"
    if not p.is_file():
        return {"roles": {}, "models": [], "groups": [], "fallback_chain": [],
                "fallback_chain_labels": [], "role_temperature": {}}
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    return {
        "roles": {k: v for k, v in AGENT_ROLES.items()},
        "models": [],
        "groups": [],
        "fallback_chain": [],
        "fallback_chain_labels": [],
        "role_temperature": data.get("role_temperature") or {},
    }


def _logged_web_models() -> list[dict[str, str]]:
    """只把「用户已登录/已填 Key」的网页版平台模型加入下拉；未登录时保持空。"""
    try:
        from server.services import web_ai_gateway

        if not web_ai_gateway.is_mounted():
            return []
        cards = web_ai_gateway.provider_cards()
    except Exception:
        return []
    p = Path(cfg.config_path) / "providers.json"
    if not p.is_file():
        return []
    try:
        wg = json.loads(p.read_text(encoding="utf-8-sig")).get("providers", {}).get("web_gateway", {})
        surface = wg.get("surface") or {}
    except Exception:
        return []
    m_labels = {}
    try:
        m_labels = json.loads(p.read_text(encoding="utf-8-sig")).get("model_labels") or {}
    except Exception:
        pass
    out: list[dict[str, str]] = []
    for card in cards:
        pid = str(card.get("id") or "")
        # 只认真正有凭证的平台；仅创建了账号记录但未登录的不算，
        # 否则点一次「登录」失败后下拉就会冒出厂商模型，违背「不预置」口径。
        if not (card.get("logged_in") or 0) and not (card.get("ready") or 0):
            continue
        surf = surface.get(f"{pid}-web") or {}
        for m in surf.get("models") or []:
            out.append({"provider": "web_gateway", "model": str(m),
                        "label": m_labels.get(m, str(m))})
    return out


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
    web_models = _logged_web_models()
    if web_models:
        cat["groups"] = list(cat.get("groups") or []) + [{
            "id": "web_gateway", "label": "网页版 AI（已登录）", "models": web_models,
        }]
        cat["models"] = list(cat.get("models") or []) + web_models
    return {"ok": True, **cat}


@router.get("/model-readiness")
async def model_readiness(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """P1-04：生成前模型可用性。前端用它显示「先配置模型」引导。"""
    from server.services import llm_service

    r = await llm_service.generation_readiness(user.id, "writer")
    return {"ok": True, **r}


@router.get("")
async def get_settings(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """返回当前用户的全部设置键值。"""
    rows = (await session.execute(select(Setting).where(Setting.user_id == user.id))).scalars().all()
    return {"ok": True, "values": {r.key: r.value for r in rows}}


@router.patch("")
async def patch_settings(
    body: SettingPatch,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """保存用户设置（P2-08 修复后：白名单 + 原子校验，不会存一半）。

    规则：
    - 可写：`model.<role>`（值必须在可用清单里）、`temp.<role>`（0–2，空=用默认）
    - 系统内部键（password_changed / pwd_ver / custom_models / quota_tokens）：
      **跳过并记录到 ignored**，不报错、不阻塞整批保存
    - 其它未知键：400，并列出全部非法键；**一个都不写**（要么全成，要么全不写）

    返回 saved / ignored，界面据此告诉用户"存了什么、跳过了什么"。
    """
    catalog = _load_model_catalog()
    valid_models = {m["model"] for m in catalog["models"]}
    valid_models |= {m["model"] for m in _logged_web_models()}
    # 合并用户自定义模型（豆包审查 C-P1：原来没合并，保存 model.writer 直接 400）
    custom_items = await _load_custom(user.id, session)
    valid_models |= {it.get("model", "") for it in custom_items if it.get("model")}
    # 顺带把自定义模型刷进进程缓存，保证重启后也能解析（豆包审查 C-P1）
    try:
        from server.services import llm_service

        llm_service.set_custom_models(custom_items, user_id=user.id)
    except Exception:
        pass

    # 1) 先整体分类 + 校验，任何一项不合法就整批拒绝（不写一半）
    writable: dict[str, str] = {}
    ignored: dict[str, str] = {}
    invalid: list[dict[str, str]] = []
    for key, value in body.values.items():
        kind, why = _classify_setting_key(key)
        if kind == "internal":
            ignored[key] = why
            continue
        if kind == "invalid":
            invalid.append({"key": key, "why": why})
            continue
        if key.startswith("model.") and value and value not in valid_models:
            invalid.append({"key": key, "why": f"模型不在可用清单：{value}"})
            continue
        if key.startswith("temp.") and value:
            try:
                t = float(value)
            except ValueError:
                invalid.append({"key": key, "why": f"温度必须是数字：{value}"})
                continue
            if not (0.0 <= t <= 2.0):
                invalid.append({"key": key, "why": f"温度必须在 0–2 之间：{value}"})
                continue
        writable[key] = value
    if invalid:
        detail = "；".join(f"{x['key']}（{x['why']}）" for x in invalid)
        raise HTTPException(
            status_code=400,
            detail=f"这些设置项没保存，整批已取消：{detail}",
        )

    # 2) 校验全过才落库
    saved: dict[str, str] = {}
    for key, value in writable.items():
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
    return {"ok": True, "saved": saved, "ignored": ignored}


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
    """列出自定义模型（不回传 key，只回 has_key）。"""
    items = await _load_custom(user.id, session)
    # 不回传 key（加密或明文都不回），只回 has_key
    out = [{k: v for k, v in it.items() if k != "api_key"} | {"has_key": bool(it.get("api_key"))}
           for it in items]
    return {"ok": True, "items": out}


def _ssrf_host_error(host: str, port: int | None) -> str:
    """解析主机并拒绝内网/链路本地（回环 127/8、::1 允许给本地模型）。"""
    import ipaddress
    import socket

    h = (host or "").strip()
    if not h:
        return "Base URL 缺少主机名"
    try:
        infos = socket.getaddrinfo(h, port or 80, type=socket.SOCK_STREAM)
    except Exception as e:  # noqa: BLE001
        return f"Base URL 主机无法解析：{h}（DNS 解析失败：{type(e).__name__}），已拒绝"
    seen: set[str] = set()
    for info in infos:
        raw = str(info[4][0]).split("%", 1)[0]
        if not raw or raw in seen:
            continue
        seen.add(raw)
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return f"Base URL 主机 {h} 解析到无法识别的地址 {raw}，已拒绝"
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if ip.is_loopback:
            continue  # 本地模型（Ollama 等）合法：127.0.0.0/8 与 ::1
        if ip.is_link_local:
            return (f"Base URL 指向链路本地地址 {ip}（主机 {h}），已拒绝；"
                    f"含云元数据 169.254.169.254")
        if ip.is_private:
            return (f"Base URL 指向非回环内网地址 {ip}（主机 {h}），已拒绝；"
                    f"10.0.0.0/8、172.16.0.0/12、192.168.0.0/16 及 IPv6 唯一本地地址不可访问")
        if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            return f"Base URL 指向不可用地址 {ip}（主机 {h}），已拒绝"
    if not seen:
        return f"Base URL 主机无法解析：{h}（DNS 无结果），已拒绝"
    return ""


def _check_base_url(base_url: str) -> str:
    """Base URL 合法性；返回错误文案，合法返回空串。含 SSRF 防护（DNS 解析级）。"""
    u = (base_url or "").strip()
    if not u:
        return "Base URL 不能为空（本地模型可填 http://127.0.0.1:11434/v1）"
    try:
        p = urlparse(u)
    except Exception:
        return f"Base URL 解析失败：{u}"
    if p.scheme not in ("http", "https"):
        return f"Base URL 必须是 http/https 开头（当前：{u}）"
    if not p.netloc:
        return f"Base URL 缺少主机名（当前：{u}）"
    try:
        host = p.hostname or ""
        port = p.port
    except Exception:
        return f"Base URL 主机/端口格式错误（当前：{u}）"
    err = _ssrf_host_error(host, port or (443 if p.scheme == "https" else 80))
    if err:
        return err
    return ""


def _probe_custom(base_url: str, api_key: str) -> dict:
    """保存前探测 /models（3–5s）。返回 {verified, note, status, code}。"""
    from api_client import probe_openai_endpoint  # type: ignore

    r = probe_openai_endpoint(base_url, api_key, timeout=4.0)
    if r["status"] == "ok":
        return {"verified": True, "status": "ok",
                "note": f"已验证：{r.get('detail', 'HTTP 200')}", "code": r.get("code", 200)}
    if r["status"] == "auth":
        return {"verified": False, "status": "auth",
                "note": f"认证失败：Key 无效或无权限（{r.get('detail', '')}）", "code": r.get("code", 401)}
    return {"verified": False, "status": r["status"],
            "note": f"未验证（{r.get('detail', '连接失败')}），生成时可能失败", "code": r.get("code", 0)}


@router.post("/custom-models")
async def add_custom_model(
    body: CustomModelIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """新增自定义模型（查重、探活、加密存 key），返回验证状态。"""
    from lib import secret_store

    items = await _load_custom(user.id, session)
    if any(it.get("provider") == body.provider and it.get("model") == body.model for it in items):
        raise HTTPException(status_code=400, detail="同 provider 下已存在同名模型")

    # P2-14：不能把错误 URL / 错误 Key 静默当成功。
    bad = _check_base_url(body.base_url)
    if bad:
        raise HTTPException(status_code=400, detail=bad)
    probe = {"verified": False, "status": "skipped", "note": "未验证（没填 Key，按本地/免鉴权通道保存）", "code": 0}
    if body.api_key or body.base_url:
        probe = _probe_custom(body.base_url.strip(), body.api_key.strip())
        if probe["status"] == "auth":
            raise HTTPException(status_code=400, detail=probe["note"])

    data = body.model_dump()
    data["base_url"] = body.base_url.strip()
    data["verified"] = bool(probe["verified"])
    data["verify_note"] = probe["note"]
    data["verify_status"] = probe["status"]
    data["verified_at"] = datetime.now().isoformat(timespec="seconds")
    # api_key 用 DPAPI 加密存储（豆包审查 B-P0）
    if data.get("api_key"):
        data["api_key"] = secret_store.encrypt(data["api_key"])
    items.append(data)
    await _save_custom(user.id, items, session)
    await session.flush()
    return {"ok": True, "count": len(items),
            "verified": data["verified"], "verify_note": data["verify_note"],
            "verify_status": probe["status"],
            "key_encrypted": secret_store.is_encrypted(data.get("api_key", ""))}


@router.delete("/custom-models")
async def delete_custom_model(
    provider: str,
    model: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """删除指定 provider 与 model 的自定义模型，返回剩余数量。"""
    items = await _load_custom(user.id, session)
    kept = [it for it in items if not (it.get("provider") == provider and it.get("model") == model)]
    if len(kept) == len(items):
        raise HTTPException(status_code=404, detail="未找到该自定义模型")
    await _save_custom(user.id, kept, session)
    await session.flush()
    return {"ok": True, "count": len(kept)}
