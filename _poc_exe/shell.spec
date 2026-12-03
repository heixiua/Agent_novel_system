# -*- mode: python ; coding: utf-8 -*-
"""POC v2 spec：后端 + pywebview 单进程外壳（onedir）。"""
from PyInstaller.utils.hooks import collect_submodules

BACKEND = r"D:\AI sandbox\dsh-sandbox\Replicate_anything\backend"

hidden = []
for mod in ("uvicorn", "fastapi", "sqlalchemy", "aiosqlite", "pydantic_settings", "webview"):
    hidden += collect_submodules(mod)
hidden += ["sqlite3", "clr"]  # clr = pythonnet（pywebview Windows 后端依赖）

a = Analysis(
    [r"D:\AI sandbox\dsh-sandbox\Replicate_anything\_poc_exe\shell_main.py"],
    pathex=[BACKEND],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="novel-shell-poc",
    debug=False,
    console=True,   # POC 保留控制台看输出；正式版改 False
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name="novel-shell-poc")
