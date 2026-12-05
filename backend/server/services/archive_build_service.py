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

from server.services.canon_sync import parse_foreshadow_md

GENERATED_BY = "round5-deterministic-archive"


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
    for item in parse_foreshadow_md(text):
        fid, body = item["id"], item["body"]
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
            # 为空正文行保留条目，不伪造成“全文”
            "empty": not bool(body),
        })
    return out


def _plain_md(text: str) -> str:
    """去掉 markdown 强调/链接/列表符，避免 `**身份**：` 这种原文漏进卡片。"""
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\*\*|__|`", "", s)
    s = re.sub(r"^[\s>*+\-]+", "", s)
    s = re.sub(r"^\d+[.、)]\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_desc(text: str, limit: int = 80) -> str:
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    s = _plain_md(lines[0]) if lines else ""
    # 角色卡常见开头是字段名/年龄：`- 身份：29 岁...`；去掉字段标签，
    # 不要把“身份：身份：”这种重复带进档案。
    s = re.sub(r"^(?:身份|定位|职业|年龄|外貌|性格|与书店的关系|关系|禁忌/软肋|软肋|核心欲望)[：:]\s*", "", s)
    s = re.sub(r"^\d{1,3}[，,]\s*", "", s)
    return s[:limit]


def _identity_of(text: str) -> str:
    s = _clean_desc(text, limit=120)
    parts = [p.strip() for p in re.split(r"[，,。；;]", s) if p.strip()]
    # 跳过“29 岁”“约 50 岁”这类年龄，优先职业/身份描述
    for p in parts:
        if not re.fullmatch(r"(?:约\s*)?\d{1,3}\s*岁?", p):
            return p[:60]
    return (parts[0] if parts else "")[:60]


def _cast_role(text: str) -> str:
    """本章作用优先取“与书店的关系/本章作用”字段，其次取首行。"""
    for line in text.splitlines():
        raw = _plain_md(line)
        if not raw:
            continue
        if re.match(r"^(?:与书店的关系|本章作用|作用)[：:]", raw):
            return _clean_desc(raw, limit=80)
    return _clean_desc(text, limit=80)


CHANGE_CUE_RE = re.compile(
    r"变得|开始|决定|发现|知道|意识到|不再|终于|第一次|选择|承认|答应|拒绝|"
    r"怀疑|相信|害怕|担心|愤怒|沉默|离开|回来|拿到|失去|看见|看到|听见|"
    r"说出|告诉|想起|忘记|学会|出现|问起|答应"
)


def _change_sentences(text: str, name: str, limit: int = 3) -> list[str]:
    """从正文里提取“角色 + 变化动词”的句子；抽不到就返回空，不拿次数冒充。"""
    out: list[str] = []
    for raw in re.split(r"(?<=[。！？!?；;])\s*|\n+", text):
        s = _plain_md(raw)
        if name and name in s and CHANGE_CUE_RE.search(s):
            s = s.strip("。！？!?；; ")
            if s and s not in out:
                out.append(s[:100])
        if len(out) >= limit:
            break
    return out


def _cast_table(chapter_no: int, text: str, chars: dict[str, str], chapter_rel: str, digest: str) -> tuple[str, list[str]]:
    present = [name for name in chars if name and name in text]
    rows = []
    for i, name in enumerate(present):
        desc = _cast_role(chars[name])
        level = "A" if i == 0 else "B"
        rows.append(f"| {name} | {level} | {desc or '（角色卡无描述）'} |")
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
            identity = _identity_of(chars[name])
            changes = _change_sentences(text, name)
            condition = changes[0] if changes else "本章仅出场，未提取到明确处境变化"
            state.setdefault(name, []).append({
                "chapter": no,
                "state": {
                    "identity": identity,
                    "condition": condition,
                    "changes": changes,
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
