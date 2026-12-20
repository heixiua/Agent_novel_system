"""导出落盘：把「导出」从浏览器下载改成后端真写文件。

背景（内测验收 P1-01）：前端用 `Blob + <a download>` 触发下载，WebView2 里
`DownloadStarting` 没人接，文件被静默丢弃，界面还报「已导出」——交付物缺失。
单机版后端就在本机，直接写文件最可靠：写到系统「下载」目录，返回绝对路径。

约定：
- 目标目录：环境变量 MOAN_EXPORT_DIR > %USERPROFILE%\\Downloads > 书目录/exports
- 同名不覆盖：`名字 (2).txt`
- 原子写 + 读回校验（T3）
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# Windows 文件名非法字符 + 控制字符
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_filename(name: str, fallback: str = "导出") -> str:
    """把章节/书名清成合法文件名（保留扩展名中的点）。"""
    n = _BAD.sub("_", (name or "").strip()).strip(" .")
    n = re.sub(r"\s+", " ", n)
    return n[:120] or fallback


def download_dir(content_root: Path | None = None) -> Path:
    """按优先级返回首个可写导出目录，失败抛 OSError。"""
    env = os.environ.get("MOAN_EXPORT_DIR", "").strip()
    cands: list[Path] = []
    if env:
        cands.append(Path(env))
    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    cands.append(home / "Downloads")
    cands.append(home / "下载")
    if content_root is not None:
        cands.append(Path(content_root) / "exports")
    for c in cands:
        try:
            c.mkdir(parents=True, exist_ok=True)
            if os.access(c, os.W_OK):
                return c
        except OSError:
            continue
    raise OSError("找不到可写的导出目录（下载目录不存在且书目录不可写）")


def unique_path(directory: Path, filename: str) -> Path:
    """同名文件不覆盖，依次尝试 `名字 (2).ext`。"""
    p = directory / filename
    if not p.exists():
        return p
    stem, suffix = p.stem, p.suffix
    for i in range(2, 1000):
        q = directory / f"{stem} ({i}){suffix}"
        if not q.exists():
            return q
    raise OSError(f"同名文件过多：{filename}")


def write_text_file(directory: Path, filename: str, text: str) -> Path:
    """原子写文本（UTF-8 无 BOM、LF）并读回校验，返回最终路径。"""
    target = unique_path(directory, safe_filename(filename))
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    if target.read_text(encoding="utf-8") != text:
        raise OSError(f"写入后读回不一致：{target}")
    return target
