"""exe 外壳 POC v2：单进程同时起 FastAPI 后端 + pywebview 窗口。

- uvicorn 在守护线程里跑（同源托管 API + 前端静态）
- pywebview 主线程开窗指向 http://127.0.0.1:<PORT>/
- 关窗即退出（uvicorn 守护线程随主进程结束）
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

# 路径：从 exe/脚本位置向上探测包含 frontend/dist 的目录（不硬算层级）
HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()


def _find_root(start: Path) -> Path:
    for p in [start] + list(start.parents):
        if (p / "frontend" / "dist" / "index.html").is_file():
            return p
    return start.parent  # 兜底


PROJECT_ROOT = _find_root(HERE)
DIST = PROJECT_ROOT / "frontend" / "dist"

os.environ.setdefault("DATA_DIR", str(PROJECT_ROOT / "_poc_exe" / "test_storage"))
os.environ.setdefault("NOVEL_ENGINE_DIR", str(PROJECT_ROOT / "engine"))
os.environ.setdefault("PORT", "8790")


def mount_frontend(app) -> None:
    """把 frontend/dist 挂到根路径，SPA 未知路由回退 index.html。"""
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles

    if not DIST.is_dir():
        print(f"[shell] 前端目录不存在：{DIST}")
        return
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")

    @app.get("/favicon.svg", include_in_schema=False)
    def _favicon():
        return FileResponse(str(DIST / "favicon.svg"))

    @app.get("/{spa_path:path}", include_in_schema=False)
    def _spa(spa_path: str):
        # /api/* 已被各 router 注册，FastAPI 先匹配具体路由；这里只兜底前端路由。
        # 没命中的 /api/* 回 JSON 404，不要回首页 HTML（审查 P3）。
        if spa_path == "api" or spa_path.startswith("api/"):
            return JSONResponse({"detail": "接口不存在"}, status_code=404)
        candidate = DIST / spa_path
        if spa_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(DIST / "index.html"))


def start_server(port: int) -> None:
    from server._win_loop_patch import patch_windows_event_loop
    import uvicorn
    from server.app import app

    mount_frontend(app)
    patch_windows_event_loop()
    # 关掉 access log 降噪
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


def main() -> None:
    import webview

    port = int(os.environ.get("PORT", "8790"))
    print(f"[shell] root={PROJECT_ROOT}")
    print(f"[shell] data={os.environ['DATA_DIR']}")
    print(f"[shell] frontend={DIST}")
    print(f"[shell] server thread on {port}")

    t = threading.Thread(target=start_server, args=(port,), daemon=True)
    t.start()

    # 等后端起来（最多 15 秒）
    import time
    import urllib.request
    url = f"http://127.0.0.1:{port}/"
    for _ in range(75):
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except Exception:
            time.sleep(0.2)

    window = webview.create_window(
        "墨案 · 小说创作工作台",
        url,
        width=1280,
        height=800,
        min_size=(900, 600),
    )
    webview.start()
    print("[shell] 窗口关闭，退出")


if __name__ == "__main__":
    main()
