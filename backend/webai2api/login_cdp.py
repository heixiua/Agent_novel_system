"""内置浏览器登录（系统 Edge + CDP 版）。

替换 pywebview/WebView2 路线：pywebview 6.x 在 Windows 上依赖 pythonnet，
D: 等工作盘会被 .NET Framework 视为远程位置（0x80131515），改走 .NET Core
又撞上 pywebview 对 Assembly.LoadWithPartialName 的兼容问题。本模块直接用
系统 Edge 的独立实例（独立 user-data-dir，不碰用户日常浏览器），通过
Chrome DevTools Protocol 执行 login_webview.py 已经写好的各平台凭证提取 JS。

流程与 run_webview_login 一致：
- 打开对应平台登录页 → 用户扫码/账密/验证码 → CDP 轮询提取凭证 →
  校验非游客、非旧会话残留 → 写入 SQLite → 写状态文件 success → 清理浏览器。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from . import login_webview as lw
from .paths import user_data_dir
from .store import Store

_TIMEOUT = 600
_POLL = 1.5


def _edge_path() -> str:
    env = os.environ.get("MOAN_LOGIN_BROWSER", "").strip()
    if env and Path(env).is_file():
        return env
    for p in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if Path(p).is_file():
            return p
    return shutil.which("msedge") or shutil.which("chrome") or ""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _targets(port: int) -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _page_ws(port: int, host_hint: str) -> str:
    pages = [t for t in _targets(port) if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    for t in pages:
        if host_hint in str(t.get("url") or ""):
            return str(t["webSocketDebuggerUrl"])
    return str(pages[0]["webSocketDebuggerUrl"]) if pages else ""


def _eval(ws_url: str, js: str) -> str:
    from websockets.sync.client import connect

    with connect(ws_url, open_timeout=5, close_timeout=2, max_size=4 * 1024 * 1024) as ws:
        ws.send(json.dumps({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {"expression": js, "returnByValue": True, "awaitPromise": False},
        }))
        while True:
            msg = json.loads(ws.recv(timeout=8))
            if msg.get("id") == 1:
                return str((msg.get("result") or {}).get("result", {}).get("value") or "")
    return ""


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                   capture_output=True, timeout=10, creationflags=flags)


def run_cdp_login(acc_id: str) -> None:
    """在登录子进程里跑：打开系统 Edge 独立实例，抓凭证，写状态。"""
    edge = _edge_path()
    if not edge:
        lw.write_state(acc_id, "error", "未找到本机 Edge/Chrome，无法打开登录窗口")
        return

    data_dir = user_data_dir()
    store = Store(data_dir / "webai2api.db")
    acc = store.get_account(acc_id)
    if not acc:
        lw.write_state(acc_id, "error", "账号不存在")
        return

    provider = str(acc.get("provider") or "deepseek")
    if provider == "chatglm":
        start_url, extract_js, host = lw.CHATGLM_URL, lw.CHATGLM_EXTRACT_JS, "chatglm.cn"
    elif provider == "kimi":
        start_url, extract_js, host = lw.KIMI_URL, lw.KIMI_EXTRACT_JS, "kimi.com"
    elif provider == "qwen":
        start_url, extract_js, host = lw.QWEN_URL, lw.QWEN_EXTRACT_JS, "qwen.ai"
    else:
        start_url, extract_js, host = lw.DEEPSEEK_URL, lw.DEEPSEEK_EXTRACT_JS, "deepseek.com"

    lw.write_state(acc_id, "opening", "正在打开登录浏览器…")
    proxy_args = lw._webview_proxy_args(acc) if hasattr(lw, "_webview_proxy_args") else ""

    profile = data_dir / "browser_profiles" / f"cdp-{acc_id}-{uuid.uuid4().hex[:10]}"
    profile.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    cmd = [
        edge,
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-extensions",
        f"--app={start_url}",
    ]
    if proxy_args:
        # --app=URL 不要被代理参数拆开，插在 --app 之前
        cmd[-1:-1] = proxy_args.split()

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        lw.write_state(acc_id, "error", f"启动登录浏览器失败：{exc}")
        shutil.rmtree(profile, ignore_errors=True)
        return

    other_tokens = {
        (a.get("auth_token") or "").strip()
        for a in store.list_accounts(provider)
        if a.get("id") != acc_id and (a.get("auth_token") or "").strip()
    }
    deadline = time.time() + _TIMEOUT
    announced = False
    try:
        while time.time() < deadline and proc.poll() is None:
            time.sleep(_POLL)
            ws_url = _page_ws(port, host)
            if not ws_url:
                continue
            try:
                val = _eval(ws_url, extract_js)
            except Exception:  # noqa: BLE001
                continue
            if not announced:
                announced = True
                lw.write_state(acc_id, "waiting", f"请在登录浏览器里完成 {provider} 登录…")
            if not val:
                continue
            try:
                creds = json.loads(val)
            except Exception:  # noqa: BLE001
                continue
            token = str(creds.get("auth_token") or "").strip()
            if not token:
                continue
            if creds.get("guest"):
                lw.write_state(acc_id, "waiting", "当前是游客会话，请扫码 / 手机号登录后再关窗…")
                continue
            if token in other_tokens:
                lw.write_state(acc_id, "waiting", "检测到旧账号会话，请重新登录…")
                continue
            fields = {
                "auth_token": token,
                "device_id": creds.get("device_id", ""),
                "settings_token": creds.get("settings_token", ""),
                "cookie": creds.get("cookie", ""),
            }
            ua = str(creds.get("u") or "").strip()
            plat = str(creds.get("p") or "").strip()
            if ua or plat:
                cur = store.get_account(acc_id) or {}
                prof = dict(cur.get("profile") or {})
                if ua:
                    prof["ua"] = ua
                if plat:
                    prof["platform"] = plat
                fields["profile"] = prof
            store.update_account(acc_id, **fields)
            lw.write_state(acc_id, "success", "登录成功，凭证已保存")
            return
        else:
            if proc.poll() is not None:
                if lw.read_state(acc_id).get("status") != "success":
                    lw.write_state(acc_id, "error", "登录浏览器已关闭，未完成登录")
            else:
                lw.write_state(acc_id, "error", "等待登录超时（10 分钟），请重试")
    finally:
        _kill_tree(proc)
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        for _ in range(10):
            shutil.rmtree(profile, ignore_errors=True)
            if not profile.exists():
                break
            time.sleep(0.3)
