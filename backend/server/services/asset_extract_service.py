"""本章设定候选：LLM 只出候选，机器验证据/类型/重复，人勾选后才入库。

为什么不全自动写：
- 设定是后续几十章都要遵守的硬事实，错一条会污染整本书；
- LLM 会把“气氛”当设定、把同一件东西换三个名字；
- 所以这里只做 dry-run，证据必须是本章原文子串，入库必须人工确认。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.path_safety import safe_join

KIND_LABELS: dict[str, str] = {
    "character": "角色",
    "place": "地点",
    "item": "物品",
    "org": "组织·势力",
    "event": "事件",
    "concept": "概念·规则",
    "suspense": "悬念",
}
KIND_ORDER = {k: i for i, k in enumerate(KIND_LABELS)}
ALLOWED_KINDS = tuple(KIND_LABELS)

# 只用于“名字归一”的前缀；不改变入库显示名以外的任何东西。
_KIND_PREFIXES = (
    "角色", "人物", "地点", "场景", "物品", "道具", "组织", "势力",
    "事件", "概念", "规则", "设定", "悬念", "伏笔",
)

_BAD_NAMES = {
    "他", "她", "它", "他们", "她们", "众人", "有人", "某人", "这里", "那里",
    "这个世界", "主角", "作者", "读者", "旁白",
}

_CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}


def normalize_kind(raw: Any) -> str:
    """把中文或别名类型归一为内部 kind，不识别返回空串。"""
    s = str(raw or "").strip().lower()
    if s in KIND_LABELS:
        return s
    for kind, label in KIND_LABELS.items():
        if s == label or s == label.replace("·", "") or s == label.replace("·", "/"):
            return kind
    aliases = {
        "人物": "character", "角色卡": "character",
        "场景": "place", "地点卡": "place",
        "道具": "item", "物品卡": "item",
        "势力": "org", "组织": "org", "组织势力": "org",
        "事件卡": "event",
        "规则": "concept", "设定": "concept", "概念": "concept",
        "伏笔": "suspense", "悬念卡": "suspense",
    }
    return aliases.get(s, "")


def normalize_name(raw: Any) -> str:
    """清洗名称（压缩空白、去前缀与标点），返回至多 60 字。"""
    s = re.sub(r"\s+", " ", str(raw or "")).strip(" 　#：:·-—")
    for prefix in _KIND_PREFIXES:
        for sep in ("：", ":"):
            if s.startswith(prefix + sep):
                s = s[len(prefix) + 1 :].strip()
                break
        if s.startswith(prefix + "·"):
            s = s[len(prefix) + 1 :].strip()
    return s[:60]


def _squash(s: Any) -> str:
    return re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", str(s or ""))


def _clean_text(s: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def read_chapter_text(root: Path | str, chapter: int) -> str:
    """读取指定章号的正文文件，找不到返回空串。"""
    root = Path(root)
    for name in (f"第{int(chapter):02d}章.md", f"第{int(chapter)}章.md"):
        p = root / "chapters" / name
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")
    return ""


def latest_chapter(root: Path | str) -> int:
    """返回 chapters 目录下最大章号，无章节返回 0。"""
    root = Path(root)
    nums: list[int] = []
    for p in (root / "chapters").glob("第*章.md"):
        m = re.search(r"第(\d+)章", p.name)
        if m:
            nums.append(int(m.group(1)))
    return max(nums) if nums else 0


def _unwrap(raw: Any) -> list:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for key in ("candidates", "items", "assets", "data"):
            arr = raw.get(key)
            if isinstance(arr, list):
                return arr
    return []


def validate_candidates(
    raw: Any,
    chapter_text: str,
    chapter: int,
    existing: set[tuple[str, str]] | None = None,
) -> tuple[list[dict], list[str]]:
    """机器校验：类型白名单、名称、摘要、证据原文子串、去重。

    返回 (合格候选, 拒绝原因)。不会写库、不会改文件。
    """
    items = _unwrap(raw)
    if not items:
        return [], ["LLM 返回不是候选数组，或数组为空"]

    existing = existing or set()
    seen: set[tuple[str, str]] = set()
    valid: list[dict] = []
    rejected: list[str] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            rejected.append(f"[{i}] 不是对象")
            continue
        kind = normalize_kind(item.get("kind"))
        if not kind:
            rejected.append(f"[{i}] 未知类型：{str(item.get('kind') or '')[:20]}")
            continue
        name = normalize_name(item.get("name"))
        if len(name) < 1:
            rejected.append(f"[{i}] 名称为空")
            continue
        if name in _BAD_NAMES:
            rejected.append(f"[{i}] 名称太泛，不能当设定：{name}")
            continue
        summary = _clean_text(item.get("summary"), 240)
        if not summary:
            rejected.append(f"[{i}] {name} 缺摘要")
            continue
        evidence = _clean_text(item.get("evidence"), 180).strip("「」\"'“”")
        if len(evidence) < 4:
            rejected.append(f"[{i}] {name} 证据太短")
            continue
        if evidence not in chapter_text and _squash(evidence) not in _squash(chapter_text):
            rejected.append(f"[{i}] {name} 证据不是本章原文")
            continue
        key = (kind, name.casefold())
        if key in existing:
            rejected.append(f"[{i}] {name} 已存在（{KIND_LABELS[kind]}），跳过")
            continue
        if key in seen:
            rejected.append(f"[{i}] {name} 在本批候选里重复")
            continue
        seen.add(key)
        conf = str(item.get("confidence") or "medium").strip().lower()
        if conf not in _CONFIDENCE_RANK:
            conf = "medium"
        valid.append({
            "kind": kind,
            "kind_label": KIND_LABELS[kind],
            "name": name,
            "summary": summary,
            "evidence": evidence,
            "confidence": conf,
            "chapter": int(chapter),
        })

    valid.sort(key=lambda x: (KIND_ORDER.get(x["kind"], 99), _CONFIDENCE_RANK.get(x["confidence"], 1), x["name"]))
    return valid, rejected


def asset_markdown(cand: dict) -> str:
    """候选入库后的人读文件：摘要 + 原文证据，便于以后追责。"""
    kind_label = cand.get("kind_label") or KIND_LABELS.get(str(cand.get("kind") or ""), "")
    chapter = int(cand.get("chapter") or 0)
    return (
        f"# {cand.get('name', '')}\n\n"
        f"- 类型：{kind_label}\n"
        f"- 摘要：{cand.get('summary', '')}\n\n"
        f"## 原文证据\n\n"
        f"> 第{chapter}章：{cand.get('evidence', '')}\n"
    )


def reserve_asset_path(root: Path | str, kind: str, name: str) -> tuple[str, Path]:
    """给候选分配一个不会覆盖已有文件的 canon/<kind>/<name>.md 路径。"""
    root = Path(root)
    safe_name = "".join(c for c in name if c.isalnum() or c in "-_\u4e00-\u9fff")[:60] or "asset"
    for i in range(1, 100):
        suffix = "" if i == 1 else f"-{i}"
        rel = f"canon/{kind}/{safe_name}{suffix}.md"
        path = safe_join(root, rel)
        if not path.exists():
            return rel, path
    raise RuntimeError(f"同名文件过多，无法分配路径：{kind}/{name}")


def existing_keys(rows: list[tuple[str, str]]) -> set[tuple[str, str]]:
    """把(类型, 名称)列表转成归一化键集合用于去重。"""
    return {(str(k), normalize_name(n).casefold()) for k, n in rows if normalize_name(n)}


def candidates_to_json(valid: list[dict]) -> str:
    """把候选资产列表序列化为带缩进的 JSON 文本。"""
    return json.dumps(valid, ensure_ascii=False, indent=2)
