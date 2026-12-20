"""系统级：prompt 注册表 / 引擎能力探测（不挂在 book 下）

安全（豆包审查 F-P1）：三个接口原来完全无鉴权，`/api/llm/probe` 还能反复调用烧 token。
现在全部要求登录，probe 额外要求管理员。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from lib.models import User
from server.auth import get_current_user

router = APIRouter(tags=["system"])


class RevealIn(BaseModel):
    path: str


@router.post("/api/system/reveal")
async def reveal_export(payload: RevealIn, user: User = Depends(get_current_user)) -> dict:
    """在资源管理器里定位导出的文件（单机版才有；只允许导出目录内的路径）。

    内测 P1-01 配套：导出改成后端落盘后，界面给「打开所在文件夹」，
    用户不用自己记 %USERPROFILE%\\Downloads。
    """
    from lib.exports import download_dir

    p = Path(payload.path)
    try:
        p = p.resolve()
        base = download_dir().resolve()
    except OSError as e:
        raise HTTPException(400, f"路径不可用：{e}")
    if not (p == base or p.is_relative_to(base)) or not p.exists():
        raise HTTPException(403, "只能打开导出目录里的文件")
    try:
        subprocess.Popen(["explorer", "/select,", str(p)])
    except OSError as e:
        raise HTTPException(500, f"无法打开资源管理器：{e}")
    return {"ok": True, "path": str(p)}


@router.post("/api/system/open-data-dir")
async def open_data_dir(user: User = Depends(get_current_user)) -> dict:
    """在系统文件管理器里打开当前 DATA_DIR（第七轮 O3）。

    只允许打开服务自己的数据目录，不接受客户端传路径；非 Windows 用
    open/xdg-open。桌面版 WebView 里点「打开数据目录」不再只给一行字。
    """
    import os
    import sys

    from lib.config import settings

    target = settings.data_path
    try:
        target.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
    except OSError as e:
        raise HTTPException(500, f"无法打开数据目录：{e}")
    return {"ok": True}


def _require_admin(user: User) -> None:
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=403, detail="需要管理员权限")


@router.get("/api/prompts")
async def list_prompts(user: User = Depends(get_current_user)) -> dict:
    """列出所有已注册 prompt 及其版本与指纹（地基规则1 的可审计性）。"""
    from server.prompting.registry import list_prompts as _list

    return {"ok": True, "prompts": _list()}


@router.post("/api/prompts/reload")
async def reload_prompts(user: User = Depends(get_current_user)) -> dict:
    """热重载 prompt（改完 md 不用重启服务）。管理员操作。"""
    _require_admin(user)
    from server.prompting.registry import reload_prompts as _reload

    n = _reload()
    return {"ok": True, "count": n}


# ============ Prompt 版本管理（2026-12-09 新增，缺口 #17）============
# 对标官方把 prompt 放 Langfuse 的做法，但不依赖外部服务：
# 本地归档历史 + 回滚 + 灰度（按 book_id 稳定哈希，同一本书始终同一版本）。

@router.get("/api/prompts/versions")
async def prompt_versions(user: User = Depends(get_current_user)) -> dict:
    """总览：每个 prompt 的当前版本、指纹、历史条数、灰度配置。"""
    from server.prompting.versioning import status

    return status()


@router.get("/api/prompts/{prompt_id}/history")
async def prompt_history(prompt_id: str, user: User = Depends(get_current_user)) -> dict:
    """某个 prompt 的历史版本列表（新的在前）。"""
    from server.prompting.versioning import list_history

    return {"ok": True, "prompt_id": prompt_id, "history": list_history(prompt_id)}


@router.post("/api/prompts/{prompt_id}/archive")
async def prompt_archive(prompt_id: str, user: User = Depends(get_current_user)) -> dict:
    """把当前内容归档进历史（改 prompt 之前先调一次）。管理员操作。"""
    _require_admin(user)
    from server.prompting.versioning import archive_current

    return archive_current(prompt_id)


@router.post("/api/prompts/{prompt_id}/rollback")
async def prompt_rollback(
    prompt_id: str, body: dict, user: User = Depends(get_current_user)
) -> dict:
    """回滚到某个历史版本。回滚前会自动归档当前版本。管理员操作。"""
    _require_admin(user)
    from server.prompting.versioning import rollback

    ver = str((body or {}).get("version") or "").strip()
    if not ver:
        raise HTTPException(status_code=400, detail="缺 version")
    return rollback(prompt_id, ver)


@router.post("/api/prompts/{prompt_id}/canary")
async def prompt_canary(
    prompt_id: str, body: dict, user: User = Depends(get_current_user)
) -> dict:
    """设置灰度比例。管理员操作。

    body: {"percent": 20, "version": "3"}
    按 book_id 稳定哈希取模 —— 同一本书始终命中同一版本，不会一章一个文风。
    """
    _require_admin(user)
    from server.prompting.versioning import set_canary

    b = body or {}
    return set_canary(prompt_id, int(b.get("percent") or 0), str(b.get("version") or ""))


@router.get("/api/llm/probe")
async def probe_llm(user: User = Depends(get_current_user)) -> dict:
    """探测 LLM 降级链是否可用（真发一条最小请求）。管理员操作（会消耗额度）。"""
    _require_admin(user)
    from server.services.llm_service import _chat, set_user_context

    set_user_context(user.id)
    r = _chat("researcher", [{"role": "user", "content": "只回两个字：收到"}], max_tokens=32, timeout=60)
    return {
        "ok": bool(r.get("ok")),
        "text": (r.get("text") or "")[:50],
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "degraded": r.get("degraded"),
        "attempts": r.get("attempts", []),
        "error": r.get("error", ""),
    }
