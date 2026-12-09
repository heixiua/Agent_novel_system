"""Prompt 版本管理（2026-12-09 新增，缺口 #17）。

马良把 system prompt 放 Langfuse 云端（`agent_prompt.md` v32 / sha `e42dcedff142`），
好处是**不改代码就能迭代、能回滚、能灰度**。

墨案原来只有 frontmatter 里的 `version` 字段和 `fingerprint()`，缺的是：
1. **历史**：改过哪些版本、每个版本的 sha 与时间；
2. **回滚**：能回到某一版；
3. **灰度**：同一个 prompt id 可以按比例走不同版本（先小流量验证）。

**设计取舍**：不接外部服务（Langfuse 是马良的选择，不是唯一解）。
用本地文件实现，结构对齐马良的概念：
- 每次改 prompt 文件，自动归档旧版到 `prompts/_history/<id>/v<version>_<sha>.md`
- `_active.json` 记录每个 id 的「当前生效版本」与「灰度比例」
- 灰度用 `book_id` 的稳定哈希取模，**同一本书始终命中同一版本**（避免一章一个风格）
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _prompt_dir() -> Path:
    from server.prompting.registry import _find_prompt_dir

    return _find_prompt_dir()


def _history_root() -> Path:
    d = _prompt_dir() / "_history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _active_file() -> Path:
    return _history_root() / "_active.json"


def _load_active() -> dict[str, Any]:
    p = _active_file()
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def _save_active(data: dict[str, Any]) -> None:
    p = _active_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def archive_current(prompt_id: str) -> dict:
    """把某 prompt 的**当前文件内容**归档进历史（改之前调用）。"""
    from server.prompting.registry import get_prompt

    a = get_prompt(prompt_id)
    hdir = _history_root() / prompt_id
    hdir.mkdir(parents=True, exist_ok=True)
    fp = a.fingerprint
    target = hdir / f"v{a.version}_{fp}.md"
    if target.is_file():
        return {"ok": True, "skipped": True, "reason": "同版本同指纹已归档", "path": str(target)}

    # source 可能是相对 prompting/ 的路径（如 prompting\\prompts\\x.md），也可能绝对路径
    # source 可能是相对 prompting/ 的路径（如 prompting/prompts/x.md），也可能绝对路径
    src: Path | None = None
    if a.source:
        cand = Path(a.source)
        if cand.is_absolute() and cand.is_file():
            src = cand
        else:
            # source 形如 prompting/prompts/chapter_draft.md，而 _prompt_dir() 已指向 prompts/，
            # 所以要把 prompting/prompts/ 整个前缀去掉，只留文件名（2026-12-09 实跑踩过）。
            rel = a.source.replace(chr(92), '/')
            for pref in ('prompting/prompts/', 'prompts/', 'prompting/'):
                if rel.startswith(pref):
                    rel = rel[len(pref):]
                    break
            cand2 = _prompt_dir() / rel
            if cand2.is_file():
                src = cand2
    if src is None:
        return {"ok": False, "error": f"{prompt_id} 找不到源文件（source={a.source}）"}
    shutil.copy2(src, target)
    return {"ok": True, "path": str(target), "version": a.version, "fingerprint": fp,
            "archived_at": _now()}


def list_history(prompt_id: str) -> list[dict]:
    """列某 prompt 的所有历史版本（新的在前）。"""
    hdir = _history_root() / prompt_id
    if not hdir.is_dir():
        return []
    rows = []
    for f in sorted(hdir.glob("v*.md"), reverse=True):
        m = re.match(r"v([^_]+)_([0-9a-f]+)\.md", f.name)
        if not m:
            continue
        rows.append({
            "version": m.group(1),
            "fingerprint": m.group(2),
            "path": str(f.relative_to(_prompt_dir())).replace("\\", "/"),
            "bytes": f.stat().st_size,
            "mtime": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
        })
    return rows


def rollback(prompt_id: str, version: str) -> dict:
    """把某个历史版本写回当前 prompt 文件（回滚）。

    回滚前**先归档当前版本**，保证可再回滚。
    """
    hdir = _history_root() / prompt_id
    if not hdir.is_dir():
        return {"ok": False, "error": f"{prompt_id} 没有历史版本"}
    cands = list(hdir.glob(f"v{version}_*.md"))
    if not cands:
        return {"ok": False, "error": f"{prompt_id} 找不到版本 {version}",
                "available": [x["version"] for x in list_history(prompt_id)]}

    # 先归档当前
    cur = archive_current(prompt_id)

    from server.prompting.registry import get_prompt

    a = get_prompt(prompt_id)
    dst = Path(a.source)
    if not dst.is_file():
        return {"ok": False, "error": f"当前 prompt 源文件不存在：{a.source}"}
    shutil.copy2(cands[0], dst)

    # 清 registry 缓存，让下次 get_prompt 读到新内容
    try:
        from server.prompting import registry as reg

        reg._registry.cache_clear()  # type: ignore[attr-defined]
    except Exception:
        pass

    return {"ok": True, "rolled_back_to": version,
            "backup_of_current": cur.get("path"),
            "note": "已写回，registry 缓存已清；下一次 get_prompt 生效"}


def set_canary(prompt_id: str, percent: int, version: str = "") -> dict:
    """设置灰度：percent% 的书走 version，其余走当前版本。"""
    percent = max(0, min(100, int(percent)))
    data = _load_active()
    data.setdefault(prompt_id, {})
    data[prompt_id]["canary_percent"] = percent
    data[prompt_id]["canary_version"] = version
    data[prompt_id]["updated_at"] = _now()
    _save_active(data)
    return {"ok": True, "prompt_id": prompt_id, "canary_percent": percent,
            "canary_version": version}


def pick_version_for_book(prompt_id: str, book_id: str) -> str:
    """按 book_id 稳定哈希决定走哪个版本。

    **同一本书始终命中同一版本**——否则一章一个文风，读者会觉得换了作者。
    """
    data = _load_active()
    cfg = data.get(prompt_id) or {}
    pct = int(cfg.get("canary_percent") or 0)
    ver = str(cfg.get("canary_version") or "")
    if pct <= 0 or not ver or not book_id:
        return ""
    h = int(hashlib.sha256(f"{prompt_id}:{book_id}".encode()).hexdigest()[:8], 16)
    return ver if (h % 100) < pct else ""


def status() -> dict:
    """总览：每个 prompt 的当前版本、指纹、历史条数、灰度配置。"""
    from server.prompting.registry import list_prompts

    active = _load_active()
    out = []
    for it in list_prompts():
        pid = it["id"]
        hist = list_history(pid)
        cfg = active.get(pid) or {}
        out.append({
            "id": pid,
            "version": it["version"],
            "role": it["role"],
            "vars": len(it.get("vars") or []),
            "history_count": len(hist),
            "latest_history": hist[0]["version"] if hist else "",
            "canary_percent": cfg.get("canary_percent", 0),
            "canary_version": cfg.get("canary_version", ""),
        })
    return {"ok": True, "prompts": out,
            "history_root": str(_history_root().relative_to(_prompt_dir())).replace("\\", "/")}
