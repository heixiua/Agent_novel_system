# -*- mode: python ; coding: utf-8 -*-
"""正式外壳 v3 spec：内嵌 frontend/dist + engine/config，脱离项目目录。"""
from PyInstaller.utils.hooks import collect_submodules

ROOT = r"D:\AI sandbox\dsh-sandbox\Replicate_anything"
BACKEND = ROOT + r"\backend"

hidden = []
for mod in ("uvicorn", "fastapi", "sqlalchemy", "aiosqlite", "pydantic_settings", "webview",
            "webai2api", "curl_cffi", "wasmtime", "deepseek_pow", "pystray"):
    hidden += collect_submodules(mod)
hidden += ["sqlite3", "clr"]

# AI 通道 API（我方 router）显式声明，避免被裁掉
hidden += ["server.routers.ai_channels", "server.services.web_ai_gateway"]
# 这些模块是在函数内延迟 import 的，PyInstaller 静态分析可能漏掉；
# 缺任一个都会导致运行时 ModuleNotFoundError（档案重建/资产同步/开书/关系抽取）。
hidden += [
    "server.services.archive_build_service",
    "server.services.canon_sync",
    "server.services.book_bootstrap_service",
    "server.services.relation_extract",
    "server.services.chapter_card_service",
    "server.services.asset_extract_service",
]

# wasmtime 的 DLL 必须用 collect_dynamic_libs 收集（否则 frozen 后 load 失败）
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files

binaries = collect_dynamic_libs("wasmtime") + collect_dynamic_libs("curl_cffi")
# deepseek_pow 带 resources/*.wasm，collect_data_files 才能带进去
# （playwright 已移除：豆包 DOM 通道按审查 C-P1 删除，driver 108MB 不再打包）
_data_extra = collect_data_files("deepseek_pow")


def _walk_data_files(src_root, dst_root, skip_dirs=("__pycache__",)):
    """遍历目录构造 PyInstaller datas，跳过开发缓存 __pycache__ 与 .pyc/.pyo。"""
    import os

    skip = set(skip_dirs)
    out = []
    for cur, dirnames, filenames in os.walk(src_root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        rel = os.path.relpath(cur, src_root)
        dst = dst_root if rel == "." else dst_root + "/" + rel.replace("\\", "/")
        for fn in sorted(filenames):
            if fn.lower().endswith((".pyc", ".pyo")):
                continue
            out.append((os.path.join(cur, fn), dst))
    return out


def _engine_data_files():
    """engine 运行数据过滤：排除开发缓存 __pycache__ 与用户审核数据 05_审核台。

    保留顶层 .py 与 config/ gates/ roles/ templates/ 等运行必需内容。
    """
    import os

    return _walk_data_files(
        os.path.join(ROOT, "engine"), "engine", skip_dirs=("__pycache__", "05_审核台")
    )


def _router_subpkg_datas():
    """routers 下与门面同名的子包（production/、assets/）作为数据带入。

    PyInstaller 静态分析识别不了门面里动态挂的 __path__，会把这些子模块报 missing；
    直接复制 .py 到 _MEIPASS/server/routers/<子包>/，frozen 运行时按门面 __path__ 导入。
    """
    import os

    out = []
    for pkg in ("production", "assets"):
        src_root = os.path.join(BACKEND, "server", "routers", pkg)
        if os.path.isdir(src_root):
            out += _walk_data_files(src_root, f"server/routers/{pkg}")
    return out


def _webai2api_data_files():
    """vendored webai2api 源码带入，但排除 __pycache__。"""
    import os

    return _walk_data_files(os.path.join(BACKEND, "webai2api"), "webai2api")


# 上线前独立核查 B2：项目自身与第三方许可证原文随包分发（安装后位于 _internal/LICENSES/）
# PyInstaller 的 datas 目标按目录处理，无法直接给文件改名；先统一暂存为唯一文件名再按目录收集。
def _license_datas():
    import os
    import shutil

    src_items = [
        (ROOT + r"\LICENSE", "LICENSE"),
        (ROOT + r"\NOTICE", "NOTICE"),
        (BACKEND + r"\webai2api\LICENSE", "webai2api-LICENSE"),
        (BACKEND + r"\.venv\Lib\site-packages\pystray-0.19.5.dist-info\COPYING",
         "pystray-COPYING"),
        (BACKEND + r"\.venv\Lib\site-packages\pystray-0.19.5.dist-info\COPYING.LGPL",
         "pystray-COPYING.LGPL"),
        (BACKEND + r"\.venv\Lib\site-packages\certifi-2026.11.20.dist-info\licenses\LICENSE",
         "certifi-LICENSE"),
        (BACKEND + r"\.venv\Lib\site-packages\pyinstaller-6.22.3.dist-info\licenses\COPYING.txt",
         "pyinstaller-COPYING.txt"),
        (BACKEND + r"\.venv\Lib\site-packages\pyinstaller_hooks_contrib-2026.10.dist-info\licenses\LICENSE",
         "pyinstaller-hooks-contrib-LICENSE"),
        (BACKEND + r"\.venv\Lib\site-packages\clr_loader-0.3.1.dist-info\licenses\LICENSE",
         "clr_loader-LICENSE"),
    ]
    stage_dir = os.path.join(ROOT, "_poc_exe", "build", "licenses_stage")
    os.makedirs(stage_dir, exist_ok=True)
    out = []
    for src, name in src_items:
        if not os.path.isfile(src):
            raise FileNotFoundError("许可证原文缺失：" + src)
        dst = os.path.join(stage_dir, name)
        shutil.copy2(src, dst)
        out.append((dst, "LICENSES"))
    return out


_license_datas = _license_datas()

# 内嵌前端构建产物 + 引擎配置（providers.json 等）
datas = [
    (ROOT + r"\frontend\dist", "frontend/dist"),
    (ROOT + r"\engine\config", "engine/config"),
    # engine 顶层 .py（api_client / subscription_client 等）与 config/gates/roles/templates
    # 必须作为数据带进去；settings.engine_path=MEIPASS/engine，import 从这里找。
    # 用 os.walk 过滤：不带 __pycache__ 与 05_审核台（用户审核数据/开发缓存不进发行包）。
    # prompt 注册制真源（registry.py 从 __file__/prompts 读，打包后必须带）
    (ROOT + r"\backend\server\prompting\prompts", "server/prompting/prompts"),
] + _router_subpkg_datas() + _engine_data_files() + _webai2api_data_files() + _data_extra + _license_datas

a = Analysis(
    [ROOT + r"\_poc_exe\shell_v3.py"],
    pathex=[BACKEND],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
    # 测试/开发依赖不进发行包（豆包核验后体积从 72MB 涨到 96MB 就是这些被带进来）
    "pytest", "_pytest", "pytest_asyncio", "pluggy", "iniconfig", "py",
    "PIL", "Pillow", "setuptools", "pip", "wheel", "tkinter",
    "matplotlib", "numpy", "pandas", "scipy", "IPython", "jupyter",
],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MoAn",
    debug=False,
    console=False,   # round2：去黑框（日志重定向到 %LOCALAPPDATA%/MoAn/shell.log）
    icon=r"D:\AI sandbox\dsh-sandbox\Replicate_anything\_poc_exe\moan.ico",
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MoAn")
