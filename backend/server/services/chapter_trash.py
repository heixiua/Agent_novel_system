"""章节回收站：删除 = 移进 `chapters/_trash/` + sidecar 元数据，产品内可列可一键恢复。

为什么不是"只把文件改名成 .deleted"（内测 P2-13 / P2-09）：
- 留在 chapters/ 里越堆越乱，用户只能在资源管理器里人工翻；
- 没有元数据，重建索引时标题只能写 ""，恢复后变「未命名」。

布局（同名冲突用时间戳区分）：
    chapters/_trash/第100章.20261205_181500_123.deleted.md
    chapters/_trash/第100章.20261205_181500_123.deleted.json
        {"title": "...", "number": 100, "ts": "...", "rel_path": "chapters/第100章.md", "bytes": 1234}

兼容旧版：`chapters/第02章.<ts>.deleted.md`（没有 sidecar）也能列出/恢复，
标题按「sidecar → 正文首行 → 文件名」回填，绝不写「未命名」。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from lib.textfmt import title_from_path, title_from_text

_CH_RE = re.compile(r"第\s*(\d+)\s*章")
_DELETED_RE = re.compile(r"^(?P<stem>.+)\.(?P<ts>\d{8}_\d{6}_\d{3})\.deleted\.md$")


def trash_dir(root: Path) -> Path:
    """返回并创建书内章节回收站目录。"""
    d = root / "chapters" / "_trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sidecar_for(file: Path) -> Path:
    return file.with_suffix(".json")


def move_to_trash(root: Path, path: Path, number: int, title: str, rel_path: str) -> dict:
    """把章节正文移进回收站并写 sidecar；读回校验（T3）。返回元信息。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    d = trash_dir(root)
    target = d / f"{path.stem}.{ts}.deleted{path.suffix}"
    size = path.stat().st_size if path.is_file() else 0
    path.rename(target)
    meta = {
        "title": title or "",
        "number": number,
        "ts": datetime.now().isoformat(timespec="seconds"),
        "rel_path": rel_path,
        "bytes": size,
    }
    side = _sidecar_for(target)
    side.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    back = json.loads(side.read_text(encoding="utf-8-sig"))
    if back.get("number") != number or back.get("title") != meta["title"]:
        raise OSError("回收站元数据写入后读回不一致")
    if not target.is_file():
        raise OSError("正文移入回收站失败（文件不存在）")
    return {
        "file": target.name,
        "rel_path": f"chapters/_trash/{target.name}",
        "bytes": size,
        "title": meta["title"],
        "number": number,
        "ts": meta["ts"],
    }


def _candidates(root: Path) -> list[Path]:
    out: list[Path] = []
    d = root / "chapters" / "_trash"
    if d.is_dir():
        out.extend(d.glob("*.deleted.md"))
    # 旧版：直接躺在 chapters/ 里的 .deleted
    ch = root / "chapters"
    if ch.is_dir():
        out.extend(ch.glob("*.deleted.md"))
    return sorted(out, key=lambda p: p.stat().st_mtime, reverse=True)


def _number_of(file: Path, meta: dict) -> int:
    try:
        n = int(meta.get("number") or 0)
        if n > 0:
            return n
    except (TypeError, ValueError):
        pass
    m = _CH_RE.search(file.name)
    return int(m.group(1)) if m else 0


def list_trash(root: Path) -> list[dict]:
    """列出回收站里的章节（元数据 + 回填后的标题）。"""
    items: list[dict] = []
    for f in _candidates(root):
        meta: dict = {}
        side = _sidecar_for(f)
        if side.is_file():
            try:
                meta = json.loads(side.read_text(encoding="utf-8-sig"))
            except Exception:
                meta = {}
        number = _number_of(f, meta)
        title = str(meta.get("title") or "")
        if not title:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            title = title_from_text(text, number) or title_from_path(f"第{number}章.md", number)
        m = _DELETED_RE.match(f.name)
        ts = meta.get("ts") or (m.group("ts") if m else "")
        try:
            size = f.stat().st_size
        except OSError:
            size = 0
        items.append(
            {
                "file": f.name,
                "number": number,
                "title": title,
                "bytes": size,
                "deleted_at": ts,
                "in_subdir": f.parent.name == "_trash",
            }
        )
    return items


def restore(root: Path, file_name: str) -> dict:
    """把回收站里的一份正文恢复回 `chapters/第NN章.md`。

    返回 {number, title, rel_path, text}；章号被占用等冲突由调用方转 409。
    """
    name = (file_name or "").strip()
    if "/" in name or "\\" in name or ".." in name:
        raise ValueError("非法的回收站文件名")
    if not name.endswith(".deleted.md"):
        raise ValueError("不是章节回收站文件")
    src = None
    for cand in (root / "chapters" / "_trash" / name, root / "chapters" / name):
        if cand.is_file():
            src = cand
            break
    if src is None:
        raise FileNotFoundError(name)

    meta: dict = {}
    side = _sidecar_for(src)
    if side.is_file():
        try:
            meta = json.loads(side.read_text(encoding="utf-8-sig"))
        except Exception:
            meta = {}
    number = _number_of(src, meta)
    if number <= 0:
        raise ValueError("文件名里没有章号，无法恢复（文件名应含「第N章」）")

    text = src.read_text(encoding="utf-8", errors="replace")
    title = str(meta.get("title") or "") or title_from_text(text, number) or title_from_path(f"第{number}章.md", number)

    rel = f"chapters/第{number:02d}章.md"
    dst = root / rel
    if dst.exists():
        raise FileExistsError(f"第 {number} 章已经存在，不能直接恢复（先改名或删掉现有章节）")

    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
    if not dst.is_file():
        raise OSError("恢复后目标文件不存在")
    # sidecar 随正文一起清掉，避免回收站里留孤儿记录
    try:
        if side.is_file():
            side.unlink()
    except OSError:
        pass
    return {"number": number, "title": title, "rel_path": rel, "text": text,
            "restored_from": name}
