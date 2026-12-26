"""源码态登录子进程入口：`python -m webai2api.run --login <account_id>`。

打包态由 `_poc_exe/shell_v3.py` 识别 `--login`；
源码态由 `webai2api/login.py::_helper_cmd()` 启动本文件。

必须把 `user_data_dir()` 重定向到主进程同一个 gateway 数据目录，
否则登录子进程读到空 db，找不到账号，登录永远停在「正在打开内置浏览器…」。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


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
        backend_dir = Path(__file__).resolve().parent.parent
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        from lib.config import settings

        gw_data = str(settings.data_path / "web_ai" / "gateway")
    data_dir = Path(gw_data)
    data_dir.mkdir(parents=True, exist_ok=True)

    from webai2api import paths as wpaths

    wpaths.user_data_dir = lambda: data_dir  # type: ignore[assignment]

    from webai2api.login_cdp import run_cdp_login

    run_cdp_login(acc_id)


if __name__ == "__main__":
    main()
