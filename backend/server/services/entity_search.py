"""跨章检索（2026-12-09 新增，缺口 #16）。

马良的「知识图谱与智能检索」能力：
- 点开人物能看**出现在哪些章节**
- 问「主角和师父是什么关系？」「那块玉佩最早在哪一章出现？」并**给出处**

墨案已有的：`canon/世界观图谱.json`（实体+关系）、`AssetRelation` 表（关系边）、
`chapter_cast_第NN章.md`（每章出场）。

缺的正是「按实体反查章节」这一层。本模块用**纯文件扫描**实现，不依赖 DB：
- 扫描 chapters/ 下所有正文，统计每个实体名出现的章号与首次出现章
- 返回带原文摘句，可回溯（不是"我记得"，是"第 3 章第 2 段这句"）
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def _han(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def _chapter_files(root: Path) -> list[tuple[int, Path]]:
    d = root / "chapters"
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("第*章.md")):
        m = re.search(r"第(\d+)章", f.name)
        if m:
            out.append((int(m.group(1)), f))
    out.sort(key=lambda x: x[0])
    return out


def _load_names(root: Path) -> dict[str, str]:
    """从 canon 里取所有实体名 → 类型。名字来源：characters/locations/items/故事线。"""
    import json

    names: dict[str, str] = {}
    canon = root / "canon"

    for fn, kind, key in (
        ("characters.json", "角色", "name"),
        ("locations.json", "地点", "name"),
        ("items.json", "物品", "name"),
    ):
        p = canon / fn
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        rows = data if isinstance(data, list) else (data.get("items") or data.get(kind) or [])
        if isinstance(data, dict) and "locations" in data:
            rows = data["locations"]
        for it in rows if isinstance(rows, list) else []:
            if isinstance(it, dict):
                nm = str(it.get(key) or "").strip()
                if nm and len(nm) >= 2:
                    names[nm] = kind

    # 故事线节点标题也当可检索对象
    sdir = canon / "故事线"
    if sdir.is_dir():
        for f in sdir.rglob("*.md"):
            if f.name.startswith("_"):
                continue
            m = re.search(r"^title:\s*(.+)$", f.read_text(encoding="utf-8-sig", errors="replace"), re.M)
            if m:
                t = m.group(1).strip()
                if t and len(t) >= 2:
                    names[t] = "故事线节点"

    return names


def find_entity_in_chapters(root: Path, query: str, *, max_hits: int = 30) -> dict:
    """查某个实体在哪些章出现。

    返回：
        query      查的词
        found      是否命中
        first_chapter  首次出现章号
        chapters   [{chapter, count, quotes:[...]}, ...]
        note      说明
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "查询词为空"}

    names = _load_names(root)
    kind = names.get(q, "")
    # 允许模糊：查询词是某个已知名字的子串
    if not kind:
        for nm, k in names.items():
            if q in nm or nm in q:
                kind = k
                break

    chaps = _chapter_files(root)
    if not chaps:
        return {"ok": True, "query": q, "found": False, "chapters": [],
                "note": "还没有任何章节正文"}

    hits: list[dict[str, Any]] = []
    for no, f in chaps:
        try:
            text = f.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        cnt = text.count(q)
        if cnt == 0:
            continue
        quotes = []
        for m in re.finditer(re.escape(q), text):
            s = max(0, m.start() - 24)
            e = min(len(text), m.end() + 24)
            frag = text[s:e].replace("\n", " ").strip()
            if frag and frag not in quotes:
                quotes.append(frag)
            if len(quotes) >= 3:
                break
        hits.append({"chapter": no, "count": cnt, "quotes": quotes})

    if not hits:
        return {
            "ok": True, "query": q, "found": False, "kind": kind,
            "chapters": [], "first_chapter": 0,
            "note": f"已扫 {len(chaps)} 章，正文里没有出现「{q}」" +
                    ("（但它是一个已登记的" + kind + "，可能还没写进正文）" if kind else ""),
        }

    return {
        "ok": True,
        "query": q,
        "kind": kind,
        "found": True,
        "first_chapter": hits[0]["chapter"],
        "total": sum(h["count"] for h in hits),
        "chapters": hits[:max_hits],
        "note": f"共出现在 {len(hits)} 章、{sum(h['count'] for h in hits)} 处；最早在第 {hits[0]['chapter']} 章",
    }


def search_chapters(root: Path, query: str, *, max_hits: int = 20) -> dict:
    """自由文本检索：在全部章节正文里找一句话/一个词，返回出处。

    与 find_entity_in_chapters 的区别：这个不要求 query 是已登记实体，
    任意词都能查（用于"这句话在第几章说过"）。
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "查询词为空"}

    chaps = _chapter_files(root)
    hits = []
    for no, f in chaps:
        try:
            text = f.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for m in re.finditer(re.escape(q), text):
            # 算段号：到此处为止有几个空行
            para_no = text[: m.start()].count("\n\n") + 1
            s = max(0, m.start() - 40)
            e = min(len(text), m.end() + 40)
            hits.append({
                "chapter": no,
                "para": para_no,
                "quote": text[s:e].replace("\n", " ").strip(),
            })
            if len(hits) >= max_hits:
                break
        if len(hits) >= max_hits:
            break

    return {
        "ok": True, "query": q, "found": bool(hits),
        "hits": hits,
        "note": (f"命中 {len(hits)} 处" if hits else f"已扫 {len(chaps)} 章，没找到「{q}」"),
    }
