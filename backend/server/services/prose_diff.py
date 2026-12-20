"""段落级 diff（2026-12-09 新增，缺口 #19）。

官方的「前后对比」：AI 改动时编辑器直接显示 diff，**可逐段保留或还原**。

墨案已有的：`drafts/` 存了每版全文 + `adopt` 能整篇写入。
缺的：**看不出改了什么**，只能整篇采纳或整篇丢弃。

本模块做**段落级**（不是字符级）diff：
- 段落是写作的最小可判断单位，字符级 diff 在中文长文里噪音太大；
- 每段给出 `same / changed / added / removed` 四态 + 相似度；
- 前端可据此逐段勾选"保留新版 / 还原旧版"。
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher


def _paragraphs(text: str) -> list[str]:
    """按空行切段，去掉纯空白。保留段内换行（对白换人时必须分段）。"""
    body = re.sub(r"^---\n.*?\n---\n", "", text or "", flags=re.S)
    parts = re.split(r"\n\s*\n", body)
    return [p.strip() for p in parts if p.strip()]


def _han(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def _sim(a: str, b: str) -> float:
    """两段相似度（0–1）。用 SequenceMatcher 的 ratio。"""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def diff_paragraphs(old_text: str, new_text: str, *, threshold: float = 0.55) -> dict:
    """段落级 diff。

    返回：
        summary   {same, changed, added, removed, old_han, new_han, delta_han}
        rows      [{op, old_index, new_index, old, new, sim, old_han, new_han}, ...]
        note      说明
    """
    old_ps = _paragraphs(old_text)
    new_ps = _paragraphs(new_text)

    # 用 SequenceMatcher 在段落序列上做对齐（比逐段比更稳：能处理整段增删）
    sm = SequenceMatcher(None, old_ps, new_ps)
    rows: list[dict] = []
    counts = {"same": 0, "changed": 0, "added": 0, "removed": 0}

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                oi, ni = i1 + k, j1 + k
                rows.append({
                    "op": "same", "old_index": oi, "new_index": ni,
                    "old": old_ps[oi], "new": new_ps[ni], "sim": 1.0,
                    "old_han": _han(old_ps[oi]), "new_han": _han(new_ps[ni]),
                })
                counts["same"] += 1
        elif tag == "replace":
            # 块内逐段配对，相似度高的算 changed，其余算 removed+added
            n_old, n_new = i2 - i1, j2 - j1
            used_new = set()
            for k in range(n_old):
                oi = i1 + k
                best_j, best_s = -1, 0.0
                for m in range(n_new):
                    if m in used_new:
                        continue
                    s = _sim(old_ps[oi], new_ps[j1 + m])
                    if s > best_s:
                        best_s, best_j = s, m
                if best_j >= 0 and best_s >= threshold:
                    used_new.add(best_j)
                    ni = j1 + best_j
                    rows.append({
                        "op": "changed", "old_index": oi, "new_index": ni,
                        "old": old_ps[oi], "new": new_ps[ni], "sim": round(best_s, 3),
                        "old_han": _han(old_ps[oi]), "new_han": _han(new_ps[ni]),
                    })
                    counts["changed"] += 1
                else:
                    rows.append({
                        "op": "removed", "old_index": oi, "new_index": None,
                        "old": old_ps[oi], "new": "", "sim": 0.0,
                        "old_han": _han(old_ps[oi]), "new_han": 0,
                    })
                    counts["removed"] += 1
            for m in range(n_new):
                if m in used_new:
                    continue
                ni = j1 + m
                rows.append({
                    "op": "added", "old_index": None, "new_index": ni,
                    "old": "", "new": new_ps[ni], "sim": 0.0,
                    "old_han": 0, "new_han": _han(new_ps[ni]),
                })
                counts["added"] += 1
        elif tag == "delete":
            for k in range(i2 - i1):
                oi = i1 + k
                rows.append({
                    "op": "removed", "old_index": oi, "new_index": None,
                    "old": old_ps[oi], "new": "", "sim": 0.0,
                    "old_han": _han(old_ps[oi]), "new_han": 0,
                })
                counts["removed"] += 1
        elif tag == "insert":
            for k in range(j2 - j1):
                ni = j1 + k
                rows.append({
                    "op": "added", "old_index": None, "new_index": ni,
                    "old": "", "new": new_ps[ni], "sim": 0.0,
                    "old_han": 0, "new_han": _han(new_ps[ni]),
                })
                counts["added"] += 1

    old_total = _han("\n".join(old_ps))
    new_total = _han("\n".join(new_ps))
    return {
        "summary": {
            **counts,
            "old_paragraphs": len(old_ps),
            "new_paragraphs": len(new_ps),
            "old_han": old_total,
            "new_han": new_total,
            "delta_han": new_total - old_total,
        },
        "rows": rows,
        "note": ("两版完全一致" if not (counts["changed"] + counts["added"] + counts["removed"])
                 else f"改动 {counts['changed']} 段、新增 {counts['added']} 段、删除 {counts['removed']} 段"),
    }


def merge_paragraphs(rows: list[dict], keep: dict[str, str]) -> str:
    """按逐段选择结果合成新正文。

    keep 的键是 "old:<i>" / "new:<j>" / "same:<i>"，值是 "old" 或 "new"。
    - same：两版一样，直接取（值无关）
    - changed：取 keep 指定的那一版
    - added：只能取 new（old 为空）
    - removed：只能取 old（new 为空）
    """
    picked: list[tuple[int, str]] = []   # (排序键, 段落文本)
    for r in rows:
        op = r["op"]
        if op == "same":
            picked.append((r["new_index"], r["new"]))
        elif op == "changed":
            k = f"changed:{r['old_index']}"
            side = keep.get(k, "new")
            picked.append((r["new_index"] if side == "new" else r["old_index"] - 0.5,
                           r["new"] if side == "new" else r["old"]))
        elif op == "added":
            picked.append((r["new_index"], r["new"]))
        elif op == "removed":
            k = f"removed:{r['old_index']}"
            side = keep.get(k, "old")
            if side == "old":
                picked.append((r["old_index"] - 0.5, r["old"]))
    picked.sort(key=lambda x: x[0])
    return "\n\n".join(p[1] for p in picked if p[1].strip())
