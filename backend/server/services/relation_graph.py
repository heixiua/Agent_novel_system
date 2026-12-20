"""本地多跳关系检索（MiroFish GraphRAG 层的 clean-room 自建替代，2026-12-11）。

**为什么**：现有 `relations_for_scene` 只做一跳——边的 endpoint 名字必须直接出现在场的
title/present/hay 里才命中。真实推理需要多跳：
    主角 —隶属→ 某机构 —被控制→ 某势力 —勾连→ 某对手
现在这条链后半段永远进不了写手 prompt，因为后两跳的实体不在场。

**做什么**：从在场实体出发，对 `canon/世界观图谱.json` 的 relations 做 BFS（默认 2 跳），
返回带 hop 数与证据路径的子图；**不引入 GraphRAG / Zep / 任何图数据库**，纯 stdlib。

**边界**：
- 只返回可达子图，不把整张图塞进 prompt（token 可控）
- 每条结果带 `hops` 与 `path`，可回溯"为什么这条关系被注入"
- 名词模糊匹配：endpoint 与在场名互相包含才算命中（沿用现有口径）
- 有环要防：visited 记录已访问节点，不重复展开
"""
from __future__ import annotations

from collections import deque
from typing import Any


def _text(v: Any) -> str:
    return str(v or "").strip()


def _node_names(edge: dict[str, Any]) -> tuple[str, str]:
    return _text(edge.get("source")), _text(edge.get("target"))


def _touch(name: str, hay: str, present: list[str]) -> bool:
    """一个图节点是否算'与在场相关'（沿用 relations_for_scene 的包含口径）。"""
    if not name:
        return False
    if name in hay:
        return True
    return any(n and (n in name or name in n) for n in present)


def relation_neighborhood(
    relations: list[dict[str, Any]],
    present: list[str],
    hay: str = "",
    *,
    max_hops: int = 2,
    max_edges: int = 20,
) -> dict[str, Any]:
    """从在场实体出发做 BFS，返回 1..max_hops 跳内可达的关系子图。

    返回：
        edges  [{...原边..., "hops": n, "path": [节点...]}, ...]
        anchors 命中的起始节点
        stats   {total_edges, reached_nodes, max_hops_used}
    """
    edges = [r for r in relations if isinstance(r, dict)
             and _text(r.get("source")) and _text(r.get("target"))]
    if not edges or not present:
        return {"edges": [], "anchors": [], "stats": {
            "total_edges": len(edges), "reached_nodes": 0, "max_hops_used": 0}}

    # 邻接表（无向处理：小说里的"控制/欠/怕"都是双向压力）
    adj: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for e in edges:
        a, b = _node_names(e)
        adj.setdefault(a, []).append((b, e))
        adj.setdefault(b, []).append((a, e))

    anchors = [n for n in adj if _touch(n, hay, present)]
    if not anchors:
        return {"edges": [], "anchors": [], "stats": {
            "total_edges": len(edges), "reached_nodes": 0, "max_hops_used": 0}}

    # BFS: (当前节点, hop 数, 到达路径)
    q = deque((n, 0, [n]) for n in anchors)
    visited: dict[str, int] = {n: 0 for n in anchors}
    picked: dict[int, dict[str, Any]] = {}     # id(edge) → 带 hops/path 的边
    max_hop_used = 0

    while q:
        node, hop, path = q.popleft()
        if hop >= max_hops:
            continue
        for nxt, e in adj.get(node, []):
            if nxt in path:                     # 防环，不重复走同一路径
                continue
            eid = id(e)
            if eid not in picked:
                picked[eid] = {
                    **e,
                    "hops": hop + 1,
                    "path": path + [nxt],
                }
                max_hop_used = max(max_hop_used, hop + 1)
            if nxt not in visited or visited[nxt] > hop + 1:
                visited[nxt] = hop + 1
                q.append((nxt, hop + 1, path + [nxt]))

    # 一跳优先、按 hops 排序，截断到 max_edges
    ordered = sorted(picked.values(), key=lambda x: (x["hops"], x.get("source", "")))[:max_edges]
    return {
        "edges": ordered,
        "anchors": anchors,
        "stats": {
            "total_edges": len(edges),
            "reached_nodes": len(visited),
            "max_hops_used": max_hop_used,
            "returned_edges": len(ordered),
        },
    }


def neighborhood_text(result: dict[str, Any], limit: int = 8) -> str:
    """渲染成给写手看的文本，带 hop 与路径，可回溯。"""
    rows: list[str] = []
    for e in result.get("edges") or []:
        if len(rows) >= limit:
            break
        src = _text(e.get("source"))
        tgt = _text(e.get("target"))
        rel = _text(e.get("relation")) or "相关"
        tension = _text(e.get("tension"))
        hop = int(e.get("hops") or 0)
        path = " → ".join(e.get("path") or [])
        tag = "直接" if hop <= 1 else f"{hop}跳"
        line = f"- [{tag}] {src} —{rel}→ {tgt}"
        if tension:
            line += f"：{tension}"
        line += f"（路径：{path}）"
        rows.append(line)
    if not rows:
        return "（在场人物没有可达图谱关系；不要替角色编关系）"
    return "\n".join(rows)
