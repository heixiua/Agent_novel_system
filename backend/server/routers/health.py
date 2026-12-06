"""健康检查与系统信息。"""
from __future__ import annotations

from fastapi import APIRouter

from lib.config import settings

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health() -> dict:
    # 审查 P3（#14）：原来报的是安装目录下的 library/（打包后不存在），
    # 真实书稿在 data_dir/<uid>/<slug>，这里改报数据目录本身。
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
        "data_dir": str(settings.data_path),
        "data_dir_source": source,
        "test_mode": test_mode,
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
