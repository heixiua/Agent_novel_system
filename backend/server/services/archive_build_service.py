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

from server.services.canon_sync import load_foreshadow_items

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


def _chapter_summary(text: str, limit: int = 300) -> str:
    """本章梗概：至少 2–3 句事实链，不能只拿正文首句（P2-4）。

    旧实现按空行取第一段：第 3 章只有“上午十点，市档案馆接待室。”，
    读者看不到谁来了、发生了什么。这里跨段取前 2–3 个完整句，去掉章节
    标题行/章节号前缀；句子超长时按标点收束，绝不半词硬截。
    """
    lines = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        # 正文可能手写“第3章：”标题行，不能当事实句塞进梗概
        s = re.sub(r"^第\s*[0-9一二三四五六七八九十百]+\s*章\s*[：:、.\s]+", "", s)
        if s:
            lines.append(s)
    body = "\n".join(lines)
    sents: list[str] = []
    for para in re.split(r"\n\s*\n", body):
        flat = " ".join(x.strip() for x in para.splitlines() if x.strip())
        if not flat:
            continue
        for sent in re.split(r"(?<=[。！？!?])\s*", flat):
            sent = sent.strip()
            if sent:
                sents.append(sent)
            if len(sents) >= 3:
                break
        if len(sents) >= 3:
            break
    if not sents:
        return _first_para(text, limit)
    out = ""
    for sent in sents:
        candidate = (out + sent).strip()
        if out and len(candidate) > limit:
            break
        out = candidate
        if len(out) >= 90 and len(sents) >= 2:
            # 已经拿到 2 句以上、接近预算就收，避免为了凑 3 句塞进无关段落
            if len(out) >= limit * 0.6:
                break
    if not out:
        out = sents[0]
    if len(out) > limit:
        out = _clip_complete(out, limit)
    return out


def _clip_complete(s: str, limit: int) -> str:
    """按句/逗号边界截断，避免“性格：冷”“实习”这种半词尾巴（P2-4）。"""
    s = (s or "").strip()
    if len(s) <= limit:
        return s
    window = s[:limit]
    for mark in "。！？!?；;":
        idx = window.rfind(mark)
        if idx >= 20:
            return window[: idx + 1].rstrip()
    for mark in "，,、":
        idx = window.rfind(mark)
        if idx >= 20:
            return window[:idx].rstrip()
    return window.rstrip()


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


def _foreshadows(root: Path) -> list[dict]:
    """伏笔条目走共享出口（P2-09/10）：md 人源优先、json 兜底、章纲卡回填章号。"""
    return load_foreshadow_items(root)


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
    return _clip_complete(s, limit)


def _first_sentence(text: str) -> str:
    """取第一个完整句；没有句号时整段返回，交给 _clip_complete 按逗号收束。"""
    s = _plain_md(text)
    parts = re.split(r"(?<=[。！？!?])\s*", s, maxsplit=1)
    return parts[0].strip() if parts else ""


def _identity_of(text: str) -> str:
    s = _clean_desc(text, limit=120)
    parts = [p.strip() for p in re.split(r"[，,。；;]", s) if p.strip()]
    # 跳过“29 岁”“约 50 岁”这类年龄，优先职业/身份描述
    for p in parts:
        if not re.fullmatch(r"(?:约\s*)?\d{1,3}\s*岁?", p):
            return p[:60]
    return (parts[0] if parts else "")[:60]


_RELATION_HEAD_RE = re.compile(r"^(?:与书店的关系|本章作用|作用|关系)[：:]")
_IDENTITY_HEAD_RE = re.compile(r"^(?:身份|定位|职业|年龄|外貌|性格)[：:]")


def _cast_role(text: str) -> tuple[str, str]:
    """返回 (描述, 类型 relation/identity/empty)。

    P2-11：优先取“与书店的关系/本章作用/关系”字段；只拿到身份/年龄/外貌时
    不冒充关系，标 identity，由表格加“身份：”前缀，不混进关系栏。
    """
    for line in text.splitlines():
        raw = _plain_md(line)
        if not raw:
            continue
        if _RELATION_HEAD_RE.match(raw):
            return _clean_desc(raw, limit=120), "relation"
    first = _first_sentence(text)
    if not first:
        return "", "empty"
    if _IDENTITY_HEAD_RE.match(first) or re.search(r"\d{1,3}\s*岁", first):
        return _clean_desc(first, limit=120), "identity"
    return _clean_desc(first, limit=120), "relation"


CHANGE_CUE_RE = re.compile(
    r"变得|开始|决定|发现|知道|意识到|不再|终于|第一次|选择|承认|答应|拒绝|"
    r"怀疑|相信|害怕|担心|愤怒|沉默|离开|回来|拿到|失去|看见|看到|听见|"
    r"说出|告诉|想起|忘记|学会|出现|问起|答应"
)


_LEAD_LIST_RE = re.compile(r"^(?:[-*]|\d+[.、)]|[一二三四五六七八九十]+[、.])\s*")
_STRAY_PUNCT = "\"“”'‘’；;，, "


def _clean_change_sentence(raw: str, limit: int = 100) -> str:
    """整理一条变化句（P2-11）：去开头孤立引号/列表符，保留完整句末标点。

    - 不再 strip 标点后 `s[:100]` 硬切；
    - 超长才走 `_clip_complete` 按句/逗号边界收束，并补 `。`；
    - 输出不得以引号/分号/逗号开头或结尾，不留半句。
    """
    s = _plain_md(raw)
    s = _LEAD_LIST_RE.sub("", s)
    s = re.sub(r"^[\"“”'‘’（(]+", "", s)
    s = s.strip()
    if not s:
        return ""
    if len(s) > limit:
        s = _clip_complete(s, limit)
        if s and s[-1] not in "。！？!?；;":
            s = s + "。"
    return s.strip(_STRAY_PUNCT)


def _change_sentences(text: str, name: str, limit: int = 3) -> list[str]:
    """从正文里提取“角色 + 变化动词”的句子；抽不到就返回空，不拿次数冒充。"""
    out: list[str] = []
    for raw in re.split(r"(?<=[。！？!?；;])\s*|\n+", text):
        s = _clean_change_sentence(raw)
        if name and name in s and CHANGE_CUE_RE.search(s):
            if s and s not in out:
                out.append(s)
        if len(out) >= limit:
            break
    return out


def _cast_table(chapter_no: int, text: str, chars: dict[str, str], chapter_rel: str, digest: str) -> tuple[str, list[str]]:
    present = [name for name in chars if name and name in text]
    rows = []
    for i, name in enumerate(present):
        desc, kind = _cast_role(chars[name])
        level = "A" if i == 0 else "B"
        # P2-11：身份描述不冒充关系，单列“身份：”标签；无描述留空提示。
        if kind == "identity":
            desc = f"身份：{desc}" if desc else "身份未登记"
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


# ---------- 数值总账（2026-12-09 新增，缺口 #13）----------
# 马良硬规矩：「总账按『变化 → 结余』逐章累计，必须对得上；推不出来的数不编，
# 放进待确认，而不是凑一个结余。」墨案原来只有 character_state 的自然语言变化，没有可核算的总账。
_NUM_RE = re.compile(r"([\u4e00-\u9fff]{1,6}?)\s*(?:从|由)?\s*(\d+(?:\.\d+)?)\s*"
                     r"(两|文|斗|升|石|亩|贯|钱|个|条|张|页|日|天|年|月|人|房|间|斤|尺|寸|里)")
# 变化动词：收/付/得/花/给/退/扣/赔/垫/领/支/进/出/剩/余
_NUM_VERB = re.compile(r"(收|付|得|花|给|退|扣|赔|垫|领|支|进|出|剩|余|剩|多|少|加了|减了)")


def _numeric_ledger(chapters: list[tuple[int, Path, str]], chars: dict[str, str]) -> dict:
    """从已写正文里抽「数值变化」，按章累计成总账。

    只做**可确认**的抽取：句子里同时出现「变化动词 + 数量 + 单位」才记。
    抽不准的进 pending，不硬凑结余（对标马良「推不出来的数不编」）。
    """
    ledger: dict[str, dict] = {}
    pending: list[dict] = []

    for no, _path, text in chapters:
        for raw in re.split(r"[。！？\n]", text):
            sent = raw.strip()
            if len(sent) < 6 or len(sent) > 120:
                continue
            if not _NUM_VERB.search(sent):
                continue
            m = _NUM_RE.search(sent)
            if not m:
                continue
            item, amount, unit = m.group(1).strip(), m.group(2), m.group(3)
            # 数量太离谱的（可能是年号/章号）跳过
            try:
                val = float(amount)
            except ValueError:
                continue
            if val > 100000:
                continue
            key = f"{item}{unit}"
            sign = -1 if any(k in sent for k in ("付", "花", "给", "退", "扣", "赔", "垫", "支", "出", "少")) else 1
            rec = ledger.setdefault(key, {"item": item, "unit": unit, "moves": [], "balance": 0.0})
            rec["moves"].append({"chapter": no, "delta": sign * val, "quote": sent[:60]})
            rec["balance"] = round(rec["balance"] + sign * val, 4)
            if len(rec["moves"]) > 40:
                pending.append({"chapter": no, "reason": "变化次数过多（>40），可能是抽取误命中", "quote": sent[:60]})

    return {
        "items": list(ledger.values()),
        "pending": pending,
        "note": "总数按「变化 → 结余」累计；抽不准的进 pending，不凑数。",
    }


def _time_marks(chapters: list[tuple[int, Path, str]]) -> list[dict]:
    """时间线：逐章记时间，并标注是**正文写明的**还是**推算的**（缺口 #13）。

    依据：句子里出现具体时刻/日期词的算「写明」；只有"次日""三天后"这类
    相对表述的算「推算」，前者置信度更高。
    """
    ABS_RE = re.compile(r"(?:[\u4e00-\u9fff]{2,4}年)?[\u4e00-\u9fff]{1,3}月[\u4e00-\u9fff]{1,3}"
                        r"|[\u4e00-\u9fff]{1,2}时[\u4e00-\u9fff]{1,2}刻|卯时|辰时|巳时|午时|"
                        r"未时|申时|酉时|戌时|亥时|子时|丑时|寅时")
    REL_RE = re.compile(r"次日|第二天|三天后|三日后|过了.{0,4}天|当夜|同日|隔日|一个月后|半月后")

    out: list[dict] = []
    prev_mark = ""
    for no, _path, text in chapters:
        abs_hits = ABS_RE.findall(text)
        rel_hits = REL_RE.findall(text)
        if abs_hits:
            out.append({"chapter": no, "mark": abs_hits[0], "evidence": "正文写明",
                        "certainty": "high", "others": abs_hits[1:6]})
            prev_mark = abs_hits[-1]
        elif rel_hits:
            out.append({"chapter": no, "mark": rel_hits[0], "evidence": "由相对表述推算",
                        "certainty": "medium", "base": prev_mark, "others": rel_hits[1:6]})
        else:
            out.append({"chapter": no, "mark": "", "evidence": "正文未写时间",
                        "certainty": "low"})
    return out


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
        summary = _chapter_summary(text)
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

    fores = _foreshadows(root)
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

    # 2026-12-09 加：数值总账 + 时间线（缺口 #13）
    # 复用已读到的章节文件列表（_chapter_files 已在上方跑过）。
    try:
        _chaps = _chapter_files(root)
        ledger_doc = {
            "generated_by": GENERATED_BY,
            "generated_at": generated_at,
            **_numeric_ledger(_chaps, chars),
        }
        times_doc = {
            "generated_by": GENERATED_BY,
            "generated_at": generated_at,
            "chapters": _time_marks(_chaps),
        }
    except Exception as e:  # noqa: BLE001
        ledger_doc = {"generated_by": GENERATED_BY, "items": [], "pending": [],
                      "note": f"总账生成失败：{e}"}
        times_doc = {"generated_by": GENERATED_BY, "chapters": []}

    _write_json(canon / "memory.json", memory)
    _write_json(canon / "character_state.json", character_state)
    _write_json(canon / "chapter_continuity.json", cont_doc)
    _write_json(canon / "foreshadow.json", foreshadow)
    _write_json(canon / "数值总账.json", ledger_doc)
    _write_json(canon / "时间线.json", times_doc)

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
            "canon/数值总账.json",
            "canon/时间线.json",
            *cast_files,
        ],
        "counts": {
            "memory": len(memory_items),
            "character_state": sum(len(v) for v in state.values()),
            "chapter_continuity": len(continuity),
            "foreshadow": len(fores),
            "numeric_ledger": len(ledger_doc.get("items") or []),
            "time_marks": len(times_doc.get("chapters") or []),
            "cast": len(cast_files),
        },
    }
