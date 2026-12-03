"""健康检查与系统信息。"""
from __future__ import annotations

from fastapi import APIRouter

from lib.config import settings

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "env": settings.env,
        "version": "0.1.0",
        "data_dir": str(settings.data_path),
        "engine_dir": str(settings.engine_path),
        "engine_exists": settings.engine_path.is_dir(),
        "library_dir": str(settings.library_path),
        "library_exists": settings.library_path.is_dir(),
        "corpus_dir": str(settings.corpus_path),
        "corpus_exists": settings.corpus_path.is_dir(),
        "config_dir": str(settings.config_path),
        "config_exists": settings.config_path.is_dir(),
    }
