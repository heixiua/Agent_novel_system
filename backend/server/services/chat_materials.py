"""AI 会话的书级材料装配（文件真源 + 预算截断 + 清单一致）。

与 production.assemble_context 的区别：
- production 面向“写第 N 章”的 6 件装配；
- 本模块面向 AI 会话，0 章也要能拿到总纲/卷纲/章纲卡/设定/角色/伏笔。

T1：材料清单由代码确定性生成；注入给模型的文本与清单同源，不靠 AI 自觉。
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable

DEFAULT_CHAT_BUDGET = 24000
PER_ITEM_LIMIT = 6000

# (key, label, 候选路径)
BOOK_FILES: list[tuple[str, str, tuple[str, ...]]] = [
    ("master", "总纲", ("outlines/总纲.md", "outlines/01_大纲与规划/总纲.md")),
    ("volume", "卷纲", ("outlines/卷纲.md", "outlines/01_大纲与规划/卷纲.md")),
    ("setting", "设定", ("canon/设定.md",)),
    ("characters", "角色", ("canon/角色.md",)),
    ("foreshadow", "伏笔", ("canon/伏笔.md",)),
]


def _first_file(root: Path, rels: Iterable[str]) -> tuple[str, Path] | None:
    for rel in rels:
        p = root / rel
        if p.is_file():
            return rel.replace("\\", "/"), p
    return None


def _card_specs(root: Path, chapter: int | None) -> list[tuple[str, str, str, Path]]:
    """返回 (key, label, rel, path)。有章取 canonical 单卡；0 章取现有全部卡。"""
    cards_dir = root / "outlines" / "02_章纲卡"
    out: list[tuple[str, str, str, Path]] = []
    if chapter:
        rel = f"outlines/02_章纲卡/第{chapter:02d}章.md"
        p = root / rel
        if p.is_file():
            out.append(("card", f"章纲卡 · 第{chapter}章", rel, p))
        else:
            # 兼容旧书：canonical 缺失时只读 fallback 到旧路径；新写入仍只走 canonical。
            old_rel = f"outlines/第{chapter:02d}章章纲.md"
            old = root / old_rel
            if old.is_file():
                out.append(("card", f"章纲卡 · 第{chapter}章（旧路径）", old_rel, old))
        return out
    if cards_dir.is_dir():
        for p in sorted(cards_dir.glob("第*章.md")):
            rel = p.relative_to(root).as_posix()
            out.append((f"card:{p.stem}", f"章纲卡 · {p.stem}", rel, p))
    return out


def build_chat_materials(
    root: Path,
    chapter: int | None = None,
    disabled: Iterable[str] = (),
    budget: int = DEFAULT_CHAT_BUDGET,
    draft_text: str = "",
) -> dict:
    """确定性装配会话材料。返回 items 清单 + 实际注入 text + 可用路径。"""
    blocked = {str(x) for x in disabled if x}
    specs: list[tuple[str, str, str | None, Path | None]] = []
    for key, label, rels in BOOK_FILES:
        hit = _first_file(root, rels)
        specs.append((key, label, hit[0] if hit else rels[0], hit[1] if hit else None))
    specs.extend(_card_specs(root, chapter))

    items: list[dict] = []
    lines: list[str] = ["## 已挂载材料（系统按预算自动装配）"]
    paths: set[str] = set()
    remaining = budget
    included_count = 0

    for key, label, rel, path in specs:
        raw = ""
        missing = path is None
        if path is not None:
            raw = path.read_text(encoding="utf-8", errors="replace")
            missing = not raw.strip()
        selected = key not in blocked
        cap = min(PER_ITEM_LIMIT, max(0, remaining))
        text = raw[:cap]
        truncated = len(raw) > len(text)
        included = len(text) if selected and not missing else 0
        if selected and not missing and included:
            remaining -= included
            included_count += 1
            paths.add(rel or "")
            note = "已截断" if truncated else ""
            head = f"### {label}（来源：{rel}；{included} 字" + (f"；{note}" if note else "") + "）"
            lines.append(head)
            lines.append(text)
        items.append({
            "key": key,
            "label": label,
            "path": rel or "",
            "bytes": len(raw.encode("utf-8")),
            "chars": len(raw),
            "included_chars": included,
            "selected": selected,
            "missing": missing,
            "truncated": truncated,
            "preview": raw[:120].replace("\n", " "),
        })

    if chapter and draft_text.strip() and "draft" not in blocked:
        rel = f"chapters/第{chapter:02d}章.md"
        raw = draft_text
        cap = min(12000, max(0, remaining))
        text = raw[:cap]
        truncated = len(raw) > len(text)
        included = len(text)
        if included:
            remaining -= included
            included_count += 1
            paths.add(rel)
            lines.append(f"### 当前草稿（{rel}，含未保存修改；{included} 字" + ("；已截断）" if truncated else "）"))
            lines.append(text)
        items.append({
            "key": "draft",
            "label": f"当前草稿 · 第{chapter}章",
            "path": rel,
            "bytes": len(raw.encode("utf-8")),
            "chars": len(raw),
            "included_chars": included,
            "selected": True,
            "missing": False,
            "truncated": truncated,
            "preview": raw[:120].replace("\n", " "),
        })

    if included_count == 0:
        lines.append("（本次没有可用材料；不要假称读过文件，缺什么直说）")

    text = "\n\n".join(lines)
    return {
        "items": items,
        "text": text,
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "text_chars": len(text),
        "paths": paths,
        "budget": budget,
        "used_chars": sum(i["included_chars"] for i in items),
        "included_count": included_count,
        "missing": [i["label"] for i in items if i["missing"] and i["selected"]],
    }
