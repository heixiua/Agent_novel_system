"""知识图谱增量闭环（阶段D，2026-12-20）。

对标马良手册第 14 篇「知识图谱与一致性」：
- 每章定稿后把本章实体/关系增量 upsert 到 ``canon/实体图谱.json``（nodes + edges），
  旧节点/旧边只合并不覆盖（保留最早的 source_chapter / created_at，追加 source_chapters）。
- 写后机检（gate_service.run_entity_graph_check）：
  ① 本章出现但未入库的实体（正文句首候选 / scene events / 待确认实体）；
  ② 与已知图谱冲突（同一实体身份矛盾、物品/地点固定位置矛盾）。
- 图谱状态五态写入 meta：未初始化 / 构建中 / 部分 / 就绪 / 失败（只做数据字段，不做视图）。

边界（硬约束）：
- 不自动改正式设定卡：正式卡只能由人审 promote（entity_promotion.promote_entity）。
- 不覆盖旧节点：重复 ingest 幂等；同 key 只补章号与证据，不改最早来源。
- 阈值/状态/级别全部收在本模块常量，单一口径（T7）。
- 文件即真源：落盘后逐字读回校验（T3）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.path_safety import safe_join

# ── 单一来源常量（T7：阈值不散写） ─────────────────────────────────────────
GRAPH_REL = "canon/实体图谱.json"
GRAPH_VERSION = 1

# 五态状态机（中文为展示/落盘口径，英文 code 供机器判断）
GRAPH_STATE_LABELS: tuple[str, ...] = ("未初始化", "构建中", "部分", "就绪", "失败")
STATE_CODES: dict[str, str] = {
    "未初始化": "uninitialized",
    "构建中": "building",
    "部分": "partial",
    "就绪": "ready",
    "失败": "failed",
}

# 机检级别与 kind
GATE_LEVEL_UNPROMOTED = "P1"
GATE_KIND_UNPROMOTED = "实体未入库"
GATE_LEVEL_CONFLICT = "P1"
GATE_KIND_CONFLICT = "图谱关系冲突"

# 实体名约束（正文候选另由 entity_promotion 要求姓氏+≥2字；图谱允许单字名如「甲/乙」）
MIN_NAME_LEN = 1
MAX_NAME_LEN = 24
MAX_EVIDENCE_LEN = 200
# 位置矛盾只对「不会自己走路」的实体类型判死；角色换场景不算矛盾
LOCATION_FIXED_KINDS: tuple[str, ...] = ("地点", "物品", "组织")
# 新实体正文候选需要至少 2 次主语位出现，压掉「边上两道」这类误切
UNPROMOTED_MIN_TEXT_HITS = 2

_KIND_ALIASES: dict[str, str] = {
    "characters": "角色", "character": "角色", "人物": "角色", "角色": "角色",
    "locations": "地点", "location": "地点", "place": "地点", "地点": "地点", "场景": "地点",
    "items": "物品", "item": "物品", "物品": "物品", "道具": "物品",
    "org": "组织", "organization": "组织", "组织": "组织", "势力": "组织",
    "rule": "规则", "规则": "规则",
    "setting": "设定", "设定": "设定",
    "concept": "概念", "概念": "概念",
}

_STOP_NAMES = {
    "众人", "有人", "那人", "这人", "旁人", "屋里", "门外", "两人", "三人", "一人",
    "大家", "别人", "自己", "我们", "他们", "你们", "咱们", "上头", "下头", "外边",
    "外面", "里面", "左边", "右边", "前面", "后面", "中间", "这儿", "那儿",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_json(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict):
        raise ValueError(f"{path.name} 顶层不是对象")
    return doc


def _write_json_verified(path: Path, doc: dict[str, Any]) -> bool:
    """落盘并逐字读回（T3）。"""
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")
    return path.read_text(encoding="utf-8") == payload


def _graph_path(root: Path) -> Path:
    return safe_join(Path(root), GRAPH_REL)


def _empty_graph(status: str = "未初始化") -> dict[str, Any]:
    ts = _now()
    return {
        "version": GRAPH_VERSION,
        "meta": {
            "status": status,
            "state": STATE_CODES.get(status, "uninitialized"),
            "allowed_states": list(GRAPH_STATE_LABELS),
            "version": GRAPH_VERSION,
            "created_at": ts,
            "updated_at": ts,
            "ingested_chapters": [],
            "last_chapter": 0,
            "node_count": 0,
            "edge_count": 0,
            "conflict_count": 0,
            "last_error": "",
        },
        "nodes": [],
        "edges": [],
        "conflicts": [],
        "failed_chapters": [],
    }


def _normalize_graph(doc: dict[str, Any]) -> dict[str, Any]:
    """兼容手写/旧版图谱：补齐必需键，状态非法时归到失败并留痕。"""
    if not isinstance(doc, dict):
        raise ValueError("实体图谱顶层不是对象")
    base = _empty_graph()
    base.update(doc)
    meta = base.get("meta")
    if not isinstance(meta, dict):
        meta = {}
    for k, v in _empty_graph()["meta"].items():
        meta.setdefault(k, v)
    if meta.get("status") not in GRAPH_STATE_LABELS:
        meta["last_error"] = str(meta.get("last_error") or f"未知状态：{meta.get('status')!r}")
        meta["status"] = "失败"
    meta["state"] = STATE_CODES.get(str(meta.get("status")), "failed")
    meta["allowed_states"] = list(GRAPH_STATE_LABELS)
    base["meta"] = meta
    for key in ("nodes", "edges", "conflicts", "failed_chapters"):
        if not isinstance(base.get(key), list):
            base[key] = []
    return base


def load_graph(root: Path) -> tuple[dict[str, Any], bool]:
    """读图谱；文件不存在返回未初始化空图谱（exists=False）。坏 JSON 抛错不静默。"""
    p = _graph_path(root)
    if not p.is_file():
        return _empty_graph("未初始化"), False
    doc = _read_json(p)
    return _normalize_graph(doc), True


def graph_meta(root: Path) -> dict[str, Any]:
    """只读 meta；文件不存在时给未初始化状态（不落盘）。"""
    try:
        doc, exists = load_graph(root)
        meta = dict(doc.get("meta") or {})
        meta["exists"] = exists
        meta["node_count"] = len(doc.get("nodes") or [])
        meta["edge_count"] = len(doc.get("edges") or [])
        meta["conflict_count"] = len(doc.get("conflicts") or [])
        return meta
    except Exception as e:  # noqa: BLE001
        g = _empty_graph("失败")
        g["meta"]["last_error"] = f"实体图谱解析失败：{e}"
        g["meta"]["exists"] = True
        return g["meta"]


def init_graph(root: Path) -> dict[str, Any]:
    """幂等初始化 canon/实体图谱.json（状态=未初始化）。"""
    try:
        p = _graph_path(root)
        if p.is_file():
            doc, _ = load_graph(root)
            return {"ok": True, "created": False, "saved_to": GRAPH_REL,
                    "meta": doc["meta"], "verified": True}
        doc = _empty_graph("未初始化")
        if not _write_json_verified(p, doc):
            return {"ok": False, "error": "实体图谱.json 读回不一致"}
        return {"ok": True, "created": True, "saved_to": GRAPH_REL,
                "meta": doc["meta"], "verified": True}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"初始化实体图谱失败：{e}"}


def set_graph_status(root: Path, status: str, *, error: str = "") -> dict[str, Any]:
    """显式流转五态（仅允许 GRAPH_STATE_LABELS）；读回校验。"""
    status = str(status or "").strip()
    if status not in GRAPH_STATE_LABELS:
        return {"ok": False, "error": f"状态只能是：{'/'.join(GRAPH_STATE_LABELS)}，收到「{status}」"}
    try:
        p = _graph_path(root)
        if p.is_file():
            doc, _ = load_graph(root)
        else:
            doc = _empty_graph(status)
        meta = doc["meta"]
        meta["status"] = status
        meta["state"] = STATE_CODES[status]
        meta["updated_at"] = _now()
        if error:
            meta["last_error"] = str(error)[:400]
        elif status != "失败":
            meta["last_error"] = ""
        if not _write_json_verified(p, doc):
            return {"ok": False, "error": "实体图谱.json 读回不一致"}
        return {"ok": True, "meta": meta, "saved_to": GRAPH_REL}

    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"切换图谱状态失败：{e}"}


def _norm_kind(kind: Any) -> str:
    k = str(kind or "").strip()
    return _KIND_ALIASES.get(k, _KIND_ALIASES.get(k.lower(), k or "未分类"))


def _norm_kind_list(kind: Any) -> str:
    return _norm_kind(kind)


def canonical_entity_id(kind: str, name: str) -> str:
    """稳定实体 id：``类型:名字``（既是图谱 node id，也是待确认项的公开 id）。"""
    return f"{_norm_kind(kind)}:{str(name or '').strip()}"


def _name_ok(name: str) -> bool:
    n = str(name or "").strip()
    if not (MIN_NAME_LEN <= len(n) <= MAX_NAME_LEN):
        return False
    return n not in _STOP_NAMES


def _clean_location(raw: Any) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = re.split(r"[，,]", s, maxsplit=1)[0].strip()
    return s if _name_ok(s) else ""


# ── 正式真源名字索引（canon 两卡 + 开书期世界观图谱） ──────────────────────

def _rows_from(path: Path, *keys: str) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        doc = _read_json(path)
    except Exception:
        return []
    if isinstance(doc, list):
        return [x for x in doc if isinstance(x, dict)]
    for k in keys:
        rows = doc.get(k)
        if isinstance(rows, list):
            return [x for x in rows if isinstance(x, dict)]
    return []


def formal_name_index(root: Path) -> dict[str, set[str]]:
    """从 canon 正式卡 + 世界观图谱收集已登记实体名（只读，不写盘）。"""
    canon = Path(root) / "canon"
    idx: dict[str, set[str]] = {
        "角色": set(), "地点": set(), "物品": set(), "组织": set(), "规则": set(), "设定": set(),
    }
    for k, fn in (("角色", "characters.json"), ("地点", "locations.json"), ("物品", "items.json")):
        for row in _rows_from(canon / fn, "characters", "locations", "items"):
            nm = str(row.get("name") or row.get("id") or "").strip()
            if _name_ok(nm):
                idx[k].add(nm)
    wg_path = canon / "世界观图谱.json"
    if wg_path.is_file():
        try:
            wg = _read_json(wg_path)
        except Exception:
            wg = {}
        for key, kind in (("factions", "组织"), ("forces", "组织"), ("resources", "物品")):
            for row in wg.get(key) or []:
                if isinstance(row, dict):
                    nm = str(row.get("name") or "").strip()
                    if _name_ok(nm):
                        idx[kind].add(nm)
        for row in wg.get("locations") or []:
            if isinstance(row, dict):
                nm = str(row.get("name") or "").strip()
                if _name_ok(nm):
                    idx["地点"].add(nm)
        power = wg.get("power") or {}
        if isinstance(power, dict):
            for key, kind in (("realms", "设定"), ("rules", "规则")):
                for row in power.get(key) or []:
                    if isinstance(row, dict):
                        nm = str(row.get("name") or "").strip()
                        if _name_ok(nm):
                            idx[kind].add(nm)
    return idx


def _known(name: str, names: set[str]) -> bool:
    if not name:
        return False
    if name in names:
        return True
    return any(k and (k in name or name in k) for k in names)


def _known_any_kind(name: str, idx: dict[str, set[str]]) -> bool:
    return any(_known(name, s) for s in idx.values())


def _infer_kind(name: str, idx: dict[str, set[str]], default: str = "角色") -> str:
    for kind in ("角色", "地点", "物品", "组织", "规则", "设定"):
        if name in idx.get(kind, set()):
            return kind
    for kind in ("角色", "地点", "物品", "组织", "规则", "设定"):
        if _known(name, idx.get(kind, set())):
            return kind
    return default


def _pending_rows(root: Path) -> list[dict[str, Any]]:
    p = Path(root) / "canon" / "待确认实体.json"
    if not p.is_file():
        return []
    try:
        doc = _read_json(p)
    except Exception:
        return []
    return [x for x in (doc.get("items") or []) if isinstance(x, dict)]


# ── 合并逻辑：只合并不覆盖旧节点/边 ────────────────────────────────────────

def _add_conflict(graph: dict[str, Any], *, ctype: str, entity: str, field: str,
                  existing: Any, incoming: Any, chapter: int, evidence: str = "") -> bool:
    conflicts = graph.setdefault("conflicts", [])
    src_ch = int(chapter or 0)
    for c in conflicts:
        if (isinstance(c, dict) and c.get("type") == ctype and c.get("entity") == entity
                and c.get("field") == field and str(c.get("existing")) == str(existing)
                and str(c.get("incoming")) == str(incoming)
                and int(c.get("source_chapter") or 0) == src_ch):
            return False
    conflicts.append({
        "type": ctype,
        "entity": entity,
        "field": field,
        "existing": existing,
        "incoming": incoming,
        "source_chapter": src_ch,
        "evidence": str(evidence or "")[:MAX_EVIDENCE_LEN],
        "created_at": _now(),
    })
    return True


def _find_node_by_name(graph: dict[str, Any], name: str) -> dict[str, Any] | None:
    for n in graph.get("nodes") or []:
        if isinstance(n, dict) and str(n.get("name") or "") == name:
            return n
    return None


def _merge_node(graph: dict[str, Any], *, kind: str, name: str, chapter: int, ts: str,
                status: str = "formal", summary: str = "", evidence: str = "",
                aliases: list[str] | None = None, location: str = "") -> tuple[str, dict | None]:
    """返回 (action, conflict)：action ∈ created/merged/conflict。"""
    kind = _norm_kind(kind)
    name = str(name or "").strip()
    if not _name_ok(name):
        return "skipped", None
    loc = _clean_location(location) if location else ""
    chapter = int(chapter or 0)
    ev = str(evidence or "")[:MAX_EVIDENCE_LEN]
    aliases = [str(a).strip() for a in (aliases or []) if str(a).strip()]

    existing = _find_node_by_name(graph, name)
    if existing is not None:
        old_kind = _norm_kind(existing.get("kind"))
        if old_kind and old_kind != "未分类" and kind and kind != old_kind:
            conflict = {
                "type": "身份矛盾", "entity": name, "field": "kind",
                "existing": old_kind, "incoming": kind,
                "source_chapter": chapter, "evidence": ev, "created_at": ts,
            }
            added = _add_conflict(
                graph, ctype="身份矛盾", entity=name, field="kind",
                existing=old_kind, incoming=kind, chapter=chapter, evidence=ev,
            )
            return ("conflict" if added else "merged"), conflict
        # 只合并不覆盖：source_chapter/created_at/name/kind 保留旧值
        chs = existing.get("source_chapters")
        if not isinstance(chs, list):
            chs = [int(existing.get("source_chapter") or 0)] if existing.get("source_chapter") else []
            existing["source_chapters"] = chs
        if chapter and chapter not in chs:
            chs.append(chapter)
        old_aliases = existing.get("aliases")
        if not isinstance(old_aliases, list):
            old_aliases = []
        for a in aliases:
            if a not in old_aliases:
                old_aliases.append(a)
        existing["aliases"] = old_aliases
        for key, val in (("summary", summary), ("evidence", ev)):
            if val and not str(existing.get(key) or "").strip():
                existing[key] = val
        if status == "formal" and existing.get("status") == "pending":
            existing["status"] = "formal"
        elif status and not existing.get("status"):
            existing["status"] = status
        if loc:
            old_loc = _clean_location(existing.get("location"))
            if old_loc and old_loc != loc and not (old_loc in loc or loc in old_loc):
                if old_kind in LOCATION_FIXED_KINDS:
                    conflict = {
                        "type": "位置矛盾", "entity": name, "field": "location",
                        "existing": old_loc, "incoming": loc,
                        "source_chapter": chapter, "evidence": ev, "created_at": ts,
                    }
                    added = _add_conflict(
                        graph, ctype="位置矛盾", entity=name, field="location",
                        existing=old_loc, incoming=loc, chapter=chapter, evidence=ev,
                    )
                    existing["updated_at"] = ts
                    return ("conflict" if added else "merged"), conflict
            elif not old_loc:
                existing["location"] = loc
        existing["updated_at"] = ts
        return "merged", None

    node = {
        "id": canonical_entity_id(kind, name),
        "name": name,
        "kind": kind,
        "status": status or "formal",
        "summary": str(summary or "").strip(),
        "evidence": ev,
        "aliases": aliases,
        "source_chapter": chapter,
        "created_at": ts,
        "updated_at": ts,
        "source_chapters": [chapter] if chapter else [],
    }
    if loc:
        node["location"] = loc
    graph.setdefault("nodes", []).append(node)
    return "created", None


def _edge_key(src: str, tgt: str, label: str) -> tuple[str, str, str]:
    try:
        from server.services.relation_extract import label_group
        grp = label_group(label)
    except Exception:
        grp = label
    a, b = (src, tgt) if src <= tgt else (tgt, src)
    return a, b, grp


def _merge_edge(graph: dict[str, Any], *, src: str, tgt: str, label: str, chapter: int,
                ts: str, evidence: str = "", symmetric: bool | None = None,
                source_kind: str = "", target_kind: str = "", origin: str = "relation_extract") -> str:
    src = str(src or "").strip()
    tgt = str(tgt or "").strip()
    if not src or not tgt or src == tgt:
        return "skipped"
    label = str(label or "").strip()[:12] or "相关"
    chapter = int(chapter or 0)
    ev = str(evidence or "")[:MAX_EVIDENCE_LEN]
    key = _edge_key(src, tgt, label)
    edges = graph.setdefault("edges", [])
    for e in edges:
        if not isinstance(e, dict):
            continue
        es = str(e.get("source") or "").strip()
        et = str(e.get("target") or "").strip()
        el = str(e.get("label") or e.get("relation") or "").strip()
        if es and et and _edge_key(es, et, el) == key:
            chs = e.get("source_chapters")
            if not isinstance(chs, list):
                chs = [int(e.get("source_chapter") or 0)] if e.get("source_chapter") else []
                e["source_chapters"] = chs
            if chapter and chapter not in chs:
                chs.append(chapter)
            evs = e.get("evidence_list")
            if not isinstance(evs, list):
                evs = [str(e.get("evidence") or "")] if e.get("evidence") else []
                e["evidence_list"] = evs
            if ev and ev not in evs:
                evs.append(ev)
            e["updated_at"] = ts
            return "merged"

    edge = {
        "id": f"{src}|{label}|{tgt}",
        "source": src,
        "target": tgt,
        "source_id": canonical_entity_id(source_kind, src) if source_kind else "",
        "target_id": canonical_entity_id(target_kind, tgt) if target_kind else "",
        "label": label,
        "relation": label,
        "symmetric": bool(symmetric) if symmetric is not None else False,
        "evidence": ev,
        "evidence_list": [ev] if ev else [],
        "source_chapter": chapter,
        "created_at": ts,
        "updated_at": ts,
        "source_chapters": [chapter] if chapter else [],
        "origin": origin,
    }
    edges.append(edge)
    return "created"


def _recompute_meta(graph: dict[str, Any], chapter: int | None, ts: str,
                    *, failed: bool = False, error: str = "") -> None:
    meta = graph.setdefault("meta", _empty_graph()["meta"])
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    conflicts = graph.get("conflicts") or []
    meta["updated_at"] = ts
    meta["version"] = GRAPH_VERSION
    meta["node_count"] = len(nodes)
    meta["edge_count"] = len(edges)
    meta["conflict_count"] = len(conflicts)
    meta["allowed_states"] = list(GRAPH_STATE_LABELS)
    chs = {int(x) for x in (meta.get("ingested_chapters") or []) if str(x).isdigit()}
    if failed:
        meta["status"] = "失败"
        meta["last_error"] = str(error or "图谱增量构建失败")[:400]
        failed_chs = {int(x) for x in (graph.get("failed_chapters") or []) if str(x).isdigit()}
        if chapter:
            failed_chs.add(int(chapter))
        graph["failed_chapters"] = sorted(failed_chs)
    else:
        if chapter:
            chs.add(int(chapter))
            failed_chs = {int(x) for x in (graph.get("failed_chapters") or []) if str(x).isdigit()}
            failed_chs.discard(int(chapter))
            graph["failed_chapters"] = sorted(failed_chs)
        meta["ingested_chapters"] = sorted(chs)
        meta["last_chapter"] = max(chs) if chs else 0
        if not nodes:
            meta["status"] = "未初始化"
        elif not edges or graph.get("failed_chapters"):
            meta["status"] = "部分"
        else:
            meta["status"] = "就绪"
        if meta["status"] != "失败":
            meta["last_error"] = ""
    meta["state"] = STATE_CODES.get(str(meta["status"]), "failed")


# ── 公共写入入口 ──────────────────────────────────────────────────────────

def _apply_changes(graph: dict[str, Any], chapter: int, ts: str,
                   nodes_in: list[dict[str, Any]], edges_in: list[dict[str, Any]]) -> dict[str, Any]:
    stats = {"nodes_created": 0, "nodes_merged": 0, "edges_created": 0,
             "edges_merged": 0, "conflicts_added": 0}
    new_conflicts: list[dict[str, Any]] = []
    for item in nodes_in:
        action, conflict = _merge_node(
            graph,
            kind=str(item.get("kind") or ""),
            name=str(item.get("name") or ""),
            chapter=int(item.get("chapter") or chapter),
            ts=ts,
            status=str(item.get("status") or "formal"),
            summary=str(item.get("summary") or ""),
            evidence=str(item.get("evidence") or ""),
            aliases=item.get("aliases") or [],
            location=str(item.get("location") or ""),
        )
        if action == "created":
            stats["nodes_created"] += 1
        elif action == "merged":
            stats["nodes_merged"] += 1
        elif action == "conflict":
            stats["conflicts_added"] += 1
            if conflict:
                new_conflicts.append(conflict)
    for item in edges_in:
        src = str(item.get("from") or item.get("source") or "").strip()
        tgt = str(item.get("to") or item.get("target") or "").strip()
        sk = str(item.get("source_kind") or "角色")
        tk = str(item.get("target_kind") or "角色")
        ech = int(item.get("chapter") or chapter)
        # 关系端点若还没有节点，自动补节点（默认角色；明确类型由调用方传）
        for nm, k in ((src, sk), (tgt, tk)):
            if nm and not _find_node_by_name(graph, nm):
                act, _conf = _merge_node(
                    graph, kind=k, name=nm, chapter=ech, ts=ts,
                    status="formal", evidence=str(item.get("evidence") or ""),
                )
                if act == "created":
                    stats["nodes_created"] += 1
        action = _merge_edge(
            graph,
            src=src,
            tgt=tgt,
            label=str(item.get("label") or item.get("relation") or "相关"),
            chapter=ech,
            ts=ts,
            evidence=str(item.get("evidence") or ""),
            symmetric=item.get("symmetric"),
            source_kind=sk,
            target_kind=tk,
            origin=str(item.get("origin") or "relation_extract"),
        )
        if action == "created":
            stats["edges_created"] += 1
        elif action == "merged":
            stats["edges_merged"] += 1
    stats["conflicts_added"] = len(new_conflicts)
    return stats


def upsert_extraction(
    root: Path,
    chapter: int,
    *,
    nodes: list[dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    relations: list[dict[str, Any]] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """把一批 extraction 结果增量 upsert 进实体图谱（直接测试/外部接入入口）。

    - nodes: [{name, kind, summary, evidence, location, aliases, status, chapter?}]
    - edges: [{from/source, to/target, label/relation, symmetric, evidence, chapter?}]
    - relations: relation_extract 输出（from/to/label/symmetric/evidence/chapter）
    只合并不覆盖旧节点；返回新增/合并计数与 meta。
    """
    root = Path(root)
    chapter = int(chapter or 0)
    ts = _now()
    try:
        p = _graph_path(root)
        if p.is_file():
            graph, _ = load_graph(root)
        else:
            graph = _empty_graph("构建中")
        meta = graph["meta"]
        meta["status"] = "构建中"
        meta["state"] = STATE_CODES["构建中"]
        meta["updated_at"] = ts
        if persist:
            if not _write_json_verified(p, graph):
                return {"ok": False, "error": "实体图谱.json 写前读回不一致"}

        nodes_in: list[dict[str, Any]] = [dict(x) for x in (nodes or []) if isinstance(x, dict)]
        edges_in: list[dict[str, Any]] = [dict(x) for x in (edges or []) if isinstance(x, dict)]
        for r in relations or []:
            if not isinstance(r, dict):
                continue
            edges_in.append({
                "from": r.get("from") or r.get("source"),
                "to": r.get("to") or r.get("target"),
                "label": r.get("label") or r.get("relation") or "相关",
                "symmetric": r.get("symmetric"),
                "evidence": r.get("evidence") or "",
                "chapter": r.get("chapter") or chapter,
                "origin": r.get("origin") or "relation_extract",
            })
        stats = _apply_changes(graph, chapter, ts, nodes_in, edges_in)
        _recompute_meta(graph, chapter, ts)
        if persist:
            if not _write_json_verified(p, graph):
                return {"ok": False, "error": "实体图谱.json 读回不一致"}
            readback, _ = load_graph(root)
            if len(readback.get("nodes") or []) != len(graph.get("nodes") or []):
                return {"ok": False, "error": "实体图谱.json 读回节点数不一致"}
        return {
            "ok": True,
            "chapter": chapter,
            "saved_to": GRAPH_REL,
            "verified": bool(persist),
            **stats,
            "nodes_total": len(graph.get("nodes") or []),
            "edges_total": len(graph.get("edges") or []),
            "conflicts_total": len(graph.get("conflicts") or []),
            "meta": graph.get("meta"),
            "new_conflicts": (graph.get("conflicts") or [])[-stats["conflicts_added"]:]
            if stats["conflicts_added"] else [],
        }
    except Exception as e:  # noqa: BLE001
        try:
            _set_failed(root, chapter, f"upsert 失败：{e}")
        except Exception:
            pass
        return {"ok": False, "error": f"实体图谱增量写入失败：{e}"}


def _set_failed(root: Path, chapter: int, error: str) -> None:
    p = _graph_path(root)
    try:
        if p.is_file():
            graph, _ = load_graph(root)
        else:
            graph = _empty_graph("失败")
    except Exception:
        graph = _empty_graph("失败")
    ts = _now()
    graph["meta"]["status"] = "失败"
    graph["meta"]["state"] = STATE_CODES["失败"]
    graph["meta"]["last_error"] = str(error)[:400]
    graph["meta"]["updated_at"] = ts
    failed_chs = {int(x) for x in (graph.get("failed_chapters") or []) if str(x).isdigit()}
    if chapter:
        failed_chs.add(int(chapter))
    graph["failed_chapters"] = sorted(failed_chs)
    _write_json_verified(p, graph)


# ── 每章定稿后的确定性增量抽取 ─────────────────────────────────────────────

def _load_events(root: Path, chapter: int) -> dict[str, Any] | None:
    p = Path(root) / "drafts" / f"scene_第{int(chapter):02d}章_events.json"
    if not p.is_file():
        return None
    try:
        return _read_json(p)
    except Exception:
        return None


def _chapter_text(root: Path, chapter: int) -> str:
    p = Path(root) / "chapters" / f"第{int(chapter):02d}章.md"
    return p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else ""


def _world_graph_relations(root: Path) -> list[dict[str, Any]]:
    p = Path(root) / "canon" / "世界观图谱.json"
    if not p.is_file():
        return []
    try:
        doc = _read_json(p)
    except Exception:
        return []
    rows = doc.get("relations") or []
    return [x for x in rows if isinstance(x, dict)]


def ingest_chapter(
    root: Path,
    chapter: int,
    *,
    text: str = "",
    events: dict[str, Any] | None = None,
    relations: list[dict[str, Any]] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """章节定稿后的增量建图入口（确定性、幂等；可被采纳路径/测试调用）。

    来源：
    1. canon 正式卡里本章点名的实体；
    2. scene events 的在场角色/地点/道具及同场/互动/位于关系；
    3. 待确认实体与正文句首候选（status=pending，不建正式卡）；
    4. 开书期世界观图谱中两端都在本章出现的关系；
    5. 传入的 relation_extract() 关系（走现有 validate_and_normalize 校验）。
    """
    root = Path(root)
    chapter = int(chapter or 0)
    if chapter < 1:
        return {"ok": False, "error": "chapter 必须 >= 1"}
    ts = _now()

    # 构建中状态先落盘，失败必须落到失败态（不静默）
    try:
        p = _graph_path(root)
        if p.is_file():
            graph, _ = load_graph(root)
        else:
            graph = _empty_graph("构建中")
        graph["meta"]["status"] = "构建中"
        graph["meta"]["state"] = STATE_CODES["构建中"]
        graph["meta"]["updated_at"] = ts
        if persist and not _write_json_verified(p, graph):
            return {"ok": False, "error": "实体图谱.json 写前读回不一致"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"读取/初始化实体图谱失败：{e}"}

    try:
        txt = str(text or "")
        if not txt.strip():
            txt = _chapter_text(root, chapter)
        ev_doc = events if isinstance(events, dict) else _load_events(root, chapter)

        # 懒 import 避免模块环
        from server.services import entity_promotion, relation_extract

        formal = formal_name_index(root)
        nodes_in: list[dict[str, Any]] = []
        edges_in: list[dict[str, Any]] = []
        mentioned: set[str] = set()

        def add_node(kind: str, name: str, **kw: Any) -> None:
            """把合法实体名记入提及集合与本次节点列表。"""
            name = str(name or "").strip()
            if not _name_ok(name):
                return
            mentioned.add(name)
            nodes_in.append({"kind": _norm_kind(kind), "name": name,
                             "chapter": chapter, **kw})

        # 1) canon 正式卡里本章出现的实体
        for kind, names in formal.items():
            for nm in sorted(names):
                if nm and txt and nm in txt:
                    add_node(kind, nm, status="formal", source="canon")

        # 2) scene events：角色 / 地点 / 物品 / 同场 / 互动 / 位于
        scene_locs: dict[str, str] = {}
        if isinstance(ev_doc, dict):
            for sc in ev_doc.get("scenes") or []:
                if not isinstance(sc, dict):
                    continue
                loc = _clean_location(sc.get("location"))
                title = str(sc.get("title") or "").strip()
                if loc:
                    add_node("地点", loc, status="formal", evidence=title, source="events")
                present = [str(x).strip() for x in (sc.get("present") or []) if str(x).strip()]
                for nm in present:
                    add_node("角色", nm, status="formal", evidence=title, source="events")
                props = [str(x).strip() for x in (sc.get("props") or []) if str(x).strip()]
                for prop in props:
                    if not _name_ok(prop):
                        continue
                    # 物品记录首次所在位置，供位置矛盾机检
                    add_node("物品", prop, status="formal", location=loc,
                             evidence=title, source="events")
                    if loc:
                        scene_locs.setdefault(prop, loc)
                actors: list[str] = []
                for ev in sc.get("events") or []:
                    if not isinstance(ev, dict):
                        continue
                    actor = str(ev.get("actor") or "").strip()
                    target = str(ev.get("target") or "").strip()
                    line = str(ev.get("line") or ev.get("action") or "").strip()
                    if actor:
                        add_node("角色", actor, status="formal", evidence=line[:60], source="events")
                        actors.append(actor)
                    if target:
                        add_node("角色", target, status="formal", evidence=line[:60], source="events")
                        actors.append(target)
                    if actor and target and actor != target:
                        edges_in.append({
                            "from": actor, "to": target, "label": "互动",
                            "symmetric": False, "evidence": line[:80],
                            "chapter": chapter, "source_kind": "角色",
                            "target_kind": "角色", "origin": "scene_events",
                        })
                    if actor and loc:
                        edges_in.append({
                            "from": actor, "to": loc, "label": "位于",
                            "symmetric": False, "evidence": title or line[:60],
                            "chapter": chapter, "source_kind": "角色",
                            "target_kind": "地点", "origin": "scene_events",
                        })
                # 同场人物两两关系（对称；只连本场 present，不改旧边）
                uniq = list(dict.fromkeys(present))
                for i in range(len(uniq)):
                    for j in range(i + 1, len(uniq)):
                        edges_in.append({
                            "from": uniq[i], "to": uniq[j], "label": "同场",
                            "symmetric": True, "evidence": title or loc,
                            "chapter": chapter, "source_kind": "角色",
                            "target_kind": "角色", "origin": "scene_events",
                        })
                for nm in present:
                    if nm and loc:
                        edges_in.append({
                            "from": nm, "to": loc, "label": "位于",
                            "symmetric": False, "evidence": title,
                            "chapter": chapter, "source_kind": "角色",
                            "target_kind": "地点", "origin": "scene_events",
                        })

        # 3) 待确认实体（本章 seen_in 或正文点名）→ pending 节点
        for item in _pending_rows(root):
            k = str(item.get("kind") or "").strip()
            nm = str(item.get("name") or "").strip()
            if not k or not _name_ok(nm):
                continue
            seen = [int(x) for x in (item.get("seen_in") or []) if str(x).isdigit()]
            if chapter not in seen and not (txt and nm in txt):
                continue
            st = "formal" if str(item.get("status") or "") == "已提升" else "pending"
            quotes = item.get("evidence_quotes") or []
            add_node(k, nm, status=st,
                     evidence=str(quotes[0]) if quotes else "", source="pending")

        # 3b) 正文句首候选（未登记到待确认也先落 pending 节点，便于 gate 报未入库）
        if txt.strip():
            try:
                cand = entity_promotion.unknown_text_candidates(root, chapter, txt)
            except Exception:
                cand = {"ok": False, "candidates": []}
            for c in cand.get("candidates") or []:
                nm = str(c.get("name") or "").strip()
                if not nm or _known_any_kind(nm, formal):
                    continue
                quotes = c.get("evidence_quotes") or []
                add_node("角色", nm, status="pending",
                         evidence=str(quotes[0]) if quotes else "", source="text_scan")

        # 4) 开书期世界观图谱关系：两端都在本章实体/正文里才增量入库
        for rel in _world_graph_relations(root):
            src = str(rel.get("source") or "").strip()
            tgt = str(rel.get("target") or "").strip()
            if not src or not tgt:
                continue
            src_hit = src in mentioned or (txt and src in txt)
            tgt_hit = tgt in mentioned or (txt and tgt in txt)
            if not (src_hit and tgt_hit):
                continue
            sk = _infer_kind(src, formal, "设定")
            tk = _infer_kind(tgt, formal, "设定")
            if src not in mentioned:
                add_node(sk, src, status="formal", source="world_graph")
            if tgt not in mentioned:
                add_node(tk, tgt, status="formal", source="world_graph")
            edges_in.append({
                "from": src, "to": tgt,
                "label": str(rel.get("relation") or "相关").strip()[:12] or "相关",
                "symmetric": False,
                "evidence": str(rel.get("tension") or "")[:100],
                "chapter": chapter, "source_kind": sk, "target_kind": tk,
                "origin": "world_graph",
            })

        # 5) 传入的 relation_extract 结果（复用现有校验，不另造抽取器）
        rejected: list[str] = []
        if relations:
            alias = relation_extract.build_alias_map(Path(root) / "canon")
            raw = []
            for r in relations:
                if not isinstance(r, dict):
                    continue
                rr = dict(r)
                rr.setdefault("chapter", chapter)
                if rr.get("chapter") in (None, ""):
                    rr["chapter"] = chapter
                raw.append(rr)
            if alias:
                valid, rejected = relation_extract.validate_and_normalize(
                    raw, alias, {chapter: txt},
                )
            else:
                valid = [r for r in raw if str(r.get("from") or "").strip()
                         and str(r.get("to") or "").strip()]
            for rel in valid:
                f = str(rel.get("from") or "").strip()
                t = str(rel.get("to") or "").strip()
                add_node("角色", f, status="formal", source="relation_extract")
                add_node("角色", t, status="formal", source="relation_extract")
                edges_in.append({
                    "from": f, "to": t,
                    "label": str(rel.get("label") or "相关"),
                    "symmetric": bool(rel.get("symmetric")),
                    "evidence": str(rel.get("evidence") or ""),
                    "chapter": int(rel.get("chapter") or chapter),
                    "source_kind": "角色", "target_kind": "角色",
                    "origin": "relation_extract",
                })

        stats = _apply_changes(graph, chapter, ts, nodes_in, edges_in)
        _recompute_meta(graph, chapter, ts)
        if persist:
            if not _write_json_verified(p, graph):
                _set_failed(root, chapter, "实体图谱.json 读回不一致")
                return {"ok": False, "error": "实体图谱.json 读回不一致"}
            readback, _ = load_graph(root)
            if len(readback.get("nodes") or []) != len(graph.get("nodes") or []):
                return {"ok": False, "error": "实体图谱.json 读回节点数不一致"}
        return {
            "ok": True,
            "chapter": chapter,
            "saved_to": GRAPH_REL,
            "verified": bool(persist),
            **stats,
            "rejected": rejected,
            "nodes_total": len(graph.get("nodes") or []),
            "edges_total": len(graph.get("edges") or []),
            "conflicts_total": len(graph.get("conflicts") or []),
            "meta": graph.get("meta"),
            "new_conflicts": (graph.get("conflicts") or [])[-stats["conflicts_added"]:]
            if stats["conflicts_added"] else [],
        }
    except Exception as e:  # noqa: BLE001
        try:
            _set_failed(root, chapter, f"ingest 失败：{e}")
        except Exception:
            pass
        return {"ok": False, "error": f"章节增量建图失败：{e}"}


# ── 写后机检（gate_service 调用） ──────────────────────────────────────────

def _event_observations(ev_doc: dict[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, set[str]], dict[str, str]]:
    """从 events 抽 (候选项, 同一名字出现过的类型集合, 名字->场景位置)。"""
    cands: list[dict[str, Any]] = []
    kinds_seen: dict[str, set[str]] = {}
    locs_seen: dict[str, str] = {}
    if not isinstance(ev_doc, dict):
        return cands, kinds_seen, locs_seen

    def note(name: str, kind: str, quote: str = "", loc: str = "") -> None:
        """登记候选实体，记录类型、位置与证据引文。"""
        nm = str(name or "").strip()
        if not _name_ok(nm):
            return
        kinds_seen.setdefault(nm, set()).add(_norm_kind(kind))
        if loc:
            locs_seen.setdefault(nm, loc)
        cands.append({"kind": _norm_kind(kind), "name": nm, "evidence": quote[:80]})

    for sc in ev_doc.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        loc = _clean_location(sc.get("location"))
        title = str(sc.get("title") or "")
        if loc:
            note(loc, "地点", title, loc)
        for nm in sc.get("present") or []:
            note(str(nm), "角色", title, loc)
        for prop in sc.get("props") or []:
            note(str(prop), "物品", title, loc)
        for ev in sc.get("events") or []:
            if not isinstance(ev, dict):
                continue
            q = str(ev.get("line") or ev.get("action") or "")
            note(str(ev.get("actor") or ""), "角色", q, loc)
            note(str(ev.get("target") or ""), "角色", q, loc)
    return cands, kinds_seen, locs_seen


def check_chapter_entities(root: Path, text: str, chapter: int | None = None) -> dict[str, Any]:
    """写后实体图谱一致性机检（确定性、可算量）。

    返回统一结构：{ok, result:[issues], p0, p1, p2, stats}。
    未入库：本章正文句首候选 / scene events 实体 / 待确认实体，不在正式 canon 或图谱 formal 节点。
    冲突：图谱既存 conflicts（按章过滤）+ 本章 events 与图谱节点的身份/位置矛盾。
    """
    root = Path(root)
    try:
        graph, exists = load_graph(root)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"canon/实体图谱.json 解析失败：{e}",
                "result": [], "p0": 0, "p1": 0, "p2": 0}

    formal = formal_name_index(root)
    # 图谱里 formal（非 pending）节点也算已入库
    for n in graph.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        nm = str(n.get("name") or "").strip()
        if nm and str(n.get("status") or "formal") != "pending":
            k = _norm_kind(n.get("kind"))
            formal.setdefault(k, set()).add(nm)

    def is_formal(name: str) -> bool:
        """判断名字是否已是书中任一类型的正式实体。"""
        return _known_any_kind(name, formal)

    cand_map: dict[tuple[str, str], dict[str, Any]] = {}

    def add_cand(kind: str, name: str, source: str, quote: str = "") -> None:
        """把非正式候选实体并入候选表，合并来源与引文。"""
        nm = str(name or "").strip()
        if not _name_ok(nm) or is_formal(nm):
            return
        k = _norm_kind(kind)
        rec = cand_map.setdefault((k, nm), {
            "kind": k, "name": nm, "sources": [], "quotes": [],
        })
        if source and source not in rec["sources"]:
            rec["sources"].append(source)
        if quote and len(rec["quotes"]) < 3 and quote not in rec["quotes"]:
            rec["quotes"].append(quote[:100])

    # 1) 正文句首候选（≥2 次主语位；不排除 pending，待确认也算未入库）
    if str(text or "").strip():
        try:
            from server.services import entity_promotion
            scan = entity_promotion.unknown_text_candidates(root, int(chapter or 0), text)
            for c in scan.get("candidates") or []:
                q = (c.get("evidence_quotes") or [""])[0]
                add_cand("角色", str(c.get("name") or ""), "正文句首候选", str(q))
        except Exception:
            pass

    # 2) scene events 实体
    ev_doc = _load_events(root, int(chapter)) if chapter else None
    event_cands, kinds_seen, locs_seen = _event_observations(ev_doc)
    for c in event_cands:
        add_cand(c["kind"], c["name"], "scene events", c.get("evidence") or "")

    # 3) 待确认实体（本章 seen_in 或正文点名）
    for item in _pending_rows(root):
        if str(item.get("status") or "待确认") != "待确认":
            continue
        nm = str(item.get("name") or "").strip()
        k = str(item.get("kind") or "").strip()
        seen = [str(x) for x in (item.get("seen_in") or [])]
        hit_ch = chapter is not None and str(chapter) in seen
        hit_txt = bool(text) and nm and nm in text
        if nm and (hit_ch or hit_txt):
            quotes = item.get("evidence_quotes") or []
            add_cand(k, nm, "待确认实体", str(quotes[0]) if quotes else "")

    # 4) 图谱里的 pending 节点（本章出现）
    for n in graph.get("nodes") or []:
        if not isinstance(n, dict) or str(n.get("status") or "") != "pending":
            continue
        nm = str(n.get("name") or "").strip()
        chs = [int(x) for x in (n.get("source_chapters") or []) if str(x).isdigit()]
        if chapter is not None and int(chapter) in chs:
            add_cand(str(n.get("kind") or "角色"), nm, "图谱 pending 节点",
                     str(n.get("evidence") or ""))
        elif text and nm and nm in text:
            add_cand(str(n.get("kind") or "角色"), nm, "图谱 pending 节点",
                     str(n.get("evidence") or ""))

    issues: list[dict[str, Any]] = []
    for (k, nm), rec in sorted(cand_map.items()):
        srcs = "、".join(rec["sources"])
        q = rec["quotes"][0] if rec["quotes"] else ""
        detail = f"第{chapter or '?'}章新出现未入库{k}「{nm}」（来源：{srcs}）"
        if q:
            detail += f"；引文：{q}"
        issues.append({
            "level": GATE_LEVEL_UNPROMOTED,
            "kind": GATE_KIND_UNPROMOTED,
            "code": "entity_not_in_graph",
            "detail": detail,
            "hint": "人审确认后走 POST /api/entities/{id}/promote 补进正式设定卡，或在 canon 正式卡登记",
            "entity": nm,
            "entity_kind": k,
            "sources": rec["sources"],
        })

    # 冲突：既存图谱 conflicts（按章过滤）+ 本章 events 与图谱节点比对
    nodes_by_name = {
        str(n.get("name") or "").strip(): n
        for n in (graph.get("nodes") or [])
        if isinstance(n, dict) and str(n.get("name") or "").strip()
    }
    conflict_rows: list[dict[str, Any]] = []
    for c in graph.get("conflicts") or []:
        if not isinstance(c, dict):
            continue
        if chapter is not None and int(c.get("source_chapter") or 0) != int(chapter):
            continue
        conflict_rows.append(c)

    for nm, ks in kinds_seen.items():
        node = nodes_by_name.get(nm)
        if not node:
            continue
        nk = _norm_kind(node.get("kind"))
        for k in sorted(ks):
            if nk and nk != "未分类" and k != nk:
                conflict_rows.append({
                    "type": "身份矛盾", "entity": nm, "field": "kind",
                    "existing": nk, "incoming": k,
                    "source_chapter": chapter or 0,
                    "evidence": "scene events 观测",
                })
    for nm, loc in locs_seen.items():
        node = nodes_by_name.get(nm)
        if not node:
            continue
        nk = _norm_kind(node.get("kind"))
        old_loc = _clean_location(node.get("location"))
        if (nk in LOCATION_FIXED_KINDS and old_loc and loc
                and old_loc != loc and not (old_loc in loc or loc in old_loc)):
            conflict_rows.append({
                "type": "位置矛盾", "entity": nm, "field": "location",
                "existing": old_loc, "incoming": loc,
                "source_chapter": chapter or 0,
                "evidence": "scene events 场景位置",
            })

    seen_conf: set[tuple[str, str, str, str, str]] = set()
    for c in conflict_rows:
        key = (str(c.get("type")), str(c.get("entity")), str(c.get("field")),
               str(c.get("existing")), str(c.get("incoming")))
        if key in seen_conf:
            continue
        seen_conf.add(key)
        ctype = str(c.get("type") or "图谱冲突")
        entity = str(c.get("entity") or "")
        existing = str(c.get("existing") or "")
        incoming = str(c.get("incoming") or "")
        detail = (f"第{c.get('source_chapter') or chapter or '?'}章与已知图谱冲突（{ctype}）："
                  f"「{entity}」图谱记为「{existing}」，本章为「{incoming}」")
        issues.append({
            "level": GATE_LEVEL_CONFLICT,
            "kind": GATE_KIND_CONFLICT,
            "code": "entity_graph_conflict",
            "conflict_type": ctype,
            "detail": detail,
            "hint": "不自动改旧节点；核对正文或人审修正 canon/实体图谱.json",
            "entity": entity,
            "existing": existing,
            "incoming": incoming,
        })

    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {
        "ok": True,
        "result": issues,
        "p0": 0,
        "p1": p1,
        "p2": p2,
        "stats": {
            "graph_exists": exists,
            "graph_status": (graph.get("meta") or {}).get("status") or "未初始化",
            "nodes": len(graph.get("nodes") or []),
            "edges": len(graph.get("edges") or []),
            "candidates": len(cand_map),
            "conflicts": len(seen_conf),
        },
    }


def graph_payload(root: Path) -> dict[str, Any]:
    """只读图谱数据（GET 端点用；不做可视化）。"""
    try:
        graph, exists = load_graph(root)
        return {
            "ok": True,
            "exists": exists,
            "meta": graph.get("meta"),
            "nodes": graph.get("nodes") or [],
            "edges": graph.get("edges") or [],
            "conflicts": graph.get("conflicts") or [],
            "counts": {
                "nodes": len(graph.get("nodes") or []),
                "edges": len(graph.get("edges") or []),
                "conflicts": len(graph.get("conflicts") or []),
            },
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"实体图谱解析失败：{e}"}