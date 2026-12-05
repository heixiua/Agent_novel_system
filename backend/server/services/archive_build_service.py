"""档案生成（确定性提取，来源可追溯）。

任务书 P1-B 要求：产品内生成
  canon/memory.json
  canon/character_state.json
  canon/chapter_continuity.json
  canon/foreshadow.json
  canon/chapter_cast_第NN章.md
且每条能回溯到章节/来源文件。本模块只读正文与 canon md，确定性抽取，不调模型、不编造剧情。

每条记录统一带 source：
  {"path": "chapters/第03章.md", "chapter": 3, "sha256": "...", "generated_at": "..."}
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

GENERATED_BY = "round4-deterministic-archive"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def _write_checked(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    if p.read_text(encoding="utf-8") != text:
        raise RuntimeError(f"写入后读回不一致：{p}")


def _write_json(p: Path, data: dict) -> None:
    _write_checked(p, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _chapter_files(root: Path) -> list[tuple[int, Path, str]]:
    out: list[tuple[int, Path, str]] = []
    cdir = root / "chapters"
    if not cdir.is_dir():
        return out
    for p in sorted(cdir.glob("第*章.md")):
        m = re.match(r"^第0*(\d+)章\.md$", p.name)
        if not m:
            continue
        text = _read(p)
        if text.strip():
            out.append((int(m.group(1)), p, text))
    return out


def _md_sections(text: str) -> dict[str, str]:
    """按 `## 标题` 切段；标题去尾部括号注释。"""
    out: dict[str, str] = {}
    cur = ""
    buf: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = re.sub(r"（[^）]*）$", "", m.group(1).strip())
            buf = []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def _characters(settings_text: str) -> dict[str, str]:
    return {k: v for k, v in _md_sections(settings_text).items() if k}


def _first_para(text: str, limit: int = 180) -> str:
    for para in re.split(r"\n\s*\n", text):
        s = " ".join(x.strip() for x in para.splitlines() if x.strip())
        if s:
            return s[:limit]
    return ""


def _places(settings_text: str) -> list[str]:
    body = _md_sections(settings_text).get("地点", "")
    terms: list[str] = []
    for q in re.findall(r"[“\"]([^”\"]{2,30})[”\"]", body):
        terms.append(q)
    for seg in re.split(r"[，,。；;、\n]", body):
        seg = re.sub(r"^(?:南方|北方|老城|城东|城西|两层|二楼|一楼|临街|位于|在)", "", seg.strip())
        if 2 <= len(seg) <= 24 and re.search(r"(馆|房|街|巷|店|楼|城|院|校|厂|门|桥|站)$", seg):
            terms.append(seg)
    out: list[str] = []
    for t in terms:
        t = t.strip()
        if t and t not in out:
            out.append(t)
    return out


TIME_RE = re.compile(
    r"(?:19|20)\d{2}年(?:\d{1,2}月)?(?:\d{1,2}日)?|第[一二三四五六七八九十百]+天|当天|次日|夜里|清晨|傍晚|拆迁前\d+天"
)


def _times(text: str) -> tuple[str, str]:
    hits = TIME_RE.findall(text)
    if not hits:
        return "", ""
    return hits[0], hits[-1]


def _foreshadows(text: str) -> list[dict]:
    out: list[dict] = []
    for line in text.splitlines():
        m = re.match(r"^\s*[-*]\s*(F\d+)\s*[：:、.\s]\s*(.*)$", line)
        if not m:
            continue
        fid, body = m.group(1), m.group(2).strip()
        chs = [int(x) for x in re.findall(r"第\s*(\d+)\s*章", body)]
        planted = 0
        pm = re.search(r"第\s*(\d+)\s*章\s*埋", body)
        if pm:
            planted = int(pm.group(1))
        elif chs:
            planted = chs[0]
        recover = 0
        rm = re.search(r"第\s*(\d+)\s*章[^，。；\n]{0,6}(?<!待)(?:回收|揭|解决|闭环)", body)
        if not rm:
            rm = re.search(r"(?<!待)(?:回收|揭|解决|闭环)[^。；\n]*?第\s*(\d+)\s*章", body)
        if rm:
            recover = int(rm.group(1))
        sm = re.search(r"状态\s*[：:]\s*([^\s，,；;。]+)", body)
        status = sm.group(1) if sm else ("已回收" if "回收" in body and "待回收" not in body else "待回收")
        out.append({
            "id": fid,
            "content": body,
            "planted_chapter": planted,
            "planned_recover_chapter": recover,
            "status": status,
        })
    return out


def _cast_table(chapter_no: int, text: str, chars: dict[str, str], chapter_rel: str, digest: str) -> tuple[str, list[str]]:
    present = [name for name in chars if name and name in text]
    rows = []
    for i, name in enumerate(present):
        desc = " ".join(chars[name].splitlines()).strip()
        desc = re.sub(r"^[-*0-9.、\s]+", "", desc)[:80]
        level = "A" if i == 0 else "B"
        rows.append(f"| {name} | {level} | {desc} |")
    lines = [
        f"# 第{chapter_no:02d}章 出场人物",
        "",
        f"<!-- generated_by: {GENERATED_BY}; generated_at: {_now()}; source: {chapter_rel}; sha256: {digest} -->",
        "",
        "| 角色 | 级别 | 本章作用 |",
        "|---|---|---|",
        *rows,
    ]
    return "\n".join(lines) + "\n", present


def build_archive(root: Path) -> dict:
    """生成五类档案并落盘读回。返回统计与来源。"""
    canon = root / "canon"
    canon.mkdir(parents=True, exist_ok=True)
    chars = _characters(_read(canon / "角色.md"))
    places = _places(_read(canon / "设定.md"))
    generated_at = _now()

    memory_items: list[dict] = []
    continuity: dict[str, dict] = {}
    state: dict[str, list[dict]] = {}
    cast_files: list[str] = []

    for no, p, text in _chapter_files(root):
        rel = p.relative_to(root).as_posix()
        digest = _sha(text)
        src = {"path": rel, "chapter": no, "sha256": digest, "generated_at": generated_at}
        summary = _first_para(text)
        memory_items.append({
            "chapter": no,
            "title": f"第{no}章",
            "content": summary,
            "source": src,
        })

        start, end = _times(text)
        hit_places = [x for x in places if x in text]
        cast_text, present = _cast_table(no, text, chars, rel, digest)
        cast_rel = f"canon/chapter_cast_第{no:02d}章.md"
        _write_checked(root / cast_rel, cast_text)
        cast_files.append(cast_rel)

        continuity[str(no)] = {
            "start": start,
            "end": end,
            "main_place": hit_places[0] if hit_places else "",
            "places": hit_places,
            "cast": present,
            "summary": summary,
            "source": src,
        }

        for name in chars:
            hits = text.count(name)
            if not hits:
                continue
            desc = " ".join(chars[name].splitlines()).strip()
            identity = re.split(r"[，,。；;]", re.sub(r"^[-*0-9.、\s]+", "", desc))[0][:60]
            state.setdefault(name, []).append({
                "chapter": no,
                "state": {
                    "identity": identity,
                    "condition": f"第{no}章出场 {hits} 次",
                    "knows": [],
                },
                "source": src,
            })

    fores = _foreshadows(_read(canon / "伏笔.md"))
    fore_src = {
        "path": "canon/伏笔.md",
        "chapter": 0,
        "sha256": _sha(_read(canon / "伏笔.md")),
        "generated_at": generated_at,
    }
    for item in fores:
        item["source"] = fore_src

    memory = {
        "generated_by": GENERATED_BY,
        "generated_at": generated_at,
        "items": memory_items,
    }
    character_state = {
        "generated_by": GENERATED_BY,
        "generated_at": generated_at,
        "characters": state,
    }
    cont_doc = {
        "generated_by": GENERATED_BY,
        "generated_at": generated_at,
        "chapters": continuity,
    }
    foreshadow = {
        "generated_by": GENERATED_BY,
        "generated_at": generated_at,
        "items": fores,
    }

    _write_json(canon / "memory.json", memory)
    _write_json(canon / "character_state.json", character_state)
    _write_json(canon / "chapter_continuity.json", cont_doc)
    _write_json(canon / "foreshadow.json", foreshadow)

    return {
        "ok": True,
        "generated_at": generated_at,
        "chapters": len(memory_items),
        "characters": len(state),
        "foreshadows": len(fores),
        "cast_files": cast_files,
        "files": [
            "canon/memory.json",
            "canon/character_state.json",
            "canon/chapter_continuity.json",
            "canon/foreshadow.json",
            *cast_files,
        ],
        "counts": {
            "memory": len(memory_items),
            "character_state": sum(len(v) for v in state.values()),
            "chapter_continuity": len(continuity),
            "foreshadow": len(fores),
            "cast": len(cast_files),
        },
    }
