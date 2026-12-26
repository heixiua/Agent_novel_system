"""豆包 CLI 通道封装（阶段AR）。

只做三件事，全部走本机 `doubao` 命令，不碰网络协议、不存凭证：
- `start_login()`：启动 `doubao login --qr=png`，解析输出里的二维码图片路径；
- `login_state()`：调 `doubao auth status --verify`，解析登录态；
- `run_prompt()`：调 `doubao -C <workspace> -p <prompt>` 单次执行。

设计约束：
- CLI 路径可配置：环境变量 `DOUBAO_CLI_PATH` > settings.doubao_cli_path（若有）> 本机默认路径；
- `login` 是**常驻等待扫码**的进程：打印 `QR_IMAGE=<png>` 后继续等手机确认。
  所以这里用 Popen 后台读首行并保留进程存活（用 subprocess.run 会一直阻塞到
  超时并把进程杀掉、二维码随之被清理，登录永远无法完成）；其余命令用 subprocess.run。
- `run_prompt` 的 workspace 必须落在 sandbox 根目录内（safe_join / is_within），
  因为豆包 CLI 可以读写任意本地目录，不能被任意路径绕过。
- 超时 / 非零退出 / 路径越界都返回明确 error，不静默当成功。
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from lib.config import settings
from lib.path_safety import PathEscapeError, is_within, safe_join

# 本机默认安装路径（仅作为最后兜底，可通过 env / settings 覆盖）
_DEFAULT_WIN_CLI = r"C:\Users\Administrator\AppData\Roaming\npm\doubao.cmd"
_DEFAULT_READ_TIMEOUT = 30
_DEFAULT_STATE_TIMEOUT = 20
_DEFAULT_PROMPT_TIMEOUT = 120
_QR_MAX_BYTES = 2 * 1024 * 1024

_QR_LINE_RE = re.compile(r"QR_IMAGE=([^\r\n]+)")
_PNG_PATH_RE = re.compile(r"([A-Za-z]:[\\/][^\r\n\"'`]*?\.png|/[^\r\n\"'`]*?\.png)")

# 当前等待扫码的登录进程（模块级：跨请求保留，扫码完成 / 进程退出后清理）
_LOGIN: dict[str, Any] = {"proc": None, "qr_path": ""}


def cli_path() -> str:
    """豆包 CLI 可执行路径：env > settings > 本机默认 / PATH。"""
    env = os.environ.get("DOUBAO_CLI_PATH", "").strip()
    if env:
        return env
    cfg = str(getattr(settings, "doubao_cli_path", "") or "").strip()
    if cfg:
        return cfg
    if os.name == "nt":
        if os.path.isfile(_DEFAULT_WIN_CLI):
            return _DEFAULT_WIN_CLI
        return shutil.which("doubao.cmd") or shutil.which("doubao") or _DEFAULT_WIN_CLI
    return shutil.which("doubao") or "doubao"


def sandbox_root() -> Path:
    """豆包 CLI 允许操作的根目录：env > settings > data_dir/doubao_sandbox。"""
    env = os.environ.get("DOUBAO_SANDBOX_ROOT", "").strip()
    if env:
        return Path(env).resolve()
    cfg = str(getattr(settings, "doubao_sandbox_root", "") or "").strip()
    if cfg:
        return Path(cfg).resolve()
    return (settings.data_path / "doubao_sandbox").resolve()


def _hidden_kwargs() -> dict[str, Any]:
    """Windows 下隐藏子进程控制台窗口（打包为窗口程序时避免闪黑框）。"""
    if os.name != "nt":
        return {}
    return {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))}


def _first_line(text: str, limit: int = 200) -> str:
    for line in (text or "").splitlines():
        s = line.strip()
        if any(n in s for n in ("ERROR:", "RuntimeLock", "failed to open lock file")):
            continue
        if s:
            return s[:limit]
    return ""


def _parse_qr_path(text: str) -> str:
    """从 login 输出解析二维码图片路径：优先 QR_IMAGE=，兜底任意 .png 路径。"""
    for line in (text or "").splitlines():
        m = _QR_LINE_RE.search(line)
        if m:
            p = m.group(1).strip().strip("'\"`，。 ")
            if p:
                return p
    m = _PNG_PATH_RE.search(text or "")
    return m.group(1).strip() if m else ""


def qr_data_url(qr_path: str) -> str:
    """把二维码 PNG 读成 data URL（前端 <img> 不能带 Authorization 头，故用 base64）。"""
    if not qr_path:
        return ""
    try:
        p = Path(qr_path)
        if not p.is_file() or p.suffix.lower() != ".png":
            return ""
        if p.stat().st_size > _QR_MAX_BYTES:
            return ""
        raw = p.read_bytes()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            return ""
        return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    except Exception:  # noqa: BLE001
        return ""


def start_login(read_timeout: int = _DEFAULT_READ_TIMEOUT) -> dict:
    """启动 `doubao login --qr=png`，读到二维码路径后返回并保留进程等待扫码。

    返回：
      {"ok": True, "qr_path": str, "detail": str, "already_logged_in": bool}
      {"ok": False, "qr_path": "", "error": str}
    """
    # 上一次登录进程还活着：先结束，避免两个登录会话抢锁
    old = _LOGIN.get("proc")
    if old is not None and old.poll() is None:
        try:
            old.kill()
        except Exception:  # noqa: BLE001
            pass
    _LOGIN["proc"] = None
    _LOGIN["qr_path"] = ""

    cmd = [cli_path(), "login", "--qr=png"]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **_hidden_kwargs(),
        )
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "qr_path": "", "error": f"无法启动豆包 CLI：{str(e)[:200]}"}

    collected: list[str] = []
    done = threading.Event()

    def _reader() -> None:
        try:
            stream = proc.stdout
            if stream is not None:
                for line in stream:
                    collected.append(line)
                    if "QR_IMAGE=" in line or "已登录" in line or "登录成功" in line:
                        done.set()
        except Exception:  # noqa: BLE001
            pass
        finally:
            done.set()

    threading.Thread(target=_reader, daemon=True).start()
    done.wait(timeout=max(1, int(read_timeout)))
    text = "".join(collected)
    qr_path = _parse_qr_path(text)
    rc = proc.poll()

    if qr_path:
        _LOGIN["proc"] = proc
        _LOGIN["qr_path"] = qr_path
        return {
            "ok": True,
            "qr_path": qr_path,
            "detail": "等待手机扫码确认",
            "already_logged_in": False,
        }

    if rc is not None:
        if rc == 0 and any(k in text for k in ("已登录", "登录成功", "已通过验证")):
            return {
                "ok": True,
                "qr_path": "",
                "detail": _first_line(text) or "当前已登录",
                "already_logged_in": True,
            }
        msg = _first_line(text) or "无输出"
        return {"ok": False, "qr_path": "", "error": f"豆包登录命令失败（退出码 {rc}）：{msg}"}

    # 没读到二维码且进程还挂着：读超时，清掉进程避免僵留
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": False, "qr_path": "", "error": f"等待豆包登录二维码超时（{read_timeout}s）"}


def login_state(timeout: int = _DEFAULT_STATE_TIMEOUT) -> dict:
    """查登录态：`doubao auth status --verify`。返回 {logged_in, detail}。"""
    cmd = [cli_path(), "auth", "status", "--verify"]
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **_hidden_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return {"logged_in": False, "detail": f"查询豆包登录状态超时（{timeout}s）"}
    except Exception as e:  # noqa: BLE001
        return {"logged_in": False, "detail": f"无法调用豆包 CLI：{str(e)[:200]}"}

    out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
    logged = (
        r.returncode == 0
        and any(k in out for k in ("登录成功", "已通过验证", "已登录"))
        and "未登录" not in out
        and "未通过验证" not in out
    )
    if logged:
        detail = _first_line(out) or "已登录"
    else:
        detail = _first_line(out) or f"未登录（退出码 {r.returncode}）"
    return {"logged_in": bool(logged), "detail": detail}


def _resolve_workspace(workspace: str) -> tuple[Path | None, str]:
    """把 workspace 限定在 sandbox 根目录内；越界/不存在返回错误文案。"""
    raw = (workspace or "").strip()
    if not raw:
        return None, "workspace 不能为空"
    root = sandbox_root()
    root.mkdir(parents=True, exist_ok=True)
    try:
        ws = Path(raw)
        if ws.is_absolute():
            if not is_within(root, ws):
                return None, f"工作区路径越界（必须位于 {root} 内）：{raw}"
            resolved = ws.resolve()
        else:
            resolved = safe_join(root, raw)
    except PathEscapeError as e:
        return None, f"工作区路径越界：{e}"
    except Exception as e:  # noqa: BLE001
        return None, f"工作区路径无效：{str(e)[:200]}"
    if not resolved.is_dir():
        return None, f"工作区目录不存在：{resolved}"
    return resolved, ""


def run_prompt(workspace: str, prompt: str, timeout: int = _DEFAULT_PROMPT_TIMEOUT) -> dict:
    """单次调用：`doubao -C <workspace> -p <prompt>`。

    返回 {"ok": bool, "text": str, "error": str}；超时/非零退出/路径越界都显式报错。
    """
    if not (prompt or "").strip():
        return {"ok": False, "text": "", "error": "prompt 不能为空"}
    ws, err = _resolve_workspace(workspace)
    if ws is None:
        return {"ok": False, "text": "", "error": err}

    cmd = [cli_path(), "-C", str(ws), "-p", prompt]
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **_hidden_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "text": "", "error": f"豆包 CLI 执行超时（{timeout}s）"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "text": "", "error": f"无法启动豆包 CLI：{str(e)[:200]}"}

    text = (r.stdout or "").strip()
    if r.returncode != 0:
        detail = (r.stderr or "").strip() or _first_line(r.stdout or "") or "无输出"
        return {"ok": False, "text": text, "error": f"豆包 CLI 失败（退出码 {r.returncode}）：{detail[:300]}"}
    return {"ok": True, "text": text, "error": ""}
