# -*- mode: python ; coding: utf-8 -*-
"""POC spec：只打后端 + 依赖，engine/library 用外部路径 env 指向。"""
from PyInstaller.utils.hooks import collect_submodules

BACKEND = r"D:\AI sandbox\dsh-sandbox\Replicate_anything\backend"

hidden = []
for mod in ("uvicorn", "fastapi", "sqlalchemy", "aiosqlite", "pydantic_settings"):
    hidden += collect_submodules(mod)
hidden += ["sqlite3"]

a = Analysis(
    [r"D:\AI sandbox\dsh-sandbox\Replicate_anything\_poc_exe\poc_main.py"],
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
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="novel-backend-poc",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="novel-backend-poc",
)
