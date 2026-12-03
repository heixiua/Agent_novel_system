"""开发启动入口（Windows 友好）。

用法：
    cd backend
    python run_dev.py            # 默认 127.0.0.1:8770
    python run_dev.py --port 8780
"""
from __future__ import annotations

import argparse

import uvicorn

from lib.config import settings
from server._win_loop_patch import patch_windows_event_loop


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--reload", action="store_true", default=False)
    args = parser.parse_args()

    # 必须在 uvicorn.run 之前
    patch_windows_event_loop()

    uvicorn.run(
        "server.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        reload_dirs=["server", "lib"] if args.reload else None,
        log_level="debug" if settings.debug else "info",
    )


if __name__ == "__main__":
    main()
