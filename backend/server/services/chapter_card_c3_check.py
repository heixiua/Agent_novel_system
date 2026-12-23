# -*- coding: utf-8 -*-
"""阶段BA：章纲卡 C3 约束定位器（只提示，不阻断、不进返工）。

三件事：
1. `extract_card_c3`：从章纲卡 5 节里确定性抽出 3 件事 / 章末钩子 / 阻力代价条 / 显式新增项；
   写 sidecar `outlines/02_章纲卡/第NN章.c3.json`（读回校验）。
2. `check_card_landing`：正文 vs 章纲卡，产出 P2 定位提示：
   - 卡内各拍未落地 / 落地不足；
   - 章末钩子被改写（钩子核心词在正文最后 300 字找不到对应）；
   - 新硬事实未登记（新工具 / 新期限 / 机器新能力）。
3. 只做确定性线索，宁可漏报也不大面积误报；最终由 C3 人工终审判定。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CARD_C3_VERSION = 1
_CARD_C3_DIR = "outlines/02_章纲卡"

# 单一来源阈值（调整只改这里）
BEAT_MISS_RATIO = 0.10
BEAT_LOW_RATIO = 0.18
BEAT_QUOTED_MIN_RATIO = 0.30
HOOK_TAIL_CHARS = 300
HOOK_MIN_TERM_COVERAGE = 0.50
MAX_NEW_FACT_ISSUES = 8

_ZH_RE = re.compile(r"[^\u4e00-\u9fff]")
_STOP_CHARS = set("的了把在是和与又就都也他她它我你您这那哪个着过地得之其便却而及或被将向从对给跟为以于吗呢吧啊")
_HOOK_ACTION_SPLIT = set("翻签说问递看走去来笑哭拿放站坐推拉听念写添用让叫骂逼抖骑甩接回摆搁抱扫揣捏指摊咬松抬送拎掀")

# 这些是「一场戏里必须真演出来」的强动作线索：卡里写了、正文里一个都没出现，按未落地提示。
_STRONG_SCENE_TERMS = (
    "骂", "训斥", "斥责", "吼", "打", "扇", "踹", "跪下", "押", "绑", "拷", "审",
    "摔", "撕", "砸", "抢", "夺", "砍", "杀",
)

# 受控的“新工具/新设备”线索词（不是所有名词，宁漏勿滥）
_TOOL_TERMS = (
    "圆珠笔", "钢笔", "铅笔", "签字笔", "中性笔", "手机", "电瓶车", "打印机", "复印机",
    "计算器", "电脑", "微信", "支付宝", "二维码", "扫码", "银行卡", "信用卡",
    "录音笔", "照相机", "监控", "摄像头",
)

_DEADLINE_TOKEN_RE = re.compile(r"[0-9零一二三四五六七八九十两半]+\s*(?:个)?(?:天|日|周|星期|个月|月|年)")
_DEADLINE_CUES = ("期限", "之内", "到期", "搬空", "截止", "倒计时", "最后", "等你", "给你", "之后没", "之后")
_MACHINE_EVENT_RE = re.compile(
    r"(?:机器|滚筒|设备)[^。！？!?\n]{0,40}?(?:掉出|吐出|弹出|顶开|伸出|打印|吐纸)"
)

SOURCE = "chapter_card_c3"


def card_c3_rel(chapter: int) -> str:
    return f"{_CARD_C3_DIR}/第{int(chapter):02d}章.c3.json"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.is_file() else ""


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return {}


def _clip(value: Any, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _norm_zh(value: Any) -> str:
    return _ZH_RE.sub("", str(value or ""))


def _sections(md: str) -> dict[str, str]:
    out: dict[str, str] = {}
    cur = ""
    buf: list[str] = []
    for line in str(md or "").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = m.group(1).strip()
            buf = []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def _pick_section(sections: dict[str, str], *keywords: str) -> str:
    for heading, body in sections.items():
        if any(k in heading for k in keywords):
            return body
    return ""


def _extract_beats(section: str) -> list[str]:
    beats: list[str] = []
    for line in str(section or "").splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^(?:\d+|[一二三四五六七八九十]+)\s*[.、)）]\s*(.+)$", s)
        if m:
            beats.append(m.group(1).strip())
            continue
        if s.startswith(("-", "*", "·")):
            beats.append(s.lstrip("-*· ").strip())
    if not beats and section.strip():
        beats = [section.strip()]
    return [b for b in beats if b][:3]


def extract_card_c3(card_md: str) -> dict[str, Any]:
    """从章纲卡 Markdown 确定性抽出 C3 结构。

    返回 {"beats": [最多3条], "hook": str, "resistance": str, "new_facts": [str]}。
    """
    text = str(card_md or "")
    sections = _sections(text)
    beats_body = _pick_section(sections, "本章必发生的", "本章必发生")
    beats = _extract_beats(beats_body)
    hook = _pick_section(sections, "章末钩子", "章末停点")
    if not hook:
        # 兼容旧卡：五、章末钩子 等任意含“章末钩子”的二级标题已在 _pick_section 覆盖
        hook = ""
    hook = _clip(hook, 200)

    resistance = ""
    for beat in beats:
        if re.search(r"阻力|判断失灵|代价|失去|暴露|被迫|失手|吃亏|两难|担责|责任", beat):
            resistance = beat
            break
    if not resistance:
        for raw in str(beats_body or "").splitlines():
            s = raw.strip()
            if s and re.search(r"阻力|判断失灵|代价|失去|暴露|被迫|失手|吃亏|两难|担责|责任", s):
                resistance = s
                break

    new_facts: list[str] = []
    for m in re.finditer(r"新增\s*[：:]\s*([^。\n；;)）]+)", text):
        item = m.group(1).strip(" ，,。；;")
        if item and item not in new_facts:
            new_facts.append(item)

    return {
        "beats": beats,
        "hook": hook,
        "resistance": resistance,
        "new_facts": new_facts,
    }


def write_card_c3(root: Path | str, chapter: int, card_md: str) -> dict[str, Any]:
    """写 sidecar 并读回校验（T3）。不覆盖章纲卡本身。"""
    root_path = Path(root)
    payload = {"chapter": int(chapter), "version": CARD_C3_VERSION, **extract_card_c3(card_md)}
    rel = card_c3_rel(chapter)
    path = root_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    back = _read(path)
    if back != text:
        raise RuntimeError(f"{rel} 写入后读回不一致")
    loaded = json.loads(back)
    if loaded != payload:
        raise RuntimeError(f"{rel} 读回内容与写入不一致")
    return {"ok": True, "path": rel, "created": True, "data": payload}


def ensure_card_c3_sidecar(root: Path | str, chapter: int) -> dict[str, Any]:
    """已有卡补产 sidecar；已有 sidecar 不覆盖。"""
    root_path = Path(root)
    rel = card_c3_rel(chapter)
    if (root_path / rel).is_file():
        data = _read_json(root_path / rel)
        if isinstance(data, dict) and data:
            return {"ok": True, "path": rel, "created": False, "data": data}
    card_rel = f"{_CARD_C3_DIR}/第{int(chapter):02d}章.md"
    card_md = _read(root_path / card_rel)
    if not card_md.strip():
        return {"ok": False, "path": rel, "created": False, "error": f"缺少章纲卡 {card_rel}"}
    return write_card_c3(root_path, chapter, card_md)


def load_card_c3(root: Path | str, chapter: int) -> dict[str, Any] | None:
    data = _read_json(Path(root) / card_c3_rel(chapter))
    return data if isinstance(data, dict) and data else None


def _json_text(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return str(value or "")


def collect_known_text(
    book_root: Any = None,
    card_c3: dict[str, Any] | None = None,
    prev_facts: Any = None,
    extra_known: Any = None,
) -> str:
    """汇总“已登记”口径文本：confirmed_facts + canon/items/clock/numbers/continuity + 卡面 + 前章硬事实。"""
    parts: list[str] = []
    if prev_facts:
        parts.extend(str(x) for x in prev_facts)
    if extra_known:
        parts.extend(str(x) for x in extra_known)
    if isinstance(card_c3, dict):
        parts.append(_json_text(card_c3.get("beats") or []))
        parts.append(str(card_c3.get("hook") or ""))
        parts.append(_json_text(card_c3.get("new_facts") or []))
    if book_root:
        root = Path(str(book_root))
        # confirmed_facts 全量条目
        doc = _read_json(root / "canon" / "confirmed_facts.json")
        chapters = doc.get("chapters") if isinstance(doc, dict) else None
        if isinstance(chapters, dict):
            for entry in chapters.values():
                if isinstance(entry, dict):
                    for item in entry.get("items") or []:
                        if isinstance(item, dict) and item.get("text"):
                            parts.append(str(item["text"]))
        parts.append(_read(root / "canon" / "items.json"))
        parts.append(_read(root / "canon" / "clock.md"))
        parts.append(_read(root / "canon" / "numbers.json"))
        parts.append(_read(root / "canon" / "chapter_continuity.json"))
        parts.append(_read(root / "canon" / "口径表.md"))
    return "\n".join(p for p in parts if p)


def _strip_source(beat: str) -> str:
    return re.sub(r"[（(][^）)]*来源[^）)]*[）)]", "", str(beat or "")).strip()


def _bigrams(text: str) -> set[str]:
    s = _norm_zh(text)
    return {s[i:i + 2] for i in range(len(s) - 1) if s[i:i + 2] and not (set(s[i:i + 2]) & _STOP_CHARS)}


def _gram_coverage(grams: set[str], norm_text: str) -> float:
    if not grams:
        return 1.0
    return sum(1 for g in grams if g in norm_text) / len(grams)


def _quoted_terms(beat: str) -> list[str]:
    out: list[str] = []
    for pat in (r"「([^」]{2,})」", r"『([^』]{2,})』", r"“([^”]{2,})”"):
        out.extend(re.findall(pat, str(beat or "")))
    return [x.strip() for x in out if x.strip()]


def _issue(*, kind: str, detail: str, quotes: list[str], hint: str, code: str) -> dict[str, Any]:
    return {
        "level": "P2",
        "kind": kind,
        "code": code,
        "detail": detail,
        "quotes": [q for q in quotes if q][:4],
        "hint": hint,
        "source": SOURCE,
    }


def _check_beats(text: str, beats: list[str], norm_text: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for idx, raw_beat in enumerate(beats, 1):
        beat = str(raw_beat or "").strip()
        if not beat:
            continue
        core = _strip_source(beat)
        core_norm = _norm_zh(core)
        grams = _bigrams(core)
        ratio = _gram_coverage(grams, norm_text)
        quoted = _quoted_terms(beat)
        hit_quoted = [q for q in quoted if _norm_zh(q) and _norm_zh(q) in norm_text]
        strong = [w for w in _STRONG_SCENE_TERMS if w in beat]
        missing_strong = [w for w in strong if w not in text]

        reasons: list[str] = []
        if strong and len(missing_strong) == len(strong):
            reasons.append("核心动作词未出现：" + "、".join(missing_strong[:4]))
        if ratio < BEAT_MISS_RATIO:
            reasons.append(f"核心词命中率 {ratio:.0%}")
        if quoted and not hit_quoted and ratio < BEAT_QUOTED_MIN_RATIO:
            reasons.append("卡内引号原词未出现：" + "、".join(quoted[:3]))

        if reasons:
            issues.append(_issue(
                kind=f"卡内第 {idx} 件事未落地",
                code="card_beat_missing",
                detail=("；".join(reasons) + "；卡原文：" + _clip(core, 140)),
                quotes=[_clip(core, 100)],
                hint="仅提示不阻断：请终审核对该拍是否被省略或换成了别的事。",
            ))
        elif ratio < BEAT_LOW_RATIO:
            issues.append(_issue(
                kind=f"卡内第 {idx} 件事落地不足",
                code="card_beat_low",
                detail=f"核心词命中率仅 {ratio:.0%}；卡原文：" + _clip(core, 140),
                quotes=[_clip(core, 100)],
                hint="仅提示不阻断：请终审确认该拍在正文里是否只被一句带过。",
            ))
    return issues


def _hook_terms(hook: str) -> list[str]:
    s = _norm_zh(hook)
    pat = re.compile("[" + re.escape("".join(_STOP_CHARS | _HOOK_ACTION_SPLIT)) + "]")
    return [x for x in pat.split(s) if len(x) >= 2]


def _check_hook(text: str, hook: str) -> list[dict[str, Any]]:
    hook = str(hook or "").strip()
    if not hook:
        return []
    tail = _norm_zh(str(text or "")[-HOOK_TAIL_CHARS:])
    hook_norm = _norm_zh(hook)
    if not hook_norm or hook_norm in tail:
        return []
    terms = _hook_terms(hook)
    if not terms:
        return []
    worst: list[str] = []
    for run in terms:
        grams = {run[i:i + 2] for i in range(len(run) - 1)}
        cov = _gram_coverage(grams, tail)
        if cov < HOOK_MIN_TERM_COVERAGE:
            worst.append(f"{run}（{cov:.0%}）")
    if not worst:
        return []
    return [_issue(
        kind="章末钩子被改写",
        code="card_hook_rewritten",
        detail="章末钩子的核心物件/动作在正文最后 300 字找不到对应：" + "、".join(worst[:4]) + "；卡内钩子：" + _clip(hook, 120),
        quotes=[_clip(hook, 100)],
        hint="仅提示不阻断：请终审确认正文结尾是否换成了另一件事或另一个落点。",
    )]


def _snippet(text: str, start: int, end: int, pad: int = 24) -> str:
    return _clip(text[max(0, start - pad): min(len(text), end + pad)], 100)


def _token_registered(token: str, known_text: str) -> bool:
    """token 是否已在已知口径里登记；排除“三天，不，六天”这类自我更正。"""
    if not token or not known_text:
        return False
    start = 0
    while True:
        i = known_text.find(token, start)
        if i < 0:
            return False
        after = known_text[i + len(token): i + len(token) + 4]
        if not re.match(r"^[，,]\s*不", after):
            return True
        start = i + len(token)


def _check_new_facts(text: str, known_text: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(label: str, token: str, snippet: str) -> None:
        key = f"{label}|{token}"
        if key in seen or len(issues) >= MAX_NEW_FACT_ISSUES:
            return
        seen.add(key)
        issues.append(_issue(
            kind="新硬事实未登记",
            code="card_new_fact",
            detail=(f"{label}「{token}」出现在正文，但已知口径（上一章 confirmed_facts、canon/items.json、"
                    f"canon/clock.md、canon/numbers.json、canon/chapter_continuity.json）与本章章纲卡均未登记；出处：{snippet}"),
            quotes=[snippet or token],
            hint="仅提示不阻断：如属本章新增硬事实，请在章纲卡「一、本章必发生的 3 件事」显式写「新增：…（来源：…）」；若不是，改回已有口径。",
        ))

    for term in _TOOL_TERMS:
        if term in text and term not in known_text:
            pos = text.find(term)
            add("新工具", term, _snippet(text, pos, pos + len(term)))

    seen_deadlines: set[str] = set()
    for m in _DEADLINE_TOKEN_RE.finditer(text):
        token = re.sub(r"\s+", "", m.group(0))
        if token in seen_deadlines or _token_registered(token, known_text):
            continue
        around = text[max(0, m.start() - 16): min(len(text), m.end() + 16)]
        if not any(c in around for c in _DEADLINE_CUES):
            continue
        # 自我更正（“三天，不，六天”）不算新期限
        after = text[m.end(): m.end() + 4]
        if re.match(r"^[，,]\s*不", after):
            continue
        seen_deadlines.add(token)
        add("新期限", token, _snippet(text, m.start(), m.end()))

    for m in _MACHINE_EVENT_RE.finditer(text):
        snippet = _snippet(text, m.start(), m.end(), pad=10)
        if _token_registered(m.group(0), known_text):
            continue
        add("新机器能力", _clip(m.group(0), 40), snippet)

    return issues


def check_card_landing(
    text: str,
    card_c3: dict[str, Any] | None,
    prev_facts: list[str] | None = None,
    *,
    extra_known: Any = None,
    book_root: Any = None,
    skip_new_facts: bool = False,
) -> list[dict[str, Any]]:
    """正文 vs 章纲卡 C3：返回 P2 issue 列表；纯提示，不改正文、不阻断。"""
    body = str(text or "")
    if not body.strip() or not isinstance(card_c3, dict):
        return []
    beats = [str(b) for b in (card_c3.get("beats") or []) if str(b).strip()]
    hook = str(card_c3.get("hook") or "")

    norm_body = _norm_zh(body)
    issues: list[dict[str, Any]] = []
    issues.extend(_check_beats(body, beats, norm_body))
    issues.extend(_check_hook(body, hook))
    if not skip_new_facts:
        known_text = collect_known_text(
            book_root=book_root, card_c3=card_c3, prev_facts=prev_facts, extra_known=extra_known,
        )
        issues.extend(_check_new_facts(body, known_text))
    return issues