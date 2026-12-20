"""命名器本地诗词典故库：读取 corpus/naming/poem_names.json，按类型/性别/偏好筛选。

真源：corpus/naming/poem_names.json（每项含 name/given/from/quote/gender/kind）。
只读，不写盘；是否采用由前端点选确认。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from lib.config import settings

KINDS = ("角色", "势力", "功法", "金手指", "地名")
ROLE_KIND = "角色"
GENDERS = ("男", "女", "中性")
LIBRARY_REL = "naming/poem_names.json"
LOCAL_CANDIDATE_COUNT = 12
AI_MIN_COUNT = 8
AI_MAX_COUNT = 12


def library_path() -> Path:
    """返回取名典故库目录路径。"""
    return settings.corpus_path / LIBRARY_REL


@lru_cache(maxsize=4)
def _load_cached(path_str: str, mtime_ns: int, size: int) -> tuple[dict, ...]:
    import json

    data = json.loads(Path(path_str).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("命名库必须是 JSON 数组")
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        src = str(item.get("from") or "").strip()
        quote = str(item.get("quote") or "").strip()
        gender = str(item.get("gender") or "中性").strip()
        kind = str(item.get("kind") or ROLE_KIND).strip()
        if not name or not src or not quote:
            continue
        out.append({
            "name": name,
            "given": str(item.get("given") or name).strip(),
            "from": src,
            "quote": quote,
            "gender": gender,
            "kind": kind,
            "source": "local",
        })
    return tuple(out)


def load_entries() -> list[dict]:
    """返回整库（带 mtime/size 缓存，改文件后自动刷新）。"""
    path = library_path()
    if not path.is_file():
        raise FileNotFoundError(f"命名库不存在：{path}")
    st = path.stat()
    return [dict(x) for x in _load_cached(str(path), st.st_mtime_ns, st.st_size)]


def library_stats() -> dict:
    """统计典故库条目总数及按类型、性别分布。"""
    entries = load_entries()
    by_kind: dict[str, int] = {}
    by_gender: dict[str, int] = {}
    for e in entries:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
        if e["kind"] == ROLE_KIND:
            by_gender[e["gender"]] = by_gender.get(e["gender"], 0) + 1
    return {"path": LIBRARY_REL, "total": len(entries), "by_kind": by_kind, "by_gender": by_gender}


def _score(entry: dict, preference: str) -> int:
    if not preference:
        return 0
    hay = f"{entry['name']} {entry['from']} {entry['quote']}"
    return sum(1 for ch in set(preference) if ch in hay)


def local_candidates(
    kind: str = ROLE_KIND,
    gender: str = "",
    preference: str = "",
    limit: int = LOCAL_CANDIDATE_COUNT,
    exclude_names: set[str] | None = None,
) -> list[dict]:
    """本地库候选：先按 kind/gender 过滤，再按偏好命中度排序稳定取前 N 条。"""
    if kind not in KINDS:
        raise ValueError(f"不支持的命名类型：{kind}")
    if gender and gender not in GENDERS:
        raise ValueError(f"不支持的性别：{gender}")
    exclude = exclude_names or set()
    pref = (preference or "").strip()
    rows = [
        e for e in load_entries()
        if e["kind"] == kind
        and (not gender or e["gender"] == gender)
        and e["name"] not in exclude
    ]
    if pref:
        ranked = sorted(enumerate(rows), key=lambda pair: (-_score(pair[1], pref), pair[0]))
        rows = [e for _, e in ranked]
    return rows[:limit]


def stats() -> dict:
    """返回典故库统计信息。"""
    return library_stats()


def clear_cache() -> None:
    """清空典故库加载缓存。"""
    _load_cached.cache_clear()