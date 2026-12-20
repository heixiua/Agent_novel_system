"""SceneSim 世界数据读取：角色卡 / 数字清单 / 关系图谱（只读 canon，不调 LLM）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from server.services.scene_sim.primitives import SceneSimError


def read_text(path: Path) -> str:
    """读取文本文件，文件不存在返回空串。"""
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def clean_text(v: Any, limit: int = 0) -> str:
    """压缩空白并去首尾空格，可选截断到 limit 字。"""
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s[:limit] if limit else s


def as_list(v: Any, limit: int = 0) -> list[str]:
    """把任意值转成清洗后的字符串列表，可选截断数量。"""
    if isinstance(v, list):
        out = [clean_text(x) for x in v if clean_text(x)]
    elif v:
        out = [clean_text(v)]
    else:
        out = []
    return out[:limit] if limit else out


def load_characters(root: Path) -> dict[str, dict[str, Any]]:
    """读 canon/characters.json，按 id/name 建索引。"""
    p = root / "canon" / "characters.json"
    if not p.is_file():
        raise SceneSimError("canon/characters.json 不存在，场景模拟没有角色卡")
    try:
        data = json.loads(read_text(p))
    except json.JSONDecodeError as e:
        raise SceneSimError(f"canon/characters.json 不是合法 JSON：{e}") from e
    entries = data.get("characters") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise SceneSimError("canon/characters.json 里没有 characters 数组")
    chars: dict[str, dict[str, Any]] = {}
    for c in entries:
        if not isinstance(c, dict):
            continue
        name = clean_text(c.get("id") or c.get("name"))
        if not name:
            continue
        chars[name] = c
    if not chars:
        raise SceneSimError("canon/characters.json 里没有可用角色")
    return chars


def load_numbers(root: Path) -> dict[str, Any]:
    """读 canon/numbers.json；没有就返回空，不阻断老书。"""
    p = root / "canon" / "numbers.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(read_text(p))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    facts = [f for f in (data.get("facts") or []) if isinstance(f, dict)]
    forbidden = as_list(data.get("forbidden"))
    return {"facts": facts, "forbidden": forbidden}


def numbers_text(numbers: dict[str, Any]) -> str:
    """把数字清单词典渲染成多行提示文本，缺数据给占位。"""
    facts = numbers.get("facts") or []
    if not facts:
        return "（无数字清单）"
    rows = []
    for f in facts:
        rows.append(f"- {f.get('key')}: {f.get('value')}（可用说法：{'、'.join(as_list(f.get('aliases')))}）")
    if numbers.get("forbidden"):
        rows.append("- 全章禁用值：" + "、".join(as_list(numbers.get("forbidden"))))
    return "\n".join(rows)


def load_world_relations(root: Path) -> list[dict[str, Any]]:
    """读 canon/世界观图谱.json 的 relations；只取边，不整图塞进 prompt。"""
    p = root / "canon" / "世界观图谱.json"
    if not p.is_file():
        return []
    try:
        data = json.loads(read_text(p))
    except json.JSONDecodeError:
        return []
    relations = data.get("relations") if isinstance(data, dict) else None
    if not isinstance(relations, list):
        return []
    return [r for r in relations if isinstance(r, dict) and r.get("source") and r.get("target")]


def relations_text(relations: list[dict[str, Any]], limit: int = 6) -> str:
    """把关系列表渲染成多行文本，最多取 limit 条。"""
    rows: list[str] = []
    for r in relations[:limit]:
        src = clean_text(r.get("source"))
        target = clean_text(r.get("target"))
        rel = clean_text(r.get("relation")) or "相关"
        tension = clean_text(r.get("tension"))
        if tension:
            rows.append(f"- {src} —{rel}→ {target}：{tension}")
        else:
            rows.append(f"- {src} —{rel}→ {target}")
    return "\n".join(rows) or "（无关系图谱；不要替角色编关系）"


def relations_for_scene(
    relations: list[dict[str, Any]],
    scene: dict[str, Any],
    chars: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """按在场人物/地点取局部关系；不是整张图谱。"""
    present = [str(n) for n in (scene.get("present") or []) if str(n)]
    hay = " ".join(
        str(scene.get(k) or "")
        for k in ("title", "location", "goal", "conflict", "turn", "result")
    ) + " " + " ".join(present)
    matched: list[dict[str, Any]] = []
    for r in relations:
        src = str(r.get("source") or "")
        target = str(r.get("target") or "")
        endpoints = (src, target)
        if any(ep and (ep in hay or any(name in ep for name in present)) for ep in endpoints):
            matched.append(r)
            continue
        for name in present:
            # 角色描述里常提到别人（周砚的描述就提到胡师爷），不能拿描述去扩大关系；
            # 只用职位/身份做弱关联，真正的局部关系由地点和在场人名命中。
            blob = str((chars.get(name) or {}).get("role") or "")
            if any(ep and ep in blob for ep in endpoints):
                matched.append(r)
                break
    # 去重，避免同一关系因多个人名重复注入。
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for r in matched:
        key = (str(r.get("source")), str(r.get("target")), str(r.get("relation")))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out[:8]