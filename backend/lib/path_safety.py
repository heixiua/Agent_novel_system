"""路径安全：防目录穿越（我们踩过 /api/edittext 的 ../ 穿越）。

所有接受用户路径的地方必须走 safe_join。
"""
from __future__ import annotations

from pathlib import Path


class PathEscapeError(ValueError):
    """请求的路径逃出了允许的根目录。"""


def safe_join(root: Path | str, *parts: str) -> Path:
    """把 parts 拼到 root 下，并确保结果仍在 root 内。

    先 resolve 再比较，防止 "a/../../etc/passwd" 这类绕过。
    """
    root_p = Path(root).resolve()
    # 逐段拼接，拒绝绝对路径段
    candidate = root_p
    for part in parts:
        if part is None:
            continue
        seg = str(part).replace("\\", "/").strip("/")
        if not seg:
            continue
        if Path(seg).is_absolute():
            raise PathEscapeError(f"不允许绝对路径段: {part}")
        candidate = candidate / seg
    resolved = candidate.resolve()
    if resolved != root_p and root_p not in resolved.parents:
        raise PathEscapeError(f"路径越界: {parts}")
    return resolved


def safe_relpath(root: Path | str, target: Path | str) -> str:
    """把 target 转成相对 root 的 posix 路径；越界抛错。"""
    root_p = Path(root).resolve()
    tgt = Path(target).resolve()
    try:
        return tgt.relative_to(root_p).as_posix()
    except ValueError as e:
        raise PathEscapeError(f"不在根目录内: {target}") from e


def is_within(root: Path | str, target: Path | str) -> bool:
    """判断目标路径是否位于根目录之内（含根本身）。"""
    root_p = Path(root).resolve()
    tgt = Path(target).resolve()
    return tgt == root_p or root_p in tgt.parents
