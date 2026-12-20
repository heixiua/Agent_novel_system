"""书的文件根目录：把「数据目录内绝对路径」收成可搬移的相对路径。

第七轮 O1：
- 旧库 books.content_root 存的是绝对路径，复制/搬迁 DATA_DIR 后仍指向旧目录，
  「整理全书档案」会把文件写进上一轮证据目录。
- 新口径：数据目录内的书存相对路径 ``<owner_id>/<slug>``，读时经 safe_join
  拼到**当前** ``settings.data_path``；外部书（用户自己选的目录）保留绝对路径，
  并显式标 ``external=True``，不再静默当内部书处理。

实现上保留物理列名 ``books.content_root``，避免打包版没有 alembic 时重建表；
ORM 属性 ``Book.content_root`` 由本模块的 resolver 动态给出当前数据目录下的
绝对路径，所以既有 ``Path(book.content_root)`` 调用点不用逐个改。
"""
from __future__ import annotations

import os
from pathlib import Path

from lib.config import settings
from lib.path_safety import PathEscapeError, safe_join

_PATH_SEP = "/\\"


def _clean_rel(value: str) -> str:
    """只接受数据目录内的相对书目录；拒绝 ``..`` 和绝对路径段。"""
    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        return ""
    if Path(raw).is_absolute():
        return ""
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return ""
    return "/".join(parts)


def _within_data(path: Path) -> str | None:
    """若 path 在当前 data_dir 内，返回相对 posix 路径；否则 None。"""
    try:
        data = settings.data_path.resolve()
        p = path.expanduser().resolve()
        return p.relative_to(data).as_posix()
    except (OSError, ValueError):
        return None


def normalize_book_root(
    raw: str | None,
    owner_id: str | None,
    slug: str | None,
    *,
    data_path: Path | None = None,
) -> tuple[str, bool]:
    """把任意历史/新建的 content_root 规范成 (存储值, 是否外部书)。

    - 空值：内部书 → ``<owner>/<slug>``
    - 相对值：规范成 posix，仍为内部书
    - 绝对路径且在 data_dir 内：转相对
    - 绝对路径在 data_dir 外，但当前 data_dir 下已有同名书目录：按搬迁处理，转相对
    - 其余绝对路径：外部书，保留绝对路径并标 external=True
    """
    data = Path(data_path) if data_path is not None else settings.data_path
    raw_s = str(raw or "").strip()
    rel = _clean_rel(raw_s)
    if rel:
        return rel, False

    if raw_s:
        try:
            p = Path(raw_s).expanduser()
        except OSError:
            p = Path("")
        if p.is_absolute():
            try:
                data_r = data.resolve()
                p_r = p.resolve()
                return p_r.relative_to(data_r).as_posix(), False
            except (OSError, ValueError):
                pass
            # 复制/搬迁场景：旧绝对路径失效，但新 data_dir 下已有 <owner>/<slug>
            if owner_id and slug:
                candidate = data / owner_id / slug
                if candidate.is_dir():
                    return f"{owner_id}/{slug}", False
            return raw_s, True

    if owner_id and slug:
        return f"{owner_id}/{slug}", False
    # 理论上不会到这里（books.owner_id/slug 非空），保守返回空串，调用方会报错
    return "", False


def resolve_book_root(
    stored: str | None,
    owner_id: str | None,
    slug: str | None,
    external: bool = False,
) -> Path:
    """把存储值解析成当前 data_dir 下的绝对路径（或外部书原绝对路径）。"""
    raw = str(stored or "").strip()
    if not raw:
        return Path("")
    p = Path(raw).expanduser()
    if p.is_absolute():
        # 兼容未迁移/外部书：外部书显式保留；旧内部绝对路径优先尝试当前新目录
        rel = _within_data(p)
        if rel:
            return safe_join(settings.data_path, rel)
        if not external and owner_id and slug:
            candidate = settings.data_path / owner_id / slug
            if candidate.is_dir():
                return candidate.resolve()
        return p
    try:
        return safe_join(settings.data_path, raw)
    except PathEscapeError:
        # 脏数据（../）不能逃出数据目录；退回该书的规范目录
        if owner_id and slug:
            return safe_join(settings.data_path, owner_id, slug)
        raise


def stored_content_root(book) -> str:
    """供迁移/回执使用：读取物理存储值，不触发 resolver。"""
    return str(getattr(book, "content_root_rel", "") or "")


def is_external(book) -> bool:
    """判断书籍内容目录是否标记为外部存放。"""
    return bool(getattr(book, "content_root_external", False))


def display_root(book) -> str:
    """不含用户主目录的展示值：内部书显示相对路径，外部书显示 basename。"""
    stored = stored_content_root(book)
    if is_external(book):
        name = Path(stored).name
        return f"external:{name}" if name else "external"
    return stored or ""


def _env_data_dir() -> str:
    return os.environ.get("DATA_DIR", "").strip()
