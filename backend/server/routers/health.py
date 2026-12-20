"""健康检查与系统信息。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from lib.config import settings
from lib.models import User
from server.auth import require_admin

router = APIRouter(tags=["health"])


def _health_base() -> dict:
    """公开 health 与管理员 diagnostics 共享的非路径字段。"""
    import os

    explicit = bool(os.environ.get("DATA_DIR", "").strip())
    # 第七轮 O2：外壳自己注入 DATA_DIR 时，不能把默认 LOCALAPPDATA 谎报成
    # "DATA_DIR"（安装版实测分不清用户显式覆盖还是默认目录）。
    source = os.environ.get("MOAN_DATA_DIR_SOURCE", "").strip()
    if source not in ("DATA_DIR", "LOCALAPPDATA", "default"):
        source = "DATA_DIR" if explicit else "default"
    test_mode = (
        os.environ.get("MOAN_TEST", "").strip() == "1"
        or bool(os.environ.get("PYTEST_CURRENT_TEST", "").strip())
    )
    return {
        "ok": True,
        "env": settings.env,
        "version": "0.1.0",
        "data_dir_source": source,
        "test_mode": test_mode,
    }


@router.get("/api/health")
async def health() -> dict:
    """公开健康检查：不泄露任何服务器绝对路径，仅返回存在性布尔值。

    smoke 契约：保留 `ok` 与 `data_dir_source`（scripts/build_release.ps1 依赖）。
    """
    return {
        **_health_base(),
        "data_dir_exists": settings.data_path.is_dir(),
        "engine_exists": settings.engine_path.is_dir(),
        "corpus_exists": settings.corpus_path.is_dir(),
        "config_exists": settings.config_path.is_dir(),
    }


@router.get("/api/health/diagnostics")
async def health_diagnostics(user: User = Depends(require_admin)) -> dict:
    """管理员排障：返回完整路径信息（原 /api/health 的完整 payload）。"""
    return {
        **_health_base(),
        "data_dir": str(settings.data_path),
        "data_dir_exists": settings.data_path.is_dir(),
        "books_root": str(settings.data_path),
        "books_root_exists": settings.data_path.is_dir(),
        "engine_dir": str(settings.engine_path),
        "engine_exists": settings.engine_path.is_dir(),
        "new_book_root": str(settings.data_path),
        "corpus_dir": str(settings.corpus_path),
        "corpus_exists": settings.corpus_path.is_dir(),
        "config_dir": str(settings.config_path),
        "config_exists": settings.config_path.is_dir(),
    }