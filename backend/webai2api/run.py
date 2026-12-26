"""源码态登录子进程入口：`python -m webai2api.run --login <account_id>`。

打包态由 `_poc_exe/shell_v3.py` 识别 `--login` 并调用 `run_webview_login`；
源码态由 `webai2api/login.py::_helper_cmd()` 启动本文件。

必须把 `user_data_dir()` 重定向到主进程同一个 gateway 数据目录，
否则登录子进程读到空 db，找不到账号，登录永远停在「正在打开内置浏览器…」。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _configure_clr() -> None:
    """为 pywebview 选一个能加载 System.Windows.Forms 的 pythonnet 运行时。

    .NET Framework 4.x 把 D: 等工作盘视为远程位置，加载 Python.Runtime.dll
    会报 0x80131515；本机装有 .NET 10 Desktop 时改走 coreclr 即可。
    没有 .NET Core 的机器回退默认 netfx，保持原有行为。
    """
    cfg = Path(__file__).resolve().parent / "coreclr.runtimeconfig.json"
    os.environ.setdefault("PYTHONNET_RUNTIME", "coreclr")
    os.environ.setdefault("PYTHONNET_CORECLR_RUNTIME_CONFIG", str(cfg))
    try:
        import clr  # noqa: F401

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("Microsoft.Win32.SystemEvents")
    except Exception:
        os.environ.pop("PYTHONNET_RUNTIME", None)
        os.environ.pop("PYTHONNET_CORECLR_RUNTIME_CONFIG", None)


def main() -> None:
    if "--login" not in sys.argv:
        print("用法：python -m webai2api.run --login <account_id>", file=sys.stderr)
        sys.exit(2)
    idx = sys.argv.index("--login")
    if idx + 1 >= len(sys.argv):
        print("缺少 account_id", file=sys.stderr)
        sys.exit(2)
    acc_id = sys.argv[idx + 1]

    gw_data = os.environ.get("WEBAI2API_DATA_DIR", "").strip()
    if not gw_data:
        # 未从主进程继承时回退到 settings.data_path/web_ai/gateway
        backend_dir = Path(__file__).resolve().parent.parent
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        from lib.config import settings

        gw_data = str(settings.data_path / "web_ai" / "gateway")
    data_dir = Path(gw_data)
    data_dir.mkdir(parents=True, exist_ok=True)

    from webai2api import paths as wpaths

    wpaths.user_data_dir = lambda: data_dir  # type: ignore[assignment]

    _configure_clr()
    from webai2api import login as wlogin
    from webai2api.login_webview import run_webview_login

    try:
        run_webview_login(acc_id)
    except Exception as exc:  # noqa: BLE001
        raw = str(exc)
        if any(k in raw for k in ("GetMethod", "LoadWithPartialName", "Python.Runtime", "pythonnet")):
            msg = ("内置浏览器在当前 .NET 环境无法启动"
                   "（请改用「自定义模型」或「豆包 CLI 扫码」通道；"
                   f"技术详情：{raw[:160]}）")
        else:
            msg = f"内置浏览器启动失败：{raw[:300]}"
        wlogin.write_state(acc_id, "error", msg[:400])


if __name__ == "__main__":
    main()
