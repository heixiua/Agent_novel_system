"""第 N 章章纲卡自动生成（一键下一章缺卡时用）。

设计边界：
- 只补“下一章”缺的卡，不覆盖已有卡；已有卡一律以人的文件为准。
- 生成结果落 `outlines/02_章纲卡/第NN章.md`，出场表落
  `canon/chapter_cast_第NN章.md`；伏笔只追加，不覆盖 `canon/伏笔.md`。
- LLM 输出仍要过 `_normalize_card` 的结构校验（五段必须齐），
  写盘走 `book_bootstrap_service.write_card` 的读回校验（T3）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.models import Book


def chapter_card_rel(chapter: int) -> str:
    """返回指定章号章纲卡的相对路径。"""
    return f"outlines/02_章纲卡/第{int(chapter):02d}章.md"


def has_chapter_card(root: Path | str, chapter: int) -> bool:
    """判断章纲卡是否存在且非 STALE 占位。"""
    p = Path(root) / chapter_card_rel(chapter)
    if not p.is_file() or p.stat().st_size <= 20:
        return False
    # STALE 卡是“占位但不可用”，必须让 ensure 重新生成，不能当已有卡直接早退。
    head = p.read_text(encoding="utf-8", errors="replace")[:1200]
    return "STALE-DO-NOT-USE" not in head


def _read(path: Path, limit: int = 0) -> str:
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace")
    return text[:limit] if limit else text


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _one_line(s: str, limit: int = 220) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def _read_volume(root: Path) -> str:
    """第 1 卷卷纲 + 卷弧；兼容旧书的 `总纲_第1卷.md`。"""
    base = root / "outlines" / "01_大纲与规划"
    parts = [
        _read(base / "卷纲_第1卷.md", 2400),
        _read(base / "卷弧_第1卷.md", 1800),
    ]
    text = "\n\n".join(x.strip() for x in parts if x.strip())
    if text:
        return text
    return (_read(base / "总纲_第1卷.md", 2400)
            or _read(base / "总纲_定稿.md", 2400)
            or "（卷纲未提供；按上一章结尾自然推进，不要跳阶段）")


_BEAT_PLAN_REL = "canon/chapter_beat_plan.json"
_CARD_BEATS_DIR = "outlines/02_章纲卡"
_ARC_HEAD_RE = re.compile(
    r"^###\s*弧\s*(\d+)\s*[：:]\s*(.+?)（第\s*(\d+)\s*[–\-]\s*(\d+)\s*章）",
    re.M,
)


def _beat_plan_path(root: Path) -> Path:
    return root / _BEAT_PLAN_REL


def _write_json_verified(path: Path, doc: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    path.write_text(body, encoding="utf-8", newline="\n")
    if path.read_text(encoding="utf-8") != body:
        raise RuntimeError(f"写入后读回不一致：{path}")
    return str(path)


def _parse_arcs(root: Path) -> list[dict]:
    """从卷弧解析弧号和弧内节拍；不猜章分配。"""
    text = _read(root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md")
    if not text.strip():
        return []
    hits = list(_ARC_HEAD_RE.finditer(text))
    arcs: list[dict] = []
    for i, hit in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        block = text[hit.end():end]
        line = ""
        for ln in block.splitlines():
            if ln.strip().startswith("- 弧内节拍"):
                line = ln.split("：", 1)[-1].strip()
                break
        if not line:
            continue
        raw_beats = [x.strip().strip("。") for x in re.split(r"[；;]", line) if x.strip()]
        beats = [
            {"id": f"A{int(hit.group(1))}-B{j + 1}", "text": t}
            for j, t in enumerate(raw_beats)
        ]
        arcs.append({
            "arc": int(hit.group(1)),
            "title": hit.group(2).strip(),
            "chapter_range": [int(hit.group(3)), int(hit.group(4))],
            "beats": beats,
        })
    return arcs


def _card_exists(root: Path, chapter: int) -> bool:
    return has_chapter_card(root, chapter)


def build_beat_plan(root: Path) -> dict:
    """确定性生成 canon/chapter_beat_plan.json；已有 used_by/bridge 保留。"""
    arcs = _parse_arcs(root)
    old = _load_json(_beat_plan_path(root)) or {}
    plan: dict[str, Any] = {
        "version": 1,
        "arcs": arcs,
        "bridge_beats": dict(old.get("bridge_beats") or {}) if isinstance(old.get("bridge_beats"), dict) else {},
    }
    old_arcs = old.get("arcs") if isinstance(old.get("arcs"), list) else []
    old_used = {}
    for a in old_arcs:
        if isinstance(a, dict) and isinstance(a.get("used_by"), dict):
            old_used[int(a.get("arc") or 0)] = dict(a["used_by"])
    for a in arcs:
        # 已有计划优先；没有则只在第 1 章卡已存在时登记“第 1 章吃掉整弧”。
        a["used_by"] = dict(old_used.get(int(a["arc"]), {}))
        if not a["used_by"] and _card_exists(root, a["chapter_range"][0]):
            first = a["chapter_range"][0]
            a["used_by"][str(first)] = [b["id"] for b in a["beats"]]
    _write_json_verified(_beat_plan_path(root), plan)
    return plan


def load_beat_plan(root: Path) -> dict | None:
    """有卷弧才启用 beat plan；没有卷弧的旧书走兼容分支。"""
    if not (root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md").is_file():
        return None
    p = _beat_plan_path(root)
    if p.is_file():
        data = _load_json(p)
        if isinstance(data, dict) and isinstance(data.get("arcs"), list):
            return data
    return build_beat_plan(root)


def _beat_text(items: list[dict]) -> str:
    return "\n".join(f"- {b.get('id')}：{b.get('text')}" for b in items if b.get("text"))


def _used_beat_lines(plan: dict, exclude: int = 0) -> str:
    """把已用拍展开成 id+正文，单给 id 模型读不出“不许写什么”。"""
    by_id: dict[str, str] = {}
    for arc in plan.get("arcs") or []:
        for b in arc.get("beats") or []:
            if isinstance(b, dict) and b.get("id"):
                by_id[str(b["id"])] = str(b.get("text") or "")
    for beats in (plan.get("bridge_beats") or {}).values():
        for b in beats or []:
            if isinstance(b, dict) and b.get("id"):
                by_id[str(b["id"])] = str(b.get("text") or "")
    lines: list[str] = []
    for bid in _all_used_ids(plan, exclude=exclude):
        lines.append(f"- {bid}：{by_id.get(bid, '（正文缺）')}")
    return "\n".join(lines)


def get_chapter_beats(root: Path, chapter: int) -> dict:
    """返回本章可用的拍；桥接拍优先，弧内已用拍不得重取。"""
    plan = load_beat_plan(root)
    if plan is None:
        return {"ok": True, "source": "legacy", "beats": [], "used": []}
    chapter = int(chapter)
    bridge = (plan.get("bridge_beats") or {}).get(str(chapter))
    if isinstance(bridge, list) and bridge:
        used = _all_used_ids(plan, exclude=chapter)
        return {
            "ok": True, "source": "bridge",
            "beats": [b for b in bridge if isinstance(b, dict) and b.get("id")],
            "used": used,
            "bridge": bridge,
        }
    for arc in plan.get("arcs") or []:
        rng = arc.get("chapter_range") or [0, 0]
        if int(rng[0]) <= chapter <= int(rng[1]):
            used = _all_used_ids(plan, exclude=chapter)
            assigned = (arc.get("used_by") or {}).get(str(chapter)) or []
            if not assigned and not (arc.get("used_by") or {}) and chapter == int(rng[0]):
                # 新书第一章：这张卡还没生成，整弧拍归它；生成后立刻写 sidecar+used_by。
                return {
                    "ok": True, "source": "arc",
                    "beats": list(arc.get("beats") or []),
                    "used": used,
                    "bridge": [],
                }
            if assigned:
                by_id = {b["id"]: b for b in arc.get("beats") or []}
                return {
                    "ok": True, "source": "arc",
                    "beats": [by_id[i] for i in assigned if i in by_id],
                    "used": used,
                    "bridge": [],
                }
            return {
                "ok": False,
                "error": f"第{chapter}章在弧{arc.get('arc')}内没有可写拍："
                         f"该弧的拍已被 {list((arc.get('used_by') or {}).keys())} 章使用；请登记 bridge_beats，不许静默复制",
                "used": used,
            }
    return {"ok": False, "error": f"第{chapter}章没有 beat plan 覆盖；先补卷弧或 bridge_beats"}


def _all_used_ids(plan: dict, exclude: int = 0) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()

    def add(raw: object) -> None:
        """把非空且未重复的 id 追加到去重列表。"""
        val = str(raw or "").strip()
        if val and val not in seen:
            seen.add(val)
            ids.append(val)

    for arc in plan.get("arcs") or []:
        for ch, beat_ids in (arc.get("used_by") or {}).items():
            if int(ch) == int(exclude):
                continue
            for x in beat_ids:
                add(x)
    for ch, beats in (plan.get("bridge_beats") or {}).items():
        if int(ch) == int(exclude):
            continue
        for b in beats:
            if isinstance(b, dict):
                add(b.get("id"))
    return ids


def _norm_zh(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fff0-9]", "", str(text or ""))


def _ngrams(text: str, n: int = 4) -> set[str]:
    s = _norm_zh(text)
    return {s[i : i + n] for i in range(0, max(0, len(s) - n + 1))}


def duplicate_beat_report(root: Path, chapter: int, threshold: float = 0.55) -> dict:
    """按正文四字片段判重复拍；只比对“本章之前已登记的拍”。"""
    plan = load_beat_plan(root)
    if plan is None:
        return {"ok": True, "duplicates": [], "checked": 0, "legacy": True}
    side = _load_json(root / _card_beats_rel(chapter)) or {}
    cur = [b for b in side.get("beats") or [] if isinstance(b, dict)]
    if not cur:
        return {"ok": False, "error": "本章卡没有 beats sidecar，无法判重", "duplicates": []}
    prev: list[dict] = []
    for arc in plan.get("arcs") or []:
        for ch, ids in (arc.get("used_by") or {}).items():
            if int(ch) >= int(chapter):
                continue
            by_id = {b["id"]: b for b in arc.get("beats") or []}
            for bid in ids:
                if bid in by_id:
                    prev.append(by_id[bid])
    for ch, beats in (plan.get("bridge_beats") or {}).items():
        if int(ch) >= int(chapter):
            continue
        prev.extend([b for b in beats or [] if isinstance(b, dict)])
    dups: list[dict] = []
    checked = 0
    for a in cur:
        for b in prev:
            checked += 1
            ga, gb = _ngrams(a.get("text") or ""), _ngrams(b.get("text") or "")
            if len(ga) < 6 or len(gb) < 6:
                continue
            score = len(ga & gb) / min(len(ga), len(gb))
            if score >= threshold:
                dups.append({"beat": a.get("id"), "overlap_with": b.get("id"), "score": round(score, 3)})
    return {"ok": not dups, "duplicates": dups, "checked": checked}


def _card_beats_rel(chapter: int) -> str:
    return f"{_CARD_BEATS_DIR}/第{int(chapter):02d}章.beats.json"


def validate_card_beats(root: Path, chapter: int) -> dict:
    """卡必须有 sidecar，且 beat_ids 不得与已用拍重叠。"""
    plan = load_beat_plan(root)
    if plan is None:
        return {"ok": True, "legacy": True, "beat_ids": []}
    side = _load_json(root / _card_beats_rel(chapter))
    if not isinstance(side, dict) or not isinstance(side.get("beat_ids"), list):
        return {"ok": False, "error": f"第{chapter}章卡缺 {_card_beats_rel(chapter)}，拒绝无 beat 凭证的卡"}
    ids = [str(x) for x in side["beat_ids"]]
    if not ids:
        return {"ok": False, "error": f"第{chapter}章卡的 beat_ids 为空"}
    overlap = sorted(set(ids) & set(_all_used_ids(plan, exclude=chapter)))
    if overlap:
        return {"ok": False, "error": f"第{chapter}章卡 beat_ids 与已用拍重叠：{overlap}"}
    dup = duplicate_beat_report(root, chapter)
    if not dup.get("ok"):
        return {"ok": False, "error": f"第{chapter}章卡存在重复拍：{dup.get('duplicates')}"}
    return {"ok": True, "beat_ids": ids}


def _write_card_beats(root: Path, chapter: int, beats: list[dict], source: str) -> str:
    rel = _card_beats_rel(chapter)
    _write_json_verified(root / rel, {
        "chapter": int(chapter),
        "source": source,
        "beat_ids": [str(b["id"]) for b in beats],
        "beats": beats,
    })
    return rel


def _register_used(root: Path, chapter: int, beat_ids: list[str]) -> None:
    plan = load_beat_plan(root)
    if plan is None:
        return
    for arc in plan.get("arcs") or []:
        rng = arc.get("chapter_range") or [0, 0]
        if int(rng[0]) <= int(chapter) <= int(rng[1]):
            arc.setdefault("used_by", {})[str(chapter)] = list(beat_ids)
            break
    _write_json_verified(_beat_plan_path(root), plan)


def _read_volume_overview(root: Path) -> str:
    """给卡的卷纲概览：保留弧标题/时间带，删掉弧内节拍，防止重演整弧。"""
    return "\n".join(
        line for line in _read_volume(root).splitlines()
        if not line.strip().startswith("- 弧内节拍")
    )


def _character_entries(root: Path) -> list[dict]:
    data = _load_json(root / "canon" / "characters.json")
    if isinstance(data, dict):
        arr = data.get("characters")
        return [c for c in arr if isinstance(c, dict)] if isinstance(arr, list) else []
    return [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []


def _premise(root: Path) -> str:
    data = _load_json(root / "outlines" / "00_元数据" / "book.json") or {}
    if isinstance(data, dict):
        return _one_line(data.get("one_line_idea") or data.get("logline") or "")
    return ""


def _protagonist(root: Path) -> tuple[str, str]:
    entries = _character_entries(root)
    pick = None
    for c in entries:
        tier = str(c.get("tier") or "").upper()
        if tier in ("A", "主角", "PROTAGONIST"):
            pick = c
            break
    if pick is None and entries:
        pick = entries[0]
    if not pick:
        return "", "（角色表未提供；按书名与世界观自行确定本章 POV 主角）"
    name = str(pick.get("id") or pick.get("name") or "").strip()
    brief = {
        "name": name,
        "role": _one_line(pick.get("role") or pick.get("identity") or ""),
        "description": _one_line(pick.get("description") or pick.get("bio") or ""),
        "voice": _one_line(pick.get("voice") or ""),
        "syntax_ban": _one_line(pick.get("syntax_ban") or ""),
    }
    return name, json.dumps(brief, ensure_ascii=False, indent=2)


def _characters_block(root: Path) -> str:
    entries = _character_entries(root)
    lines: list[str] = []
    for c in entries[:24]:
        name = str(c.get("id") or c.get("name") or "").strip()
        if not name:
            continue
        bits = []
        role = _one_line(c.get("role") or c.get("identity") or "", 60)
        if role:
            bits.append(role)
        desc = _one_line(c.get("description") or c.get("bio") or "", 180)
        if desc:
            bits.append(desc)
        voice = _one_line(c.get("voice") or "", 100)
        if voice:
            bits.append(f"声纹：{voice}")
        lines.append(f"- {name}：" + "；".join(bits))
    if lines:
        return "\n".join(lines)
    return _read(root / "canon" / "角色.md", 2200) or "（角色表未提供）"


def _section_body(md: str, heading: str) -> str:
    """取 Markdown 中某个二级标题下的正文（到下一个二级标题为止）。"""
    if not md:
        return ""
    i = md.find(heading)
    if i < 0:
        return ""
    start = i + len(heading)
    end = md.find("\n## ", start)
    chunk = md[start:end] if end >= 0 else md[start:]
    return chunk.strip()


def _numbers_text(root: Path) -> str:
    data = _load_json(root / "canon" / "numbers.json") or {}
    facts = data.get("facts") if isinstance(data, dict) else []
    forbidden = data.get("forbidden") if isinstance(data, dict) else []
    lines: list[str] = []
    if isinstance(facts, list):
        for f in facts:
            if isinstance(f, dict) and f.get("key") and f.get("value"):
                lines.append(f"- {f['key']}：{f['value']}")
    if isinstance(forbidden, list) and forbidden:
        lines.append("禁用值（不得写进章纲卡）：" + "、".join(map(str, forbidden)))
    return "\n".join(lines) or "（numbers.json 未提供）"


def _forbidden_number_hits(root: Path, text: str) -> list[str]:
    """数字禁值校验：已被事实值/别名覆盖的禁值不算；其余命中即拒绝。"""
    data = _load_json(root / "canon" / "numbers.json") or {}
    facts = data.get("facts") if isinstance(data, dict) else []
    forbidden = data.get("forbidden") if isinstance(data, dict) else []
    known: list[str] = []
    if isinstance(facts, list):
        for f in facts:
            if not isinstance(f, dict):
                continue
            for k in ("value",):
                v = str(f.get(k) or "")
                if v:
                    known.append(v)
            for a in f.get("aliases") or []:
                if a:
                    known.append(str(a))
    hits: list[str] = []
    for bad in forbidden or []:
        s = str(bad or "")
        if not s:
            continue
        if any(s in k for k in known if k):
            continue
        if s in text:
            hits.append(s)
    return hits


def _fix_card_number_labels(value: Any) -> Any:
    """卡面常见错标：工食银是日额三分，二钱四/一两是实发合计，不是工食银。"""
    if isinstance(value, str):
        return (value
                .replace("工食银二钱四分", "实发二钱四分")
                .replace("工食银二钱四", "实发二钱四")
                .replace("工食银一两", "抚恤减半实发一两"))
    if isinstance(value, list):
        return [_fix_card_number_labels(v) for v in value]
    if isinstance(value, dict):
        return {k: _fix_card_number_labels(v) for k, v in value.items()}
    return value


def _previous_state(root: Path, chapter: int) -> str:
    prev = int(chapter) - 1
    if prev <= 0:
        return "（本章是开篇，没有上一章；按卷纲建立开场事件）"
    data = _load_json(root / "canon" / "chapter_continuity.json") or {}
    ch = {}
    if isinstance(data, dict):
        ch = (data.get("chapters") or {}).get(str(prev)) or {}
    bits: list[str] = []
    ending = ""
    if isinstance(ch, dict):
        if ch.get("start") or ch.get("end"):
            bits.append(f"时间：{ch.get('start', '?')} → {ch.get('end', '?')}")
        if ch.get("main_place"):
            bits.append(f"主场景：{ch['main_place']}")
        if ch.get("places"):
            bits.append("涉及地点：" + "、".join(map(str, ch["places"])))
        if ch.get("cast"):
            bits.append("出场：" + "、".join(map(str, ch["cast"])))
        # 阶段AW：上一章状态必须吃章末，不再喂开头摘录（旧档案缺 ending 时现算）
        ending = str(ch.get("ending") or "").strip()
        if not ending:
            body = _read(root / "chapters" / f"第{prev:02d}章.md")
            if body.strip():
                from server.services.archive_build_service import _chapter_ending
                ending = _chapter_ending(body)
        if ending:
            bits.append("章末：" + ending)
    if not ending:
        body = _read(root / "chapters" / f"第{prev:02d}章.md")
        if body.strip():
            from server.services.archive_build_service import _chapter_ending
            ending = _chapter_ending(body)
            if ending:
                bits.append("章末：" + ending)
    # 仅旧档案兜底：既无 ending 又无正文可现算时，才退回旧 summary（不再作为默认状态）
    if not ending and isinstance(ch, dict) and ch.get("summary"):
        bits.append("摘要：" + str(ch["summary"]))
    if not bits:
        body = _read(root / "chapters" / f"第{prev:02d}章.md")
        if body.strip():
            bits.append("上一章结尾：" + _one_line(body[-700:], 700))
        cast = _read(root / "canon" / f"chapter_cast_第{prev:02d}章.md", 600)
        if cast.strip():
            bits.append("上一章出场表：\n" + cast)
    else:
        body = _read(root / "chapters" / f"第{prev:02d}章.md")
        if body.strip():
            bits.append("上一章章末原文（最后 700 字）：" + _one_line(body[-700:], 700))
        prev_card = _read(root / "outlines" / "02_章纲卡" / f"第{prev:02d}章.md")
        # 阶段V（V5）：新卡用「章末钩子」；旧卡兼容「章末停点」与更旧的「五、章末钩子」。
        hook = ""
        if prev_card:
            hook = (_section_body(prev_card, "## 三、章末钩子")
                    or _section_body(prev_card, "## 三、章末停点")
                    or _section_body(prev_card, "## 五、章末钩子"))
        if hook:
            bits.append("上一章章末钩子：" + _one_line(hook, 300))
        cast = _read(root / "canon" / f"chapter_cast_第{prev:02d}章.md", 600)
        if cast.strip():
            bits.append("上一章出场表：\n" + cast)
    return "\n".join(bits) or "（上一章档案未整理；不要凭空补上一章未发生的事）"


def _previous_summaries(root: Path, chapter: int, limit: int = 3) -> str:
    data = _load_json(root / "canon" / "chapter_continuity.json") or {}
    chapters = data.get("chapters") if isinstance(data, dict) else {}
    if not isinstance(chapters, dict):
        return "（无）"
    rows: list[tuple[int, dict]] = []
    for k, v in chapters.items():
        try:
            n = int(k)
        except (TypeError, ValueError):
            continue
        if n < int(chapter) and isinstance(v, dict):
            rows.append((n, v))
    rows.sort(key=lambda x: x[0])
    lines: list[str] = []
    for n, v in rows[-limit:]:
        txt = str(v.get("ending") or v.get("summary") or "").strip()
        if txt:
            lines.append(f"第{n}章：{_one_line(txt, 260)}")
    return "\n".join(lines) or "（无）"


async def ensure_chapter_card(
    book: Book,
    chapter: int,
    instruction: str = "",
    hooks: Any = None,
    model: str = "",
    structure: str = "full",
) -> dict:
    """确保第 N 章有章纲卡；没有就生成并落盘。

    返回 {ok, generated, path, title, files, error?}。不抛异常给 worker。
    阶段AI：structure=minimal 时走极简章纲卡 prompt（「1 件事」），默认 full 走 chapter_card_next 零改动。
    """
    from server.services.structure_mode import MINIMAL_RULE_ANCHOR, is_minimal, normalize_structure

    structure = normalize_structure(structure)
    chapter = int(chapter)
    root = Path(book.content_root)
    rel = chapter_card_rel(chapter)
    plan = load_beat_plan(root)
    if has_chapter_card(root, chapter):
        # 阶段BA：已有卡补产 C3 sidecar；不覆盖卡本身，也不覆盖已有 sidecar
        try:
            from server.services.chapter_card_c3_check import ensure_card_c3_sidecar
            ensure_card_c3_sidecar(root, chapter)
        except Exception:  # noqa: BLE001
            pass
        if plan is not None:
            valid = validate_card_beats(root, chapter)
            if not valid.get("ok"):
                return {"ok": False, "path": rel, "error": valid.get("error") or "章纲卡 beat 校验失败"}
        return {"ok": True, "generated": False, "path": rel, "title": ""}

    if hooks is not None and hooks.cancelled():
        return {"ok": False, "cancelled": True, "error": "用户取消（章纲卡生成前）"}

    try:
        from server.services import llm_service
        from server.prompting.registry import get_prompt
        from server.prompting.style_library import read_style_contract

        beats_ctx = get_chapter_beats(root, chapter)
        if plan is not None and not beats_ctx.get("ok"):
            return {"ok": False, "path": rel, "error": beats_ctx.get("error") or "没有可写拍"}
        if plan is None:
            beats_ctx = {"ok": True, "source": "legacy", "beats": [], "used": [], "bridge": []}

        if hooks is not None:
            hooks.progress("plan", 4, f"第 {chapter} 章缺章纲卡，先自动生成并落盘…")

        writer_model = model or await llm_service.resolve_model_for_role(book.owner_id, "writer")
        temperature = await llm_service.resolve_temperature_for_role(book.owner_id, "writer")
        premise = _premise(root)
        protagonist_name, protagonist_json = _protagonist(root)
        style_contract = read_style_contract(root)
        beats = [b for b in beats_ctx.get("beats") or [] if isinstance(b, dict)]
        bridge = beats_ctx.get("bridge") or []
        prompt = get_prompt(
            "chapter_card_next_minimal" if is_minimal(structure) else "chapter_card_next"
        ).render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract or "（本书风格范式未提供；按风格名执行）",
            premise=premise or "（未给一句话设定；按书名、世界观与卷纲推进，不要新增与口径表冲突的硬事实）",
            worldview=_read(root / "outlines" / "01_大纲与规划" / "世界观设定.md", 2600)
            or "（世界观文件未提供）",
            canon=_read(root / "canon" / "口径表.md", 2600) or "（口径表未提供）",
            numbers=_numbers_text(root),
            volume=_read_volume_overview(root),
            beats_for_chapter=_beat_text(beats) or "（本书未提供卷弧拍；按上一章结尾推进，不许重写上一章）",
            used_beats=_used_beat_lines(plan, exclude=chapter) if plan is not None else "（无）",
            bridge_beats=_beat_text([b for b in bridge if isinstance(b, dict)]) or "（无）",
            beat_source=beats_ctx.get("source") or "legacy",
            protagonist=protagonist_json,
            characters=_characters_block(root),
            chapter_number=str(chapter),
            instruction=(instruction or "").strip() or "（无额外要求；按卷纲自然推进，不要跳阶段）",
            previous_state=_previous_state(root, chapter),
            previous_summaries=_previous_summaries(root, chapter),
        )
        r = llm_service._chat(
            "writer",
            [{"role": "user", "content": prompt}],
            max_tokens=6000,
            timeout=300,
            model=writer_model,
            temperature=temperature,
            cancel_check=hooks.cancelled if hooks is not None else None,
        )
        if hooks is not None and hooks.cancelled():
            return {"ok": False, "cancelled": True, "error": "用户取消（章纲卡生成中止）"}
        if not r.get("ok"):
            return {"ok": False, "error": f"章纲卡模型调用失败：{r.get('error') or '未知错误'}"}

        raw = llm_service.parse_json_loose(r.get("text") or "")
        if not isinstance(raw, dict):
            preview = _one_line(r.get("text") or "", 400)
            return {
                "ok": False,
                "error": f"章纲卡没有返回合法 JSON（长度 {len(r.get('text') or '')}；前 400 字：{preview}）",
            }
        from server.services.book_bootstrap_content import card_required
        from server.services.book_bootstrap_service import _normalize_card, write_card

        try:
            card = _normalize_card(raw, {"protagonist": {"name": protagonist_name}}, structure=structure)
            card = _fix_card_number_labels(card)
        except Exception as e:  # noqa: BLE001
            # T1：模型输出缺节不能直接失败。把“缺了哪几节”作为确定性反馈，
            # 同一 prompt 再要一次完整 JSON；只重试一次，避免无限循环。
            last_err = f"章纲卡结构不完整：{e}"
            strict_note = (
                "\n\n## 输出前自检（本次必须完整）\n"
                f"上一次输出被校验拒绝：{last_err}\n"
                "请重新输出完整 JSON；`chapter_card_md` 必须逐字包含以下 5 个二级标题，"
                "每个标题下至少写 1 行正文。宁可每节短，不许缺节：\n"
                + "\n".join(f"- {s}" for s in card_required(structure))
                + (f"\n- 第 5 节第一句必须逐字写：{MINIMAL_RULE_ANCHOR}" if is_minimal(structure) else "")
            )
            r2 = llm_service._chat(
                "writer",
                [{"role": "user", "content": prompt + strict_note}],
                max_tokens=7000,
                timeout=300,
                model=writer_model,
                temperature=temperature,
                cancel_check=hooks.cancelled if hooks is not None else None,
            )
            if hooks is not None and hooks.cancelled():
                return {"ok": False, "cancelled": True, "error": "用户取消（章纲卡补全校验中止）"}
            if not r2.get("ok"):
                return {"ok": False,
                        "error": f"章纲卡模型调用失败：{r2.get('error') or '未知错误'}"}
            raw2 = llm_service.parse_json_loose(r2.get("text") or "")
            if not isinstance(raw2, dict):
                return {"ok": False, "error": last_err + "；补全重试仍未返回合法 JSON"}
            try:
                card = _normalize_card(raw2, {"protagonist": {"name": protagonist_name}}, structure=structure)
                card = _fix_card_number_labels(card)
            except Exception as e2:  # noqa: BLE001
                return {"ok": False, "error": f"章纲卡结构不完整：{e2}"}
            r = r2

        hits = _forbidden_number_hits(root, json.dumps(card, ensure_ascii=False))
        if hits:
            return {
                "ok": False,
                "path": rel,
                "error": f"章纲卡踩了数字禁值：{hits}；请按 numbers.json 真源重写，不许写差额或禁用日期",
            }

        # 生成期间可能已有人补卡：不覆盖人的文件。
        if has_chapter_card(root, chapter):
            return {"ok": True, "generated": False, "path": rel, "title": ""}

        files = write_card(book, card, chapter=chapter)
        # 阶段BA：卡面 C3 结构 sidecar（3 件事 / 钩子 / 阻力 / 显式新增项），写后读回校验
        from server.services.chapter_card_c3_check import write_card_c3
        c3_out = write_card_c3(root, chapter, str(card.get("chapter_card_md") or ""))
        files[c3_out["path"]] = c3_out["path"]
        if plan is not None:
            beat_ids = [str(b["id"]) for b in beats]
            if not beat_ids:
                return {"ok": False, "path": rel, "error": "章纲卡已写但 beat_ids 为空"}
            overlap = sorted(set(beat_ids) & set(_all_used_ids(plan, exclude=chapter)))
            if overlap:
                return {"ok": False, "path": rel, "error": f"章纲卡 beat_ids 与已用拍重叠：{overlap}"}
            _write_card_beats(root, chapter, beats, beats_ctx.get("source") or "arc")
            _register_used(root, chapter, beat_ids)
            files[_card_beats_rel(chapter)] = _card_beats_rel(chapter)
        title = str(card.get("chapter_title") or "").strip()
        if hooks is not None:
            hooks.progress("plan", 8, f"第 {chapter} 章章纲卡已生成：{title or rel}")
        return {
            "ok": True,
            "generated": True,
            "path": rel,
            "title": title,
            "files": sorted(files),
            "model": r.get("model"),
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"章纲卡生成失败：{e}"}
