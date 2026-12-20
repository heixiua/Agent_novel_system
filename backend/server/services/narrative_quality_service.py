# -*- coding: utf-8 -*-
"""阶段V：叙事结构机检（节拍落地 / 口头禅配额 / 在场人闭集 / 规则原词）。

V1 节拍落地：narration.json 的 voice / flip reasoning / cost / idle 是否落进正文。
V2 口头禅配额：canon/角色.md 的口头禅逐角色计数 + 全章 2–3 字高频词。
V3 在场人闭集：scene_plan.json 的 present ⊆ 角色表，conflict/turn/result/must_hit 不许出现称谓式他人。
V4 规则原词：卷纲「能力规则」的「」原词必须原样进正文（不许改写成「少一截 / 快一截」）。

阈值与词表只在本模块定义（单一来源）；gate_service.run_all 调用这里的函数，
P2 告警不阻断，P1 按函数注明。该模块不 import server.lib，纯函数便于单测。
"""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

# ============================================================ 通用


def _issue(level: str, kind: str, detail: str, hint: str = "") -> dict[str, Any]:
    return {"level": level, "kind": kind, "detail": detail, "hint": hint}


def _han_only(text: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fff]", str(text or "")))


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None


# ============================================================ V1 节拍落地
BEAT_LANDING_COVERAGE_MIN = 0.55
BEAT_LANDING_LCS_MIN = 8
# beat 类型 → 未落地时的级别（prompt 写「必落」的 voice/flip reasoning/cost 缺→P1；idle 尽量保留→P2）
BEAT_LANDING_LEVELS: dict[str, str] = {
    "voice": "P1",
    "reasoning_flip": "P1",
    "cost": "P1",
    "idle": "P2",
}
_BEAT_LANDING_LABELS = {
    "voice": "voice（活气槽，必写）",
    "reasoning_flip": "reasoning(flip=true)（推理翻层，必写）",
    "cost": "cost（代价，必写）",
    "idle": "idle（闲笔，尽量保留）",
}


def _norm_for_landing(text: str) -> str:
    """去标点/空白归一并小写：只留汉字、字母、数字。"""
    return "".join(ch.lower() for ch in str(text or "") if ch.isalnum())


def _beat_landing_score(beat_norm: str, body_norm: str, body_grams4: set[str]) -> tuple[float, int]:
    """返回 (4-gram 覆盖率, 最长公共子串字数)。"""
    if not beat_norm:
        return 1.0, 0
    if len(beat_norm) < 4:
        ok = beat_norm in body_norm
        return (1.0 if ok else 0.0), (len(beat_norm) if ok else 0)
    grams = [beat_norm[i:i + 4] for i in range(len(beat_norm) - 3)]
    hit = sum(1 for g in grams if g in body_grams4)
    cov = hit / len(grams)
    lcs = SequenceMatcher(None, beat_norm, body_norm, autojunk=False).find_longest_match(
        0, len(beat_norm), 0, len(body_norm)).size
    return round(cov, 3), int(lcs)


def run_beat_landing_check(text: str, narration_doc: Any) -> dict[str, Any]:
    """V1 节拍落地机检：narration.json 的 beats 必须落进正文（口语化改写可以，关键短语/意思要在）。

    落地判据：去标点后 beat 的 4-gram 覆盖率 ≥ 0.55，或与正文最长公共子串 ≥ 8 字。
    未落地级别：voice / reasoning(flip=true) / cost 缺 → P1；idle 缺 → P2。
    observation / transition / 非 flip reasoning 不查。
    """
    if not isinstance(narration_doc, dict):
        return {"ok": False, "error": "narration.json 不是对象", "result": [], "p1": 0, "p2": 0}
    scenes = narration_doc.get("scenes")
    if not isinstance(scenes, list):
        if isinstance(narration_doc.get("beats"), list):
            scenes = [{"scene_index": 1, "title": "全章", "beats": narration_doc.get("beats")}]
        else:
            return {"ok": True, "status": "unavailable", "note": "narration.json 没有 scenes/beats",
                    "result": [], "p1": 0, "p2": 0, "beats": []}

    body_norm = _norm_for_landing(text)
    if len(body_norm) < 4:
        return {"ok": True, "status": "unavailable", "note": "正文过短，节拍落地未检测",
                "result": [], "p1": 0, "p2": 0, "beats": []}
    body_grams4 = {body_norm[i:i + 4] for i in range(len(body_norm) - 3)}

    issues: list[dict[str, Any]] = []
    checked: list[dict[str, Any]] = []
    missed: list[dict[str, Any]] = []
    for si, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            continue
        idx = scene.get("scene_index") or si
        beats = scene.get("beats")
        if not isinstance(beats, list):
            continue
        for bi, beat in enumerate(beats, 1):
            if not isinstance(beat, dict):
                continue
            btype = str(beat.get("type") or "").strip().lower()
            flip = str(beat.get("flip")).strip().lower() in ("true", "1", "yes")
            if btype == "voice":
                kind_key = "voice"
            elif btype == "reasoning" and flip:
                kind_key = "reasoning_flip"
            elif btype == "cost":
                kind_key = "cost"
            elif btype == "idle":
                kind_key = "idle"
            else:
                continue
            btext = str(beat.get("text") or "").strip()
            bnorm = _norm_for_landing(btext)
            cov, lcs = _beat_landing_score(bnorm, body_norm, body_grams4)
            landed = (cov >= BEAT_LANDING_COVERAGE_MIN) or (lcs >= BEAT_LANDING_LCS_MIN)
            rec = {
                "scene": idx, "beat_index": bi, "type": btype, "beat_kind": kind_key,
                "coverage": cov, "lcs": lcs, "landed": landed,
                "excerpt": btext[:30],
            }
            checked.append(rec)
            if landed:
                continue
            missed.append(rec)
            level = BEAT_LANDING_LEVELS[kind_key]
            issues.append(_issue(
                level, f"节拍未落地·{_BEAT_LANDING_LABELS[kind_key]}",
                f"第{idx}场第{bi}条 [{_BEAT_LANDING_LABELS[kind_key]}] 未落进正文："
                f"4-gram 覆盖率 {cov:.2f}、最长公共子串 {lcs} 字（阈值 ≥0.55 或 ≥8 字）；"
                f"原文前30字：「{btext[:30]}」",
                "把这条 beat 的关键短语与意思写进本场正文（可口语化改写，不许整条省略）；"
                "voice 是主角活气槽，flip reasoning 是推理翻层，cost 是代价段，idle 是闲笔",
            ))
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {
        "ok": True,
        "status": "checked",
        "source": "text+narration.json",
        "checked": len(checked),
        "landed": len(checked) - len(missed),
        "missed": missed,
        "beats": checked,
        "thresholds": {"coverage_min": BEAT_LANDING_COVERAGE_MIN, "lcs_min": BEAT_LANDING_LCS_MIN},
        "result": issues,
        "p0": 0,
        "p1": p1,
        "p2": p2,
    }


# ============================================================ V2 口头禅配额 + 2–3 字词复读
CATCHPHRASE_MAX_PER_CHAPTER = 2      # 口头禅：逐角色计数 >2 → P2（prompt 要求全章至多 1 次）
SELF_REF_MAX_PER_CHAPTER_V2 = 3      # 自称：计数 >3 → P2（prompt 要求同章 ≤3 次）
VOICE_DEFAULT_SELF_REFS_V2 = frozenset({"我", "你", "您", "他", "她", "它", "我们", "咱们", "自己"})
REPEAT_WORD_LEN_MIN = 2
REPEAT_WORD_LEN_MAX = 3
REPEAT_WORD_MIN_COUNT = 8
REPEAT_WORD_TOP_N = 5
# 停用字（虚词/代词/助词/介词/连词/量词/方位词）：2–3 字串里含任一个即不算“实词复读”
REPEAT_STOP_CHARS = frozenset(
    "的了是在有和就不人都一我你他她它们这那也又还只把被着过到说上下来去要会能可没为以之"
    "其与及或但而于等很太更最里外中前后时个只哪什怎吗呢吧啊呀哦嗯嘛啦喂咱您每各某该此"
)
# 停用词（不含停用字但仍是虚词/泛称的高频组合）
REPEAT_STOP_WORDS = frozenset({
    "自己", "什么", "怎么", "知道", "觉得", "时候", "东西", "事情", "现在", "已经",
    "如果", "因为", "所以", "但是", "可是", "然后", "起来", "出来", "出去", "进来",
    "回来", "下来", "一下", "一声", "一眼", "一阵", "一点", "一会", "两个", "三个",
    "几个", "大家", "别人", "对方", "众人", "他们", "她们", "我们", "你们", "咱们",
    "男人", "女人", "孩子", "老头", "老太", "没人", "有人", "那人", "这人",
})

_MARK_CATCH_RE = re.compile(r"口头禅\s*[「『“\"]([^」』”\"]{1,12})[」』”\"]")
_MARK_SELF_RE = re.compile(r"自称\s*[「『“\"]([^」』”\"]{1,8})[」』”\"]")


def _parse_voice_marks(name: str, voice: str) -> dict[str, str]:
    cm = _MARK_CATCH_RE.search(str(voice or ""))
    sm = _MARK_SELF_RE.search(str(voice or ""))
    return {
        "name": name,
        "catchphrase": cm.group(1).strip() if cm else "",
        "self_ref": sm.group(1).strip() if sm else "",
    }


def load_character_marks(book_dir: Path | str) -> list[dict[str, str]]:
    """从 canon/角色.md 读各角色口头禅/自称（缺文件时回退 canon/characters.json）。"""
    root = Path(book_dir)
    rows: list[dict[str, str]] = []
    md = root / "canon" / "角色.md"
    if md.is_file():
        text = md.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
        parts = re.split(r"(?m)^##\s+", text)
        for sec in parts[1:]:
            lines = sec.splitlines()
            name = lines[0].strip() if lines else ""
            if not name:
                continue
            body = "\n".join(lines[1:])
            rows.append(_parse_voice_marks(name, body))
    if not rows:
        data = _load_json(root / "canon" / "characters.json")
        items = data.get("characters") if isinstance(data, dict) else data
        if isinstance(items, list):
            for row in items:
                if not isinstance(row, dict):
                    continue
                name = str(row.get("name") or row.get("id") or "").strip()
                if name:
                    rows.append(_parse_voice_marks(name, str(row.get("voice") or "")))
    return rows


def character_names_for_plan(book_dir: Path | str | None) -> list[str]:
    """角色表实名（canon/角色.md 标题 + canon/characters.json 的 name/id），给 V3 present 闭集用。"""
    if not book_dir:
        return []
    root = Path(book_dir)
    names: list[str] = [m["name"] for m in load_character_marks(root) if m.get("name")]
    data = _load_json(root / "canon" / "characters.json")
    items = data.get("characters") if isinstance(data, dict) else data
    if isinstance(items, list):
        for row in items:
            if not isinstance(row, dict):
                continue
            for k in ("name", "id"):
                v = str(row.get(k) or "").strip()
                if v and v not in names:
                    names.append(v)
    return names


def _known_proper_names(root: Path, marks: list[dict[str, str]]) -> list[str]:
    """专名（角色名/别名）——只用来从 2–3 字词复读里排除人名，不当停用词。"""
    names: list[str] = [m["name"] for m in marks if m.get("name")]
    data = _load_json(root / "canon" / "characters.json")
    items = data.get("characters") if isinstance(data, dict) else data
    if isinstance(items, list):
        for row in items:
            if not isinstance(row, dict):
                continue
            for k in ("name", "id", "alias"):
                v = str(row.get(k) or "").strip()
                if v and v not in ("无",) and v not in names:
                    names.append(v)
    return names


def find_repeated_words(text: str, exclude_names: list[str] | None = None) -> dict[str, Any]:
    """全章 2–3 字连续词（去标点）出现 ≥8 次，排除停用字/停用词/专名 → top5。

    返回 {"top": [{word,count}], "candidates": [...], "char_top": [...]}：
    - `top` 只含 ≥8 次的前 5（喂告警）；`candidates` 保留 ≥3 次的 2–3 字词（诊断用）；
    - `char_top` 是 1 字高频词（鞋/门 之类）只进 metrics，不告警。
    """
    norm = _han_only(text)
    names = [str(n).strip() for n in (exclude_names or []) if str(n or "").strip()]
    counts: dict[str, int] = {}
    for n in range(REPEAT_WORD_LEN_MAX, REPEAT_WORD_LEN_MIN - 1, -1):
        for i in range(len(norm) - n + 1):
            w = norm[i:i + n]
            if any(c in REPEAT_STOP_CHARS for c in w):
                continue
            if w in REPEAT_STOP_WORDS:
                continue
            if any(w in nm or nm in w for nm in names):
                continue
            counts[w] = counts.get(w, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    accepted: list[tuple[str, int]] = []
    for w, c in ranked:
        if c < 3:
            break
        if any(w in aw and ac >= c and len(aw) > len(w) for aw, ac in accepted):
            continue
        accepted.append((w, c))
    top = [{"word": w, "count": c} for w, c in accepted if c >= REPEAT_WORD_MIN_COUNT][:REPEAT_WORD_TOP_N]
    char_counts: dict[str, int] = {}
    for ch in norm:
        if ch in REPEAT_STOP_CHARS:
            continue
        if any(ch in nm for nm in names):
            continue
        char_counts[ch] = char_counts.get(ch, 0) + 1
    char_top = [{"word": w, "count": c} for w, c in
                sorted(char_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]]
    return {"top": top, "candidates": [{"word": w, "count": c} for w, c in accepted[:10]],
            "char_top": char_top,
            "thresholds": {"len": [REPEAT_WORD_LEN_MIN, REPEAT_WORD_LEN_MAX],
                           "min_count": REPEAT_WORD_MIN_COUNT, "top_n": REPEAT_WORD_TOP_N}}


def run_catchphrase_quota_check(text: str, book_dir: Path | str | None = None) -> dict[str, Any]:
    """V2 机检（P2）：口头禅逐角色超配额 + 2–3 字词复读。

    - 从 canon/角色.md 读各角色 口头禅/自称：口头禅计数 >2 → P2「口头禅超配额」；
      自称（非通用第一人称）计数 >3 → P2「自称超配额」（与 gate_service 旧自称检查同阈值 3）；
    - 全章 2–3 字连续词出现 ≥8 次（停用字/停用词/专名已排除）→ P2「2-3字词复读」top5。
    """
    body = str(text or "")
    if not body.strip():
        return {"ok": True, "status": "unavailable", "note": "正文为空，口头禅配额未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0, "metrics": {}}
    root = Path(book_dir) if book_dir else None
    marks = load_character_marks(root) if root is not None else []
    issues: list[dict[str, Any]] = []
    catch_counts: dict[str, int] = {}
    self_counts: dict[str, int] = {}
    for row in marks:
        name = row["name"]
        cp = row.get("catchphrase") or ""
        if cp:
            c = body.count(cp)
            catch_counts[f"{name}·{cp}"] = c
            if c > CATCHPHRASE_MAX_PER_CHAPTER:
                issues.append(_issue(
                    "P2", "声纹·口头禅超配额",
                    f"「{name}」的口头禅「{cp}」全章用了 {c} 次，超过上限 {CATCHPHRASE_MAX_PER_CHAPTER} 次"
                    f"（prompt 要求全章至多 1 次）；口头禅不是每句都能用的词，情绪真到才用一次",
                    "删到最多 1 次：其余改成普通口语或动作；不要把口头禅当句首固定件",
                ))
        sr = row.get("self_ref") or ""
        if sr and sr not in VOICE_DEFAULT_SELF_REFS_V2:
            c = body.count(sr)
            self_counts[f"{name}·{sr}"] = c
            if c > SELF_REF_MAX_PER_CHAPTER_V2:
                issues.append(_issue(
                    "P2", "声纹·自称超配额",
                    f"「{name}」的自称「{sr}」全章出现 {c} 次，超过上限 {SELF_REF_MAX_PER_CHAPTER_V2} 次",
                    "减少自称复读：省主语、用姓名/身份替换，别让自称变成句首固定件",
                ))
    names = _known_proper_names(root, marks) if root is not None else []
    rep = find_repeated_words(body, names)
    if rep["top"]:
        detail = "、".join(f"「{w['word']}」×{w['count']}" for w in rep["top"])
        issues.append(_issue(
            "P2", "声纹·2-3字词复读",
            f"正文 2–3 字连续词复读 ≥{REPEAT_WORD_MIN_COUNT} 次（已排除停用字/虚词/专名）：{detail}",
            "同一个人/物别每段都点名：用代词「它/那东西/他」替换，或分到不同场面再出现",
        ))
    return {
        "ok": True,
        "status": "checked",
        "source": "text+canon/角色.md",
        "catchphrase_counts": catch_counts,
        "self_ref_counts": self_counts,
        "repeat_words": rep["top"],
        "repeat_word_candidates": rep["candidates"],
        "char_repeat_top": rep["char_top"],
        "characters_checked": [m["name"] for m in marks],
        "thresholds": {"catchphrase_max": CATCHPHRASE_MAX_PER_CHAPTER,
                       "self_ref_max": SELF_REF_MAX_PER_CHAPTER_V2,
                       "repeat_min_count": REPEAT_WORD_MIN_COUNT},
        "result": issues,
        "p0": 0,
        "p1": 0,
        "p2": len(issues),
    }


# ============================================================ V3 场景计划在场人闭集
PLAN_PRESENT_FIELDS = ("conflict", "turn", "result", "must_hit")
PLAN_ABSENT_ROLE_WORDS = (
    "住户", "邻居", "陌生人", "路人", "那人", "有人", "对方", "男人", "女人", "老人",
    "小孩", "汉子", "姑娘", "小伙", "店员", "老板", "保安", "门卫",
)


def run_plan_presence_check(plan_doc: Any, known_names: list[str] | None = None,
                            chapter: int = 1) -> dict[str, Any]:
    """V3 机检：plan 在场人闭集 + 称谓式他人。

    - present 为空或不在角色表 → P1（`在场人·present不在角色表` / `在场人·present缺失`）；
    - conflict/turn/result/must_hit 命中称谓词表（住户/邻居/那人/有人/对方…）→ P2「不在场的人」。
    known_names 为空/None 时只做称谓扫描，不判 present 合法性（不误报）。
    """
    if not isinstance(plan_doc, dict):
        return {"ok": False, "error": "scene_plan 不是 JSON 对象", "result": [], "p0": 0, "p1": 0, "p2": 0}
    scenes = plan_doc.get("scenes")
    if not isinstance(scenes, list):
        return {"ok": True, "status": "unavailable", "note": "scene_plan 没有 scenes",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    known = [str(n).strip() for n in (known_names or []) if str(n or "").strip()]
    known_set = set(known)
    issues: list[dict[str, Any]] = []
    hits_total: list[dict[str, Any]] = []
    for si, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            continue
        sid = str(scene.get("id") or f"s{si}")
        present = scene.get("present")
        present = [str(x).strip() for x in present if str(x).strip()] if isinstance(present, list) else []
        if known:
            if not present:
                issues.append(_issue(
                    "P1", "在场人·present缺失",
                    f"第{si}场（{sid}）present 为空：每场必须写清在场实名（pov 必须在场）",
                    "在 scene_plan 的 present 里列出本场在场角色实名（只能从角色表选）",
                ))
            else:
                bad = [n for n in present if n not in known_set]
                if bad:
                    issues.append(_issue(
                        "P1", "在场人·present不在角色表",
                        f"第{si}场（{sid}）present 不在角色表：{'、'.join(bad)}",
                        "present 只能从角色表选；需要的人先进角色表，不要写称谓式他人",
                    ))
        for field in PLAN_PRESENT_FIELDS:
            raw = scene.get(field)
            if isinstance(raw, list):
                seg = "；".join(str(x) for x in raw if str(x).strip())
            else:
                seg = str(raw or "")
            if not seg:
                continue
            hits = [w for w in PLAN_ABSENT_ROLE_WORDS if w in seg]
            if not hits:
                continue
            first = hits[0]
            pos = seg.find(first)
            excerpt = seg[max(0, pos - 12): pos + 22]
            hits_total.append({"scene": sid, "field": field, "words": hits, "excerpt": excerpt})
            issues.append(_issue(
                "P2", "在场人·不在场的人",
                f"第{si}场（{sid}）{field} 出现称谓式他人「{'、'.join(hits)}」：…{excerpt}…；"
                f"本场 present 只有 {'、'.join(present) or '（空）'}，冲突/转折/结果/必须发生只许写 present 里的实名",
                "把称谓换成 present 里的具体人名；若是新人物，先把他放进 present 且来自角色表；"
                "不许用「住户/邻居/那人/有人」这类不出场的第三人推动冲突",
            ))
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {
        "ok": True,
        "status": "checked",
        "source": "scene_plan.json",
        "scene_count": len(scenes),
        "hits": hits_total,
        "result": issues,
        "p0": 0,
        "p1": p1,
        "p2": p2,
    }


# ============================================================ V4 规则原词受管
_RULE_BRACKET_RE = re.compile(r"「([^」]{1,12})」")
# 旧卷纲（阶段U 及以前）没写「能力规则：」，回退到卷纲/章纲卡“规则行”里出现的规则原词
_RULE_CANONICAL_FALLBACK = ("三遍", "剥落", "加速")
# 检查内写死的“改写词”表（不进通用词表）：把规则原词改写成近义词/比喻 → 识别出来写进 detail
RULE_TERM_PARAPHRASES: dict[str, tuple[str, ...]] = {
    "剥落": ("少一截", "快一截", "少一点", "快一点", "掉一截", "掉一点", "褪一截", "淡一截", "褪去"),
    "加速": ("快一截", "快一点", "快几分", "更快", "快些"),
    "三遍": ("三回", "三次"),
    "匀速剥落": ("少一截", "匀速地掉", "慢慢掉", "均匀地掉"),
    "剥落加速": ("快一截", "加速掉", "掉得更快"),
}


def _bracket_terms(segment: str, min_len: int = 2, max_len: int = 8) -> list[str]:
    out: list[str] = []
    for m in _RULE_BRACKET_RE.finditer(segment or ""):
        t = m.group(1).strip()
        if min_len <= len(t) <= max_len and t not in out:
            out.append(t)
    return out


def extract_rule_terms(volume_md: str, chapter_card_md: str = "") -> dict[str, Any]:
    """从卷纲「能力规则」段抽「」原词；旧卷纲没有该段时回退规则行 + 规则原词词表。

    返回 {"terms": [...], "source": "ability_block"|"rule_brackets"|"fallback_lexicon"|""}。
    """
    vol_lines = (volume_md or "").replace("\r\n", "\n").splitlines()
    card_lines = (chapter_card_md or "").replace("\r\n", "\n").splitlines()
    terms: list[str] = []
    source = ""
    # 1) 「能力规则」段（新 prompt 要求：行首「能力规则：」单独一行；也兼容 ### 能力规则 标题块）
    #    行首式只取「能力规则」到本句第一个「。」为止的「」原词（防把同段的反问句/例子词当规则原词）。
    ability_chunks: list[str] = []
    i = 0
    while i < len(vol_lines):
        line = vol_lines[i]
        if "能力规则" in line and not line.lstrip().startswith("#"):
            idx = line.find("能力规则")
            tail = line[idx:]
            if "：" in tail[:12] or ":" in tail[:12]:
                cut = tail.find("。")
                ability_chunks.append(tail if cut < 0 else tail[:cut + 1])
            else:
                seg = [line]
                j = i + 1
                while j < len(vol_lines) and vol_lines[j].strip() and not vol_lines[j].lstrip().startswith(("#", "**", "|")):
                    seg.append(vol_lines[j])
                    j += 1
                ability_chunks.append("\n".join(seg))
        i += 1
    for seg in ability_chunks:
        for t in _bracket_terms(seg):
            if t not in terms:
                terms.append(t)
    if terms:
        source = "ability_block"
    # 只认“规则声明行”：能力规则 / 硬规则 / 可公开信息 / 放行规则 / 规则不扣 / 规则：
    # 不认泛含“规则/代价/能力”的叙述行（否则会把禁语「反正」「罢了」当原词）。
    _RULE_DECL_MARKERS = ("能力规则", "硬规则", "可公开信息", "放行规则", "规则不扣", "规则：", "规则:")

    def _is_rule_decl(line: str) -> bool:
        return any(k in line for k in _RULE_DECL_MARKERS)

    # 2) 卷纲规则声明行的「」词
    if not terms:
        seg = "\n".join(l for l in vol_lines if _is_rule_decl(l))
        terms = _bracket_terms(seg)
        if terms:
            source = "rule_brackets"
    # 3) 章纲卡规则声明行的「」词（「放行规则：…」「硬规则…」）
    if not terms:
        seg = "\n".join(l for l in card_lines if _is_rule_decl(l))
        terms = _bracket_terms(seg)
        if terms:
            source = "rule_brackets"
    # 4) 旧卷纲回退词表：卷纲/章纲卡规则声明行里出现了哪些规则原词
    if not terms:
        rule_text = "\n".join(l for l in (vol_lines + card_lines) if _is_rule_decl(l))
        found = [t for t in _RULE_CANONICAL_FALLBACK if t in rule_text]
        if found:
            terms = sorted(found, key=lambda t: rule_text.find(t))
            source = "fallback_lexicon"
    return {"terms": terms, "source": source}


def run_rule_terms_check(text: str, book_dir: Path | str, chapter: int = 1) -> dict[str, Any]:
    """V4 机检（P2）：卷纲「能力规则」原词必须原样进正文（一个原词正文 0 次 → P2）。

    同时报告章纲卡出现次数与正文里的改写词命中（如「少一截/快一截」）。
    """
    root = Path(book_dir)
    vol_dir = root / "outlines" / "01_大纲与规划"
    vol_path = vol_dir / "卷纲_第1卷.md"
    if not vol_path.is_file():
        cands = sorted(vol_dir.glob("卷纲_*.md")) if vol_dir.is_dir() else []
        vol_path = cands[0] if cands else None
    if vol_path is None or not vol_path.is_file():
        return {"ok": True, "status": "unavailable", "note": "未找到卷纲，规则原词未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    volume_md = vol_path.read_text(encoding="utf-8-sig", errors="replace")
    card_path = root / "outlines" / "02_章纲卡" / f"第{int(chapter):02d}章.md"
    card_md = card_path.read_text(encoding="utf-8-sig", errors="replace") if card_path.is_file() else ""
    ex = extract_rule_terms(volume_md, card_md)
    terms: list[str] = ex["terms"]
    if not terms:
        return {"ok": True, "status": "unavailable",
                "note": "卷纲没有可提取的规则原词（能力规则「」或规则行）",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    body = str(text or "")
    # 章纲卡「二、必须扣留（信息边界）」段里带扣留语义的行（“本章不许出现/不放/一个字不写/才应验”），
    # 写在这些行里的规则原词是本章特意扣留（后面章才放）的，不算“没进正文”——跳过，只在 stats 里记 withheld。
    # 注意：「放行规则：…」行即便在 §二 下也不算扣留（仍是本章必须给读者的规则）。
    withhold_seg = ""
    _m = re.search(r"^##\s*二、必须扣留[^\n]*\n(.*?)(?=^##\s|\Z)", card_md, re.M | re.S)
    if _m:
        withhold_seg = _m.group(1)
    _WITHHOLD_HINTS = ("不许", "不放", "不写", "不出现", "不答", "不提", "一个字不", "才应验", "才放",
                       "只能到", "本章不", "不得出现", "不出场", "一概不", "扣留")
    _RELEASE_HINTS = ("放行", "必须公开", "可公开", "公开规则", "必须给")
    withhold_lines = [
        ln for ln in withhold_seg.splitlines()
        if any(h in ln for h in _WITHHOLD_HINTS) and not any(r in ln for r in _RELEASE_HINTS)
    ]
    issues: list[dict[str, Any]] = []
    stats: dict[str, dict[str, Any]] = {}
    for term in dict.fromkeys(terms):
        in_text = body.count(term)
        in_card = card_md.count(term)
        withheld = any(term in ln for ln in withhold_lines)
        paraphrases = [w for w in RULE_TERM_PARAPHRASES.get(term, ()) if w in body]
        stats[term] = {"text": in_text, "card": in_card, "paraphrases": paraphrases,
                       "withheld_in_card": withheld}
        if withheld:
            continue
        if in_text == 0:
            extra = f"；正文改写成了「{'」「'.join(paraphrases)}」" if paraphrases else ""
            issues.append(_issue(
                "P2", "规则·原词没进正文",
                f"规则原词「{term}」正文出现 0 次（章纲卡 {in_card} 次）{extra}；"
                "规则原词必须原样进正文，不许改写成近义词或比喻",
                f"让角色台词/叙述原样说出「{term}」；卷纲能力规则的原词不许改写成『少一截/快一截』之类",
            ))
    if all(s.get("withheld_in_card") for s in stats.values()):
        return {"ok": True, "status": "unavailable",
                "note": "卷纲能力规则原词全部被本章章纲卡列为必须扣留，规则原词未检测",
                "result": [], "terms": list(stats.keys()), "term_stats": stats,
                "p0": 0, "p1": 0, "p2": 0}
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {
        "ok": True,
        "status": "checked",
        "source": f"volume+card({ex['source']})",
        "terms": terms,
        "term_stats": stats,
        "result": issues,
        "p0": 0,
        "p1": p1,
        "p2": p2,
    }


# ============================================================ 题材（V6 现代词门禁开关）
MODERN_GENRE_MARKERS = ("都市", "现代", "异能", "系统")


def book_genre(book_dir: Path | str | None) -> str:
    """从 outlines/00_元数据/book.json 读题材；读不到返回空串。"""
    if not book_dir:
        return ""
    p = Path(book_dir) / "outlines" / "00_元数据" / "book.json"
    data = _load_json(p) if p.is_file() else None
    if isinstance(data, dict):
        return str(data.get("genre") or "").strip()
    return ""


def is_modern_genre(genre: str) -> bool:
    """判断题材名是否属于现代题材。"""
    g = str(genre or "")
    return any(m in g for m in MODERN_GENRE_MARKERS)


# ============================================================ AG 对白落地（P1 打回）
DIALOGUE_LANDING_RATE_MIN = 0.7        # events.line 落地率下限（< 0.7 → P1）
DIALOGUE_LANDING_FLOOR_FALLBACK = 900  # 读不到 QUANT 时的兜底；正常取 style_library.QUANT["dialogue_han_lo"]
_DIALOGUE_QUOTE_RE = re.compile(r"[“「]([^”」]*)[”」]")  # 与 scene_sim_service._dialogue_hanzi 同口径


def _dialogue_floor_default() -> int:
    """对白汉字下限的单一来源：style_library.QUANT["dialogue_han_lo"]（=900），取不到才用兜底。"""
    try:
        from server.prompting.style_library import QUANT
        return int(QUANT.get("dialogue_han_lo", DIALOGUE_LANDING_FLOOR_FALLBACK))
    except Exception:  # noqa: BLE001
        return DIALOGUE_LANDING_FLOOR_FALLBACK


def _dialogue_hanzi(text: str) -> int:
    """只数中文引号“”/「」内的汉字（与 scene_sim_service._ensure_dialogue_floor 同口径）。"""
    total = 0
    for m in _DIALOGUE_QUOTE_RE.finditer(str(text or "")):
        total += len(re.findall(r"[\u4e00-\u9fff]", m.group(1)))
    return total


def _extract_event_lines(events_doc: Any) -> list[dict[str, Any]]:
    """从 events.json 抽每条 events[].line（跳过空 line），返回 [{scene, event, actor, line}]。"""
    if isinstance(events_doc, dict):
        scenes = events_doc.get("scenes")
        if not isinstance(scenes, list):
            ev = events_doc.get("events")
            scenes = [{"events": ev}] if isinstance(ev, list) else []
    elif isinstance(events_doc, list):
        scenes = events_doc
    else:
        scenes = []
    rows: list[dict[str, Any]] = []
    for si, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            continue
        events = scene.get("events")
        if not isinstance(events, list):
            continue
        for ei, ev in enumerate(events, 1):
            if not isinstance(ev, dict):
                continue
            line = str(ev.get("line") or "").strip()
            if not line:
                continue
            rows.append({
                "scene": si, "event": ei,
                "actor": str(ev.get("actor") or "").strip(), "line": line,
            })
    return rows


def check_dialogue_landing(text: str, events_doc: Any, floor: int | None = None) -> dict[str, Any]:
    """AG 对白落地机检（P1）：events 每条 line 须以对白落进正文，且对白汉字不低于下限。

    - 对白汉字：只数中文引号内汉字（同 scene_sim_service._ensure_dialogue_floor）；
      floor 默认取 style_library.QUANT["dialogue_han_lo"]（900），不在本模块另写数字。
    - 落地判定：复用 V1 `_beat_landing_score`（去标点归一后 4-gram 覆盖率 ≥0.55 或 LCS ≥8 字）。
    - 判据：对白汉字 < floor 或 events.line 落地率 < 0.7 → P1「对白未落地」，detail 列实际对白字数/下限、
      落地条数/总数、未落地前 3 条 line 原文。
    - events 没有 line → status=unavailable（跳过，不误报）。
    """
    body = str(text or "")
    limit = _dialogue_floor_default() if floor is None else int(floor)
    if not isinstance(events_doc, (dict, list)):
        return {"ok": True, "status": "unavailable", "note": "events.json 不是对象/数组，对白落地未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    event_lines = _extract_event_lines(events_doc)
    if not event_lines:
        return {"ok": True, "status": "unavailable", "note": "本事件日志没有 line（无角色台词），对白落地未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0,
                "thresholds": {"floor": limit, "landing_rate_min": DIALOGUE_LANDING_RATE_MIN}}

    body_norm = _norm_for_landing(body)
    body_grams4 = {body_norm[i:i + 4] for i in range(len(body_norm) - 3)}
    checked: list[dict[str, Any]] = []
    unlanded: list[dict[str, Any]] = []
    for row in event_lines:
        lnorm = _norm_for_landing(row["line"])
        cov, lcs = _beat_landing_score(lnorm, body_norm, body_grams4)
        landed = (cov >= BEAT_LANDING_COVERAGE_MIN) or (lcs >= BEAT_LANDING_LCS_MIN)
        rec = dict(row)
        rec.update({"coverage": cov, "lcs": lcs, "landed": landed})
        checked.append(rec)
        if not landed:
            unlanded.append(rec)

    total = len(checked)
    landed_n = total - len(unlanded)
    rate = round(landed_n / total, 3) if total else 1.0
    dlg_han = _dialogue_hanzi(body)
    total_han = len(_han_only(body))
    ratio = round(dlg_han / total_han * 100, 1) if total_han else 0.0
    floor_short = dlg_han < limit
    land_short = rate < DIALOGUE_LANDING_RATE_MIN

    issues: list[dict[str, Any]] = []
    if floor_short or land_short:
        parts: list[str] = []
        if floor_short:
            parts.append(f"对白汉字 {dlg_han} < 下限 {limit}（差 {limit - dlg_han} 字；对白占全章 {ratio}%）")
        if land_short:
            parts.append(f"events.line 落地率 {landed_n}/{total}={rate:.2f} < {DIALOGUE_LANDING_RATE_MIN}")
        head = "；".join(parts)
        if unlanded:
            shown = "；".join(
                f"第{u['scene']}场第{u['event']}条{u['actor']}「{u['line']}」" for u in unlanded[:3])
            tail = f"；未落地前 {min(3, len(unlanded))} 条 line 原文：{shown}"
        else:
            tail = "；未落地 0 条"
        issues.append(_issue(
            "P1", "对白未落地",
            head + f"；落地 {landed_n}/{total} 条" + tail,
            "把 events 里未落地的 line 以人物对白写回正文（可口语化改写，关键短语与意思要在，不许改成叙述或整条省略）；"
            "对白不足时用角色对话推进冲突，不要靠加叙述凑字",
        ))
    return {
        "ok": True,
        "status": "checked",
        "source": "text+drafts/scene_第NN章_events.json",
        "dialogue_han": dlg_han,
        "floor": limit,
        "dialogue_shortfall": max(0, limit - dlg_han),
        "dialogue_ratio": ratio,
        "line_total": total,
        "line_landed": landed_n,
        "landing_rate": rate,
        "unlanded": unlanded,
        "lines": checked,
        "thresholds": {"floor": limit, "landing_rate_min": DIALOGUE_LANDING_RATE_MIN,
                       "coverage_min": BEAT_LANDING_COVERAGE_MIN, "lcs_min": BEAT_LANDING_LCS_MIN},
        "result": issues,
        "p0": 0,
        "p1": len(issues),
        "p2": 0,
    }