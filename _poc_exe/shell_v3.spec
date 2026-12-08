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

# 内嵌前端构建产物 + 引擎配置（providers.json 等）
datas = [
    (ROOT + r"\frontend\dist", "frontend/dist"),
    (ROOT + r"\engine\config", "engine/config"),
    # engine 顶层 .py（api_client / web_ai_client / subscription_client 等）
    # 必须作为数据带进去；settings.engine_path=MEIPASS/engine，import 从这里找
    (ROOT + r"\engine", "engine"),
    # prompt 注册制真源（registry.py 从 __file__/prompts 读，打包后必须带）
    (ROOT + r"\backend\server\prompting\prompts", "server/prompting/prompts"),
    # webai2api 是 vendored 包（不在 site-packages），collect_submodules 抓不到，
    # 直接把整个包目录作为数据带进去，运行时从 _MEIPASS 导入
    (BACKEND + r"\webai2api", "webai2api"),
] + _data_extra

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
