"""统一错误处理：把内部异常转成一致的 JSON 结构，不泄漏堆栈。"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from lib.path_safety import PathEscapeError

log = logging.getLogger("novel.errors")


def register_error_handlers(app: FastAPI) -> None:
    """注册路径越界、值错误与兜底异常处理器。"""
    @app.exception_handler(PathEscapeError)
    async def _path_escape(request: Request, exc: PathEscapeError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"路径不合法：{exc}"})

    @app.exception_handler(ValueError)
    async def _value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("未处理异常: %s %s", request.method, request.url.path)
        detail = str(exc) if app.debug else "服务器内部错误"
        return JSONResponse(status_code=500, content={"ok": False, "error": detail})
