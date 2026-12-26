"""正式外壳 v3：脱离项目目录独立运行。

设计（不碰业务源码，全部在外壳入口收口）：
- 前端 dist / engine+config → PyInstaller datas 内嵌，运行时从 sys._MEIPASS 读
- DATA_DIR → 显式 DATA_DIR 优先；否则 %LOCALAPPDATA%/MoAn（书稿/DB/幂等/设置都在这）
- 不依赖 PROJECT_ROOT：所有路径从 MEIPASS 或 LOCALAPPDATA 取
- uvicorn 守护线程 + pywebview 主线程，单进程
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
MEIPASS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 源码模式：不打包，直接跑项目里的 backend + frontend/dist；打包模式仍从 _MEIPASS 读。
APP_ROOT = MEIPASS if FROZEN else PROJECT_ROOT
if not FROZEN:
    sys.path.insert(0, str(PROJECT_ROOT / "backend"))
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
# 第七轮 O2：显式 DATA_DIR 优先（自动化/测试/多实例隔离要用）；
# 没有显式值时仍落默认 LOCALAPPDATA/MoAn。旧版无条件覆盖，安装版
# 测试只能靠改 LOCALAPPDATA 绕过，属于假隔离。
_EXPLICIT_DATA_DIR = os.environ.get("DATA_DIR", "").strip()
DATA_DIR_SOURCE = "DATA_DIR" if _EXPLICIT_DATA_DIR else "LOCALAPPDATA"
DATA_DIR = (
    Path(_EXPLICIT_DATA_DIR).expanduser().resolve()
    if _EXPLICIT_DATA_DIR
    else (LOCALAPPDATA / "MoAn").resolve()
)

# 去黑框后 stdout/stderr 无处可去 → 重定向到文件，便于出错排查
if FROZEN:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _log = open(DATA_DIR / "shell.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = _log
    sys.stderr = _log
CONFIG_SRC = APP_ROOT / "engine" / "config"
FRONTEND_DIST = APP_ROOT / "frontend" / "dist"

# 环境变量覆盖：让 lib/config.py 的所有路径都指向打包内/用户目录
os.environ["DATA_DIR"] = str(DATA_DIR)
os.environ["MOAN_DATA_DIR_SOURCE"] = DATA_DIR_SOURCE
os.environ["NOVEL_ENGINE_DIR"] = str(APP_ROOT / "engine")
os.environ["NOVEL_CONFIG_DIR"] = str(APP_ROOT / "engine" / "config")
# 上线前独立核查 B3：node_contract.workflow_dir() 的源码相对路径在 frozen（多一层 _internal）下会算错，
# 外壳显式把工作流目录指向包内 engine/workflows；不改业务模块路径逻辑。
os.environ["MOAN_WORKFLOW_DIR"] = str(APP_ROOT / "engine" / "workflows")
# 打包版默认启用 AI 通道（四家网页版反代）；用户在「设置 → AI 通道」里能看到并登录
os.environ.setdefault("NOVEL_WEB_GATEWAY", "1")
# 打包版默认关 debug：否则 SQLAlchemy/aiosqlite 的 DEBUG 会把 shell.log 刷到几十 MB
os.environ.setdefault("DEBUG", "false")
PORT = int(os.environ.get("MOAN_PORT", "8791"))
# 监听地址（豆包审查：原来写死 127.0.0.1，台式机连不上笔记本）
# 默认仍是本机；要用笔记本当服务器，显式设 MOAN_HOST=0.0.0.0
HOST = os.environ.get("MOAN_HOST", "127.0.0.1").strip() or "127.0.0.1"


def mount_frontend(app) -> None:
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles

    if not (FRONTEND_DIST / "index.html").is_file():
        print(f"[v3] 前端缺失：{FRONTEND_DIST}")
        return
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/favicon.svg", include_in_schema=False)
    def _favicon():
        return FileResponse(str(FRONTEND_DIST / "favicon.svg"))

    @app.get("/{spa_path:path}", include_in_schema=False)
    def _spa(spa_path: str):
        # 没命中的 /api/* 不能回 SPA 首页：客户端会把 HTML 当 JSON 解析，
        # 日志里也看不出是"路由写错了"还是"服务挂了"（审查 P3）。
        if spa_path == "api" or spa_path.startswith("api/"):
            return JSONResponse({"detail": "接口不存在"}, status_code=404)
        # 上线前门禁 B1：文档端点被 app.py 显式禁用时，SPA 兜底不得把 /docs 等伪装成 200。
        if spa_path in ("docs", "redoc", "openapi.json"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = FRONTEND_DIST / spa_path
        if spa_path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST):
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))


def start_server() -> None:
    import uvicorn
    from server._win_loop_patch import patch_windows_event_loop
    from server.app import app

    mount_frontend(app)
    patch_windows_event_loop()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", access_log=False)


class NativeApi:
    """暴露给前端的原生能力（pywebview js_api）。

    为什么需要：WebView2 里 `document.requestFullscreen()` 不生效，
    顶栏「全屏」点了没反应（用户实测）。桌面版必须走原生窗口全屏。
    """

    def __init__(self) -> None:
        self._window = None

    def bind(self, window) -> None:
        self._window = window

    def toggle_fullscreen(self) -> bool:  # 前端 await pywebview.api.toggle_fullscreen()
        if self._window is None:
            return False
        try:
            self._window.toggle_fullscreen()
            return True
        except Exception as exc:  # noqa: BLE001 - 任何原生层异常都不该让界面崩
            print(f"[v3] toggle_fullscreen 失败：{exc}")
            return False


def _single_instance_guard() -> bool:
    """Windows 单实例锁：避免旧进程未退时再起一个完整应用。

    历史现象：连点两次快捷方式，第二个进程的 uvicorn 抢 8791 失败，
    但 WebView2 仍去连旧端口，出现白屏 / 0x800700AA resource in use。
    已有实例时给出明确提示并退出，不再开第二个窗口。
    """
    if os.name != "nt":
        return True
    # 构建 smoke 专用：用独立 DATA_DIR + 独立端口做健康检查，不抢全局单实例锁、不弹窗。
    if os.environ.get("MOAN_SMOKE", "").strip() == "1":
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, "Local\\MoAn.NovelStudio.SingleInstance")
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                "墨案已经在运行。\n请切换到已打开的窗口；如果看不到窗口，先在任务管理器结束 MoAn.exe 再重开。",
                "墨案",
                0x40,
            )
        except Exception:
            pass
        return False
    # 句柄必须活到进程结束，否则 mutex 会提前释放
    globals()["_MOAN_MUTEX_HANDLE"] = handle
    return True


def main() -> None:
    import time
    import urllib.request

    if not _single_instance_guard():
        return

    if os.environ.get("MOAN_SMOKE", "").strip() == "1":
        # 构建 smoke 专用：只起 uvicorn 供 /api/health 检查，不创建 WebView 窗口。
        print(f"[v3] smoke mode frozen={FROZEN} DATA_DIR={DATA_DIR} port={PORT}")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        start_server()
        return

    if os.environ.get("MOAN_WEB_MODE", "").strip() == "1":
        # 免安装网页版：不创建 pywebview 窗口，起本地服务后直接打开系统默认浏览器。
        # 与安装版共用同一份打包产物和同一套前端，用户不必安装应用即可使用。
        import time
        import urllib.request
        import webbrowser

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=start_server, daemon=True).start()
        url = f"http://{'127.0.0.1' if HOST in ('0.0.0.0', '::') else HOST}:{PORT}/"
        for _ in range(75):
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        print(f"[v3] web mode frozen={FROZEN} DATA_DIR={DATA_DIR} url={url}")
        webbrowser.open(url)
        # 保活：浏览器页面通过本地服务读写数据；关掉服务用任务管理器结束 MoAn.exe。
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("[v3] web mode exit")
        return

    import webview

    print(f"[v3] frozen={FROZEN} MEIPASS={MEIPASS}")
    print(f"[v3] DATA_DIR_NAME={DATA_DIR.name} source={DATA_DIR_SOURCE}")
    print(f"[v3] config={CONFIG_SRC} exists={CONFIG_SRC.is_dir()}")
    print(f"[v3] frontend={FRONTEND_DIST} exists={FRONTEND_DIST.is_dir()}")
    print(f"[v3] port={PORT}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=start_server, daemon=True).start()

    url = f"http://{'127.0.0.1' if HOST in ('0.0.0.0', '::') else HOST}:{PORT}/"
    for _ in range(75):
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except Exception:
            time.sleep(0.2)

    api = NativeApi()
    window = webview.create_window(
        "墨案 · 小说创作工作台", url, width=1280, height=800, min_size=(900, 600), js_api=api
    )
    api.bind(window)
    # 诊断钩子（默认关闭）：仅当显式给 MOAN_CDP_PORT 时，给 WebView2 开
    # remote-debugging-port，供 Playwright connect_over_cdp 接管真实安装版窗口做验收。
    # 不给环境变量时 REMOTE_DEBUGGING_PORT=None，行为与正式版一致。
    _cdp_port = os.environ.get("MOAN_CDP_PORT", "").strip()
    if _cdp_port:
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(_cdp_port)
    # 内测 P2-06 / P2-02 的根因：pywebview 默认 private_mode=True，
    # WebView2 每次启动都用新的临时数据目录 → localStorage 全丢：
    #   · 登录 token 没了 → 每次启动都要重登
    #   · 未保存正文的本地草稿没了 → 强杀后没法提示恢复
    # 单机版必须固定 storage_path，让登录态和草稿跨启动保留。
    try:
        webview.start(private_mode=False, storage_path=str(DATA_DIR / "webview"))
    finally:
        # 用户关窗后必须彻底退出：残留的 Python/uvicorn/WebView2 会把
        # DATA_DIR/webview 锁住，下一次启动就报 0x800700AA 白屏。
        print("[v3] 退出")
        sys.stdout.flush()
        os._exit(0)


def run_login_helper(account_id: str) -> None:
    """登录子进程入口：MoAn.exe --login <account_id>。

    上游 login.py 的 _helper_cmd() 在 frozen 模式下调用 `sys.executable --login <id>`，
    sys.executable 就是本 exe。这里必须识别 --login 并直接打开内嵌登录窗，
    否则会再启动一个完整应用（用户截图里的第二个窗口）。

    关键：主进程把 webai2api 数据目录重定向到了 DATA_DIR/web_ai/gateway，
    登录子进程必须指向**同一个**目录，否则读空 db 找不到账号、登录永远停在 opening。
    """
    from webai2api import paths as wpaths

    gw_data = DATA_DIR / "web_ai" / "gateway"
    gw_data.mkdir(parents=True, exist_ok=True)
    wpaths.user_data_dir = lambda: gw_data  # type: ignore[assignment]

    from webai2api.login_cdp import run_cdp_login

    run_cdp_login(account_id)


if __name__ == "__main__":
    if "--login" in sys.argv:
        idx = sys.argv.index("--login")
        if idx + 1 < len(sys.argv):
            run_login_helper(sys.argv[idx + 1])
        sys.exit(0)
    main()
