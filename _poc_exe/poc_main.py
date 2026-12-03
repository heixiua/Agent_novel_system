"""exe 外壳 POC 入口：打包后双击起后端。

不依赖 PROJECT_ROOT（打包后 _MEIPASS 会算错），全部用环境变量显式指定：
- DATA_DIR          → 运行数据目录（用测试目录，不碰真实 storage）
- NOVEL_ENGINE_DIR  → engine/ 源码目录
- NOVEL_LIBRARY_DIR → library/ 目录（config 里如支持）
- PORT              → 监听端口（避免和 dev server 8770 冲突）
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 项目真实根：exe 放在 <root>/_poc_exe/dist/novel-backend-poc/ 下，往上三级回到 root
HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
PROJECT_ROOT = HERE.parent.parent.parent if getattr(sys, "frozen", False) else HERE.parent
os.environ.setdefault("DATA_DIR", str(PROJECT_ROOT / "_poc_exe" / "test_storage"))
os.environ.setdefault("NOVEL_ENGINE_DIR", str(PROJECT_ROOT / "engine"))
os.environ.setdefault("PORT", "8790")

import uvicorn  # noqa: E402

from server._win_loop_patch import patch_windows_event_loop  # noqa: E402


def main() -> None:
    patch_windows_event_loop()
    port = int(os.environ.get("PORT", "8790"))
    print(f"[POC] data_dir={os.environ['DATA_DIR']}")
    print(f"[POC] engine_dir={os.environ['NOVEL_ENGINE_DIR']}")
    print(f"[POC] listen 127.0.0.1:{port}")
    # frozen 模式下 uvicorn 的字符串导入会失败，直接传 app 对象
    from server.app import app
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
