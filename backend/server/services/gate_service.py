"""机检闸门服务：包装 engine/gates 里现成的判据（不重写判据逻辑）。

引擎已有能力（T6 已查证）：
- gates/style_guard.py   guard(before, after) → 文风指纹是否走样
- gates/positive_check.py check(text, task, book_dir) → 4 条正判据
- word_range_guard.py     find_drift(text, wr) → 数字区间漂移

本模块只做「调用 + 归一化 + 落库」，判据阈值改 engine 里的常量即可。
"""
from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path
from typing import Any

from lib.config import settings

_WHITESPACE_RE = re.compile(r"\s+")

_engine = str(settings.engine_path)
if _engine not in sys.path:
    sys.path.insert(0, _engine)


def _load(mod_path: str):
    """按 engine 内的相对路径加载模块（gates.style_guard → engine/gates/style_guard.py）。"""
    try:
        return importlib.import_module(mod_path)
    except Exception as e:
        return {"__error__": f"加载 {mod_path} 失败：{e}"}


def run_positive_check(text: str, task: str, book_dir: Path) -> dict[str, Any]:
    """4 条正判据（段落变异系数/章末钩子/爽点落地/前300字三要素）。

    注意：engine 的 check() 内部有 bug（把 str 当数字除），所以这里单独兜底，
    不让一个判据的问题把整个机检搞成不可用。
    """
    m = _load("gates.positive_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        r = m.check(text, task, Path(book_dir))
        return {"ok": True, "result": r if isinstance(r, list) else [r]}
    except TypeError as e:
        # 已知：段落变异系数分支 statistics.pstdev 在样本不足/类型异常时炸
        # 退化为只跑"章末钩子"判据（该分支不依赖 CV 计算）
        try:
            issues = _positive_check_fallback(text, task)
            return {"ok": True, "result": issues, "degraded": f"正判据降级（engine 报 {e}）"}
        except Exception as e2:
            return {"ok": False, "error": f"positive_check 执行失败：{e2}"}
    except Exception as e:
        return {"ok": False, "error": f"positive_check 执行失败：{e}"}


def _positive_check_fallback(text: str, task: str) -> list[dict]:
    """降级版：只做不依赖统计的判据（章末钩子 / 空正文 / 爽点关键词）。"""
    import re

    issues: list[dict] = []
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paras:
        return [{"level": "P1", "kind": "空正文", "detail": "无段落"}]

    SUMMARIZE_END = ["总之", "由此可见", "总而言之", "他知道", "她知道", "原来这一切", "这就是"]
    last = paras[-1]
    if any(s in last[-30:] for s in SUMMARIZE_END):
        issues.append(
            {
                "level": "P1",
                "kind": "章末像总结",
                "detail": last[-40:],
                "hint": "钩子卡在冲突/悬念点，三行内断章，不要总结收尾",
            }
        )
    last_sent = re.split(r"[。！？]", last)[-2:]
    if last_sent and max((len(s) for s in last_sent), default=0) > 60:
        issues.append(
            {"level": "P2", "kind": "末句太长", "detail": f"{max(len(s) for s in last_sent)}字", "hint": "钩子句宜短，砸下来"}
        )

    m = re.search(r"具体内容[:：]\s*(.+)", task or "")
    if m:
        detail = m.group(1).strip()
        kws = [k for k in re.findall(r"[\u4e00-\u9fff]{2,4}", detail) if k not in ("本章", "具体内容")]
        hits = sum(1 for k in kws[:6] if k in text)
        if kws[:6] and hits == 0:
            issues.append(
                {
                    "level": "P1",
                    "kind": "爽点未落地（疑似）",
                    "detail": f"任务卡关键词{kws[:6]}正文0命中",
                    "hint": "机器只做关键词粗判；人工确认爽点场景真的写出来了吗",
                }
            )
    return issues


def run_style_guard(before: str, after: str) -> dict[str, Any]:
    """文风指纹是否走样（before=基准样本, after=待检稿）。"""
    m = _load("gates.style_guard")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        r = m.guard(before, after)
        return {"ok": True, "result": r}
    except Exception as e:
        return {"ok": False, "error": f"style_guard 执行失败：{e}"}


def run_word_range(text: str, book_slug: str) -> dict[str, Any]:
    """数字区间漂移（把 5–10 年 写成 6–11 年这类）。"""
    m = _load("word_range_guard")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        wr = m.get_range(book_slug)
        if wr is None:
            # 配置缺失/路径错 → 明确标"未检测"，绝不当成"通过"（豆包审查 A-P1：机检说谎）
            return {"ok": True, "range": None, "drift": [], "drift_count": 0,
                    "status": "unavailable", "note": f"未在 books.json 找到《{book_slug}》的 word_range，此项未检测"}
        drift = m.find_drift(text, wr)
        return {"ok": True, "range": wr, "drift": drift, "drift_count": len(drift),
                "status": "checked"}
    except Exception as e:
        return {"ok": False, "error": f"word_range_guard 执行失败：{e}"}


def gate_config() -> dict[str, Any]:
    """体检配置真源：engine/config/gate.json（缺文件时用内置默认值）。

    min_check_chars：低于这个字数不做体检（判据没有统计意义，会给出假结论）。
    low_confidence_chars：介于两者之间照跑，但标 low_confidence，提醒别当真。
    """
    default = {"min_check_chars": 100, "low_confidence_chars": 300,
               "note": "低于 100 字机检没有统计意义；300 字以下结论仅供参考。"}
    p = Path(settings.config_path) / "gate.json"
    try:
        import json

        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return {**default, **data}
    except Exception:
        pass
    return default


def run_fanqie_check(text: str) -> dict[str, Any]:
    """番茄「投稿前必查」里可确定性判的排版/句式项（2026-12-07 新增）。

    只报 P2 建议，不阻塞 gate；比喻贴切度等语义项仍交给 LLM 审稿。
    """
    m = _load("gates.checks.fanqie_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        issues = m.check(text)
        return {"ok": True, "result": issues, "p2": len(issues), "p1": 0}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"fanqie_check 执行失败：{e}"}


def run_chapter_words(text: str) -> dict[str, Any]:
    """单章字数上限硬检查（2026-12-11，修「越修越长仍被采纳」）。

    2600 上限是唯一真源（style_library.QUANT.chapter_words_hi），这里只读数不改数。
    超上限标 **P1**（原来是 P2 建议，机检不拦、自动采纳照写）；不足下限留 P2
    （短稿由扩写轮处理，不能因为短就判死，那是另一种失控）。
    """
    from server.prompting.style_library import QUANT, hanzi_count

    lo, hi = int(QUANT["chapter_words_lo"]), int(QUANT["chapter_words_hi"])
    # 2026-12-13：原实现 len(去空白) 把标点算成汉字（2749 汉字报 3226），
    # 与 QUANT/format_measure 的口径不一致，导致压到 2650 仍判超限、修复越修越长。
    # 统一走 hanzi_count，只数汉字。
    han = hanzi_count(text)
    issues: list[dict] = []
    if han > hi:
        issues.append({
            "level": "P1",
            "kind": "字数超上限",
            "detail": f"{han} 汉字 > 上限 {hi}",
            "hint": "删重复与无效叙述（先删叙述，别删对白），不要靠加戏凑数",
        })
    elif han < lo:
        issues.append({
            "level": "P2",
            "kind": "字数低于下限",
            "detail": f"{han} 汉字 < 下限 {lo}",
            "hint": "补场面而不是灌水",
        })
    return {"ok": True, "han": han, "range": {"lo": lo, "hi": hi},
            "over": han > hi, "under": han < lo,
            "result": issues, "p1": sum(1 for i in issues if i["level"] == "P1"),
            "p2": sum(1 for i in issues if i["level"] == "P2")}


def apply_word_window(gates: dict[str, Any], text: str) -> dict[str, Any]:
    """把字数检查并进 run_all 的结果，并同步 p1/p2 计数。

    为什么必须同步 summary：下游 count_gate_levels 优先读 summary/level_summary，
    只往 results 里塞一条会被丢掉 —— 那就是"加了检查但没生效"。
    """
    if not isinstance(gates, dict):
        return gates
    cw = run_chapter_words(text)
    results = gates.setdefault("results", {})
    results["chapter_words"] = cw
    gates["chapter_words"] = {"han": cw["han"], "range": cw["range"], "over": cw["over"]}
    for key in ("summary", "level_summary"):
        s = gates.get(key)
        if isinstance(s, dict) and ("p1" in s or "p2" in s):
            s["p1"] = int(s.get("p1") or 0) + cw["p1"]
            s["p2"] = int(s.get("p2") or 0) + cw["p2"]
            if cw["p1"]:
                s["blocking"] = True
                if "verdict" in s:
                    s["verdict"] = "不可放行"
    if cw["over"]:
        gates["blocking"] = True
    return gates


def run_narration_floor(narration_doc: dict) -> dict[str, Any]:
    """非对白叙述地板机检（2026-12-19 阶段12）：直接读 narration.json 的结构化 beats。

    统计 `reasoning` 且 `flip=true` 的段数、`cost`、`voice`、`idle` 条数；不足按 QUANT 阈值报 P2。
    2026-12-20 阶段R 松绑：flip≥1、cost≥1、voice≥2、idle≥2；不再要求每场必有 voice，也不再卡 voice 上限。
    不再用正则猜正文（T7：阈值单一来源 style_library.QUANT）。
    """
    from server.prompting.style_library import QUANT

    if not isinstance(narration_doc, dict):
        return {"ok": False, "error": "narration.json 不是对象", "p1": 0, "p2": 0, "result": []}
    need_flip = int(QUANT.get("reasoning_flips_lo", 1))
    need_cost = int(QUANT.get("cost_paras_lo", 1))
    need_voice_lo = int(QUANT.get("voice_beats_lo", 2))
    need_idle_lo = int(QUANT.get("idle_beats_lo", 2))
    scenes = narration_doc.get("scenes")
    beats: list[dict] = []
    scenes_missing_voice: list[int] = []
    if isinstance(scenes, list):
        for si, s in enumerate(scenes, 1):
            if not isinstance(s, dict):
                continue
            bs = s.get("beats")
            if isinstance(bs, list):
                clean = [b for b in bs if isinstance(b, dict)]
                beats.extend(clean)
    elif isinstance(narration_doc.get("beats"), list):
        beats.extend(b for b in narration_doc["beats"] if isinstance(b, dict))
    flip_count = sum(
        1 for b in beats
        if str(b.get("type") or "").strip().lower() == "reasoning"
        and str(b.get("flip")).strip().lower() in ("true", "1", "yes")
    )
    cost_count = sum(1 for b in beats if str(b.get("type") or "").strip().lower() == "cost")
    voice_count = sum(1 for b in beats if str(b.get("type") or "").strip().lower() == "voice")
    idle_count = sum(1 for b in beats if str(b.get("type") or "").strip().lower() == "idle")
    issues: list[dict[str, Any]] = []
    if flip_count < need_flip:
        issues.append({
            "level": "P2", "kind": "叙述地板·推理翻层",
            "detail": f"flip=true 的 reasoning 段只有 {flip_count} 段，低于每章至少 {need_flip} 段",
            "hint": "给叙述规划器补推理翻层 beat：先错误安慰→再一想推翻；合成时不许删 flip=true 段",
        })
    if cost_count < need_cost:
        issues.append({
            "level": "P2", "kind": "叙述地板·代价",
            "detail": f"cost 段只有 {cost_count} 段，低于每章至少 {need_cost} 段",
            "hint": "补代价 beat：落到 POV 自己身上（多一笔账/多一个要防的人/手一抖划错一笔）",
        })
    if voice_count < need_voice_lo:
        issues.append({
            "level": "P2", "kind": "叙述地板·活气槽(voice)",
            "detail": f"全章 voice beat 只有 {voice_count} 条，低于 {need_voice_lo} 条",
            "hint": "叙述规划补 voice（主角脾气/态度/即兴判断），全章至少 2 条；不要求每场都有，合成时不许省掉",
        })
    if idle_count < need_idle_lo:
        issues.append({
            "level": "P2", "kind": "叙述地板·闲笔(idle)",
            "detail": f"全章 idle beat 只有 {idle_count} 条，低于 {need_idle_lo} 条",
            "hint": "叙述规划补 idle 闲笔 beat：旁人一句人味/环境小意外，不推进事件，只写 POV 能看到的；合成时挑一两处落进正文",
        })
    return {
        "ok": True,
        "status": "checked",
        "source": "narration.json",
        "scene_count": len(scenes) if isinstance(scenes, list) else 0,
        "beat_count": len(beats),
        "flip_count": flip_count,
        "cost_count": cost_count,
        "voice_count": voice_count,
        "idle_count": idle_count,
        "scenes_missing_voice": scenes_missing_voice,
        "required_flip": need_flip,
        "required_cost": need_cost,
        "required_voice_lo": need_voice_lo,
        "required_idle_lo": need_idle_lo,
        "result": issues,
        "p1": 0,
        "p2": len(issues),
    }


# 2026-12-19 阶段14：叙述规划复读句兜底阈值（正文计数，防「他先…再一想…」模板化）。
NARRATION_REPEAT_LIMITS: dict[str, int] = {"再一想": 2, "他先": 3}


def run_narration_repetition(text: str) -> dict[str, Any]:
    """正文推理翻层句式复读机检（2026-12-19 阶段14）：超阈值报 P2。

    「再一想」>2 或「他先」>3 → 固定句式复读，需多样化（动作打断 / 旁人改判 / 细节对不上 / 身体先反应）。
    这是纯正文兜底，不依赖 narration.json 是否存在。
    """
    body = str(text or "")
    counts = {k: body.count(k) for k in NARRATION_REPEAT_LIMITS}
    over = [f"「{k}」{counts[k]} 次（上限 {lim}）" for k, lim in NARRATION_REPEAT_LIMITS.items() if counts[k] > lim]
    issues: list[dict[str, Any]] = []
    if over:
        issues.append({
            "level": "P2",
            "kind": "推理翻层句式复读，需多样化",
            "detail": "；".join(over) + "，推理翻层句式复读",
            "hint": "改用动作打断念头 / 旁人一句话让他改判 / 一个细节对不上 / 身体先反应脑子后反应，至少 3 种轮换",
        })
    return {
        "ok": True,
        "status": "checked",
        "source": "text",
        "counts": counts,
        "limits": dict(NARRATION_REPEAT_LIMITS),
        "result": issues,
        "p1": 0,
        "p2": len(issues),
    }


def apply_narration_repetition(gates: dict[str, Any], text: str) -> dict[str, Any]:
    """把正文复读句机检并入已有 gates，并同步 summary/level_summary 的 p2 计数（同 apply_word_window 口径）。"""
    if not isinstance(gates, dict):
        return gates
    rep = run_narration_repetition(text)
    results = gates.setdefault("results", {})
    results["narration_repetition"] = rep
    for key in ("summary", "level_summary"):
        s = gates.get(key)
        if isinstance(s, dict) and ("p1" in s or "p2" in s):
            s["p1"] = int(s.get("p1") or 0) + int(rep.get("p1") or 0)
            s["p2"] = int(s.get("p2") or 0) + int(rep.get("p2") or 0)
    return gates


def apply_narration_floor(gates: dict[str, Any], narration_doc: dict | None) -> dict[str, Any]:
    """把 narration_floor 并入已有 gates，并同步 summary/level_summary 的 p2 计数。

    与 apply_word_window 同理：下游 count_gate_levels 优先读 summary/level_summary，
    只塞 results 不同步计数会被丢掉。run_all 内部在 level_summary 构建前已把它算进去；
    此函数供外部对已构建的 gates 追加时使用（注意不要与 run_all 重复调用）。
    """
    if not isinstance(gates, dict):
        return gates
    if narration_doc is None:
        nf = {"ok": True, "status": "unavailable", "note": "未找到本章 narration.json，此项未检测",
              "result": [], "p1": 0, "p2": 0}
    else:
        nf = run_narration_floor(narration_doc)
    results = gates.setdefault("results", {})
    results["narration_floor"] = nf
    for key in ("summary", "level_summary"):
        s = gates.get(key)
        if isinstance(s, dict) and ("p1" in s or "p2" in s):
            s["p1"] = int(s.get("p1") or 0) + int(nf.get("p1") or 0)
            s["p2"] = int(s.get("p2") or 0) + int(nf.get("p2") or 0)
    return gates


# 2026-12-20 阶段R：声纹防复读 + 逐角色钩子（P2 告警，阈值单一来源放本模块）。
VOICE_PHRASE_MIN_COUNT = 8
VOICE_PHRASE_LEN_MIN = 4
VOICE_PHRASE_LEN_MAX = 8
VOICE_SELF_REF_MAX_PER_CHAPTER = 3   # 阶段V：自称同章 ≤3 次（原 6 次，prompt 同步收紧）
# 通用第一人称不当作可撞车的“声纹自称”，否则现代题材全员“我”会恒报警。
VOICE_DEFAULT_SELF_REFS = frozenset({"我", "你", "您", "他", "她", "它", "我们", "咱们", "自己"})
_SELF_REF_RE = re.compile(r"自称\s*[「『“\"'（(]?\s*([^「」『』“”\"'，,。；;、\s）)]{1,4})")


def _han_only(text: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fff]", str(text or "")))


def find_repeated_phrases(text: str) -> list[dict[str, Any]]:
    """正文任意 4–8 字连续短语（去标点）出现 ≥8 次 → 返回 [{phrase,count}]（长短语优先）。"""
    norm = _han_only(text)
    if len(norm) < VOICE_PHRASE_LEN_MIN:
        return []
    candidates: dict[str, int] = {}
    for n in range(VOICE_PHRASE_LEN_MAX, VOICE_PHRASE_LEN_MIN - 1, -1):
        if len(norm) < n:
            continue
        counts: dict[str, int] = {}
        for i in range(len(norm) - n + 1):
            p = norm[i:i + n]
            counts[p] = counts.get(p, 0) + 1
        for p, c in counts.items():
            if c >= VOICE_PHRASE_MIN_COUNT:
                candidates[p] = max(candidates.get(p, 0), c)
    if not candidates:
        return []
    ranked = sorted(candidates.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    accepted: list[tuple[str, int]] = []
    for p, c in ranked:
        # 已被更长且同样高频的短语覆盖，不再重复报（例如「账上写着钱」已报，不再报「账上写着」）。
        if any(p in ap and ac >= c for ap, ac in accepted):
            continue
        accepted.append((p, c))
    accepted.sort(key=lambda x: (-x[1], -len(x[0]), x[0]))
    return [{"phrase": p, "count": c} for p, c in accepted[:10]]


def _extract_self_ref(voice: str) -> str:
    m = _SELF_REF_RE.search(str(voice or ""))
    if not m:
        return ""
    return m.group(1).strip("「」『』“”\"'（）() ").strip()


def _chapter_cast_names(root: Path, chapter: int) -> list[str]:
    p = root / "canon" / f"chapter_cast_第{int(chapter):02d}章.md"
    if not p.is_file():
        return []
    names: list[str] = []
    for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not cells:
            continue
        first = re.sub(r"[`*]", "", cells[0]).strip()
        if not first or first in ("角色", "人物", "姓名") or set(first) <= set("-: "):
            continue
        if first not in names:
            names.append(first)
    return names


def run_voice_repetition_check(text: str, book_dir: Path | str | None = None,
                               chapter: int = 1) -> dict[str, Any]:
    """声纹防复读 / 自称撞车 / 逐角色脾气钩子（阶段R，P2 告警，不阻断自动采纳）。

    1) 正文任意 4–8 字连续短语（去标点）出现 ≥8 次 → `voice_phrase_repeat`；
    2) 角色表 voice 里的自称：某自称全章 >6 次 → `voice_self_ref_repeat`；
       两名及以上角色共用同一自称 → `voice_self_ref_collision`；
    3) 有 chapter_cast 表时，每个在场/有台词角色都要在 voice 里写「脾气钩子」，
       缺谁报谁 → `voice_missing_hook`（修 Q 回执遗留“只查整段”）。
    """
    import json

    body = str(text or "")
    root = Path(book_dir) if book_dir else None
    chars: list[dict[str, Any]] = []
    cast_names: list[str] = []
    if root is not None:
        cp = root / "canon" / "characters.json"
        if cp.is_file():
            try:
                data = json.loads(cp.read_text(encoding="utf-8-sig"))
                rows = data.get("characters") if isinstance(data, dict) else data
                if isinstance(rows, list):
                    chars = [r for r in rows if isinstance(r, dict)]
            except Exception:  # noqa: BLE001
                chars = []
        cast_names = _chapter_cast_names(root, chapter)

    issues: list[dict[str, Any]] = []
    phrases = find_repeated_phrases(body)
    if phrases:
        detail = "；".join(f"「{p['phrase']}」×{p['count']}" for p in phrases[:5])
        issues.append({
            "level": "P2", "kind": "声纹·短语复读",
            "detail": f"正文 4–8 字连续短语复读 ≥{VOICE_PHRASE_MIN_COUNT} 次：{detail}",
            "hint": "同一个人也别一直用同一句口头禅/同一句动作句；换说法或只保留最重的一次",
        })

    char_by_name: dict[str, dict[str, Any]] = {}
    for row in chars:
        name = str(row.get("name") or row.get("id") or "").strip()
        if name:
            char_by_name[name] = row

    ref_to_chars: dict[str, list[str]] = {}
    for name, row in char_by_name.items():
        ref = _extract_self_ref(str(row.get("voice") or ""))
        if not ref or ref in VOICE_DEFAULT_SELF_REFS:
            continue
        ref_to_chars.setdefault(ref, []).append(name)

    self_ref_counts: dict[str, int] = {}
    collisions: list[dict[str, Any]] = []
    for ref in sorted(ref_to_chars):
        owners = sorted(ref_to_chars[ref])
        count = body.count(ref)
        self_ref_counts[ref] = count
        if count > VOICE_SELF_REF_MAX_PER_CHAPTER:
            issues.append({
                "level": "P2", "kind": "声纹·自称复读",
                "detail": f"自称「{ref}」全章出现 {count} 次，超过 {VOICE_SELF_REF_MAX_PER_CHAPTER} 次（{'、'.join(owners)}）",
                "hint": "减少自称复读：省主语、用“他/她/自己的名字/身份”替换，别让自称变成句首固定件",
            })
        if len(owners) >= 2:
            collisions.append({"ref": ref, "characters": owners})
            issues.append({
                "level": "P2", "kind": "声纹·自称撞车",
                "detail": f"「{'、'.join(owners)}」共用自称「{ref}」",
                "hint": "不同角色的自称/口头禅不许相同；保留一人的，其余角色换掉自称词",
            })

    missing_hooks: list[str] = []
    if cast_names:
        for name in cast_names:
            row = char_by_name.get(name)
            if row is None:
                continue
            if "脾气钩子" not in str(row.get("voice") or ""):
                missing_hooks.append(name)
        if missing_hooks:
            issues.append({
                "level": "P2", "kind": "声纹·角色缺脾气钩子",
                "detail": f"有台词/在场角色缺「脾气钩子」：{'、'.join(missing_hooks)}",
                "hint": "在每个角色 voice 里补一个具体的脾气钩子「……」（手上/嘴上/发火/手软的样儿）+ 一句态度样本",
            })

    return {
        "ok": True,
        "status": "checked",
        "source": "text+canon",
        "phrases": phrases,
        "self_ref_counts": self_ref_counts,
        "self_ref_collisions": collisions,
        "missing_hooks": missing_hooks,
        "cast_checked": cast_names,
        "result": issues,
        "p1": 0,
        "p2": len(issues),
    }


def run_alive_check(text: str) -> dict[str, Any]:
    """生机感告警（2026-12-20 阶段O 建，阶段Q 降为 P2，阶段T 判据反转）：只告警不阻断。

    阶段T 判据反转（2026-12-20）：
    - **口癖贴片**（AI_CLICHE_PHRASES：你认不认/算谁的/跑不了/两清/明明白白/好家伙/活像…
      密度 > QUANT["deai_cliche_per_k_hi"]=0.3/千字）→ P2 口癖告警，detail 附命中词与密度证据。
    - **生计/身份/处境/关系四类口语句式**（VOICE_SAMPLES 的句式模式正则）命中 → 只写 metrics
      （voice_sample_hits / voice_sample_total），供人读参考，不设阈值、不告警。
    - **ATTITUDE_WORDS 14 词降级为中性/待判别**：删掉「态度词≥18/千字」质量目标与
      「情绪对白不足」告警（两者是已证实的口癖放大器/低相关代理）；attitude_per_k 与
      emo_dialogue_ratio 仍作为诊断字段写进 metrics。
    - 保留原级别的机检项：段落长度 CV、≤12 字短段、心理模板复读、前 300 字太闷。
    阈值与词表单一来源：`style_library.QUANT` + `deai_service.collect_metrics`。
    前 300 字只要求“对白或态度标记 + 反差标记”，不绑“第一段必须有人名”——
    实测语料《冒姓琅琊》第 1 章以景物开篇，绑定第一段人名会造成假阳性。
    """
    from server.prompting.style_library import AI_CLICHE_PHRASES, QUANT  # noqa: F401

    body = str(text or "")
    if not body.strip():
        return {"ok": True, "status": "unavailable", "note": "正文为空，生机感未检测",
                "metrics": {}, "result": [], "p0": 0, "p1": 0, "p2": 0}
    try:
        from server.services import deai_service as _deai

        m = _deai.collect_metrics(body)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"生机感指标计算失败：{e}", "metrics": {},
                "result": [], "p0": 0, "p1": 0, "p2": 0}

    cliche_hi = float(QUANT.get("deai_cliche_per_k_hi", 0.3))
    cv_lo = float(QUANT.get("deai_para_cv_lo", 0.55))
    short_lo = int(QUANT.get("deai_short_paras_lo", 3))
    tpl_hi = int(QUANT.get("deai_template_reuse_hi", 3))
    opening_han = int(QUANT.get("deai_opening_han", 300))
    op_dlg_lo = int(QUANT.get("deai_opening_dialogue_lo", 1))
    op_att_lo = int(QUANT.get("deai_opening_attitude_lo", 2))
    op_rev_lo = int(QUANT.get("deai_opening_reversal_lo", 1))

    issues: list[dict[str, Any]] = []
    cliche_per_k = float(m.get("cliche_per_k") or 0.0)
    cliche_count = int(m.get("cliche_count") or 0)
    if cliche_per_k > cliche_hi:
        ccounts = m.get("cliche_counts") or {}
        hit_detail = "、".join(f"{k}×{v}" for k, v in ccounts.items()) or "口癖贴片"
        issues.append({
            "level": "P2", "kind": "生机感·口癖贴片过密",
            "detail": f"口癖贴片 {cliche_count} 处 / {cliche_per_k} 每千字，超过上限 {cliche_hi:g}（命中：{hit_detail}）",
            "hint": "删掉通用口语贴片（你认不认/算谁的/跑不了/两清…），换成这个人物从左近生计/处境里长出的一句原话",
        })
    cv = float(m.get("para_len_cv") or 0.0)
    if cv < cv_lo:
        issues.append({
            "level": "P2", "kind": "生机感·段落节奏太平",
            "detail": f"段落长度 CV {cv:.3f}，低于下限 {cv_lo:g}",
            "hint": "长短段交错：连续叙述里插入 1–3 字的短段/短对白，打破均匀段落",
        })
    short = int(m.get("short_paragraphs") or 0)
    if short < short_lo:
        issues.append({
            "level": "P2", "kind": "生机感·短段太少",
            "detail": f"≤12 字短段 {short} 个，低于下限 {short_lo} 个",
            "hint": "关键反应、转折、情绪落点用 ≤12 字短段（或独立短句成段）",
        })
    tpl_counts = m.get("template_counts") or {}
    tpl_hit = bool(m.get("template_hit"))
    if tpl_hit:
        hit_detail = "、".join(f"{k}×{v}" for k, v in tpl_counts.items() if int(v or 0) > 0) or "模板复读"
        issues.append({
            "level": "P2", "kind": "生机感·心理模板复读",
            "detail": f"{hit_detail}，同一模板达到或超过 {tpl_hi} 次",
            "hint": "推理翻层换写法：动作打断念头/旁人改判/细节对不上/身体先反应；少用先当是、再一想",
        })
    op = m.get("opening") or {}
    has_dlg_or_att = (int(op.get("first300_dialogue_quotes") or 0) >= op_dlg_lo
                      or int(op.get("first300_attitude_markers") or 0) >= op_att_lo)
    has_rev = int(op.get("first300_reversal_markers") or 0) >= op_rev_lo
    if not (has_dlg_or_att and has_rev):
        issues.append({
            "level": "P2", "kind": "生机感·前300字太闷",
            "detail": (f"前 {opening_han} 字：对白引号 {op.get('first300_dialogue_quotes', 0)} 句、"
                       f"态度标记 {op.get('first300_attitude_markers', 0)} 个、"
                       f"反差标记 {op.get('first300_reversal_markers', 0)} 个"),
            "hint": "前 300 字内给一个带态度的对白/反应，并留一处反差或不对劲",
        })
    exclaim = int(m.get("exclaim_count") or 0)
    voice_hits = m.get("voice_sample_hits") or {}
    metrics = {
        "han": m.get("han"),
        # 诊断字段（阶段T 起中性，不参与告警）
        "attitude_per_k": m.get("attitude_per_k"), "attitude_count": m.get("attitude_count"),
        "emo_dialogue_ratio": m.get("emo_dialogue_ratio"),
        "emo_dialogue_lines": m.get("emo_dialogue_lines"),
        "dialogue_lines": m.get("dialogue_lines"),
        # 阶段T 主判据：口癖贴片密度 + 四类口语句式命中（后者只记录）
        "cliche_per_k": cliche_per_k, "cliche_count": cliche_count,
        "cliche_counts": m.get("cliche_counts") or {},
        "voice_sample_hits": voice_hits,
        "voice_sample_total": int(m.get("voice_sample_total") or 0),
        # 保留的机检项
        "para_len_cv": cv, "short_paragraphs": short,
        "template_counts": tpl_counts, "template_total": m.get("template_total"),
        "exclaim_count": exclaim, "opening": op,
        "thresholds": {"cliche_per_k_hi": cliche_hi,
                       "para_len_cv_lo": cv_lo, "short_paras_lo": short_lo,
                       "template_reuse_hi": tpl_hi, "opening_han": opening_han,
                       "voice_sample_threshold": "none（只记录，供人读参考）"},
    }
    return {
        "ok": True,
        "status": "checked",
        "source": "text",
        "metrics": metrics,
        "result": issues,
        "p0": 0,
        "p1": 0,
        "p2": len(issues),
    }


def count_gate_levels(gates: dict[str, Any]) -> tuple[int, int]:
    """统计机检里的 P1/P2 条数（供自动写入门禁用，不能只看 LLM 质检）。

    2026-12-07：优先读 `summary`/`level_summary` 这一格；没有才回退扫 results。
    这样引擎 gate.py 与 backend gate_service 共用一套机读口径，下游不再各写一份。
    """
    for key in ("summary", "level_summary"):
        s = gates.get(key)
        if isinstance(s, dict) and ("p1" in s or "p2" in s):
            try:
                return int(s.get("p1") or 0), int(s.get("p2") or 0)
            except (TypeError, ValueError):
                break
    p1 = p2 = 0
    for r in (gates.get("results") or {}).values():
        if not isinstance(r, dict):
            continue
        items = r.get("result")
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                level = str(it.get("level") or "").upper()
                if level == "P1":
                    p1 += 1
                elif level == "P2":
                    p2 += 1
            continue
        for key in ("p1", "p1_count"):
            try:
                p1 += int(r.get(key) or 0)
            except (TypeError, ValueError):
                pass
        for key in ("p2", "p2_count"):
            try:
                p2 += int(r.get(key) or 0)
            except (TypeError, ValueError):
                pass
    return p1, p2


def _char_names(book_dir: Path) -> list[str]:
    """读本书人物名，供 cliches 判据用。

    2026-12-08：cliches_check 原来把 5 个旧书人名写死在正则里，换一本书
    “陆簿评想起”完全不命中 —— 判据在，守卫静默失效。名字必须按书读。
    """
    import json

    for rel in ("canon/characters.json", "characters.json"):
        p = book_dir / rel
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        out = []
        for e in doc.get("characters") or []:
            if isinstance(e, dict):
                n = str(e.get("name") or "").strip()
                if n and n not in out:
                    out.append(n)
        return out
    return []


def run_ai_tone(text: str) -> dict[str, Any]:
    """去 AI 味机检：翻案腔/破折号/提示语冒号/序数小标题/翻译腔等可代码化规则。"""
    m = _load("gates.checks.ai_tone_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        raw = m.check(text)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"ai_tone_check 执行失败：{e}"}
    issues = []
    for i in raw.get("issues") or []:
        lv = str(i.get("level") or "P1").upper()
        issues.append({
            "level": lv,
            "kind": str(i.get("rule") or "AI 腔"),
            "detail": f"{i.get('count')} 处（每千字 {i.get('per_1k')}）",
            "hint": str(i.get("note") or ""),
            "samples": i.get("samples") or [],
        })
    return {"ok": True, "result": issues,
            "p0": sum(1 for i in issues if i["level"] == "P0"),
            "p1": sum(1 for i in issues if i["level"] == "P1"),
            "p2": sum(1 for i in issues if i["level"] == "P2")}


def run_character_voice(text: str, book_slug: str, book_dir: Path,
                        chapter: int | None = None) -> dict[str, Any]:
    """角色声纹辨识度：口头禅串味、句长/文白/称呼同质、无卡假绿。"""
    m = _load("gates.checks.character_voice_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        res = m.run(book_slug, int(chapter) if chapter else None, text=text, bd=book_dir)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"character_voice_check 执行失败：{e}"}
    issues = []
    for i in res.get("issues") or []:
        issues.append({"level": str(i.get("level") or "P2"),
                       "kind": "声纹",
                       "detail": str(i.get("msg") or ""),
                       "hint": ""})
    return {"ok": True, "result": issues, "p0": 0,
            "p1": int(res.get("p1") or 0), "p2": int(res.get("p2") or 0),
            "stats": res.get("stats") or {}}


def run_dialogue_wall(text: str, chapter: int | None = None) -> dict[str, Any]:
    """对答墙/短答比/句内复读/邻行复读。"""
    m = _load("gates.checks.dialogue_wall_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        res = m.check_text(text, int(chapter or 0))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"dialogue_wall_check 执行失败：{e}"}
    issues = []
    import re

    for lv, arr in (("P1", res.get("p1") or []), ("P2", res.get("p2") or [])):
        for s in arr:
            mm = re.match(r"^\[(R\d+)\s+(P\d)\]\s+(.*)", str(s))
            issues.append({"level": lv, "kind": f"对答墙·{mm.group(1) if mm else ''}".strip(),
                           "detail": mm.group(3) if mm else str(s), "hint": ""})
    return {"ok": True, "result": issues, "p0": 0,
            "p1": len(res.get("p1") or []), "p2": len(res.get("p2") or []),
            "stats": {"lines": res.get("lines"), "dialogue": res.get("dialogue")}}


def run_number_check(text: str, book_dir: Path) -> dict[str, Any]:
    """数字门禁（MiroFish 方案 P1）：正文数字必须在 canon/numbers.json 登记。

    numbers.json 不存在时标 unavailable，不静默当通过（T1/gate all_available 口径）。
    """
    nj = book_dir / "canon" / "numbers.json"
    if not nj.is_file():
        return {"ok": False, "status": "unavailable",
                "error": "canon/numbers.json 不存在（数字门禁无真源）"}
    try:
        import json as _json
        numbers = _json.loads(nj.read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"numbers.json 解析失败：{e}"}
    m = _load("gates.checks.number_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        res = m.check_numbers(text, numbers)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"number_check 执行失败：{e}"}
    issues = res.get("issues") or []
    return {"ok": True, "result": issues,
            "p0": sum(1 for i in issues if i.get("level") == "P0"),
            "p1": sum(1 for i in issues if i.get("level") == "P1"),
            "p2": sum(1 for i in issues if i.get("level") == "P2"),
            "stats": res.get("stats") or {}}


def run_cliches(text: str, book_dir: Path) -> dict[str, Any]:
    """认知动词与公式化陈词（人名按书读，不再写死）。"""
    m = _load("gates.checks.cliches_check")
    if isinstance(m, dict):
        return {"ok": False, "error": m["__error__"]}
    try:
        res = m.check(text, names=_char_names(book_dir))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"cliches_check 执行失败：{e}"}
    return {"ok": True, "result": res.get("issues") or [],
            "p0": int(res.get("p0") or 0), "p1": int(res.get("p1") or 0),
            "p2": int(res.get("p2") or 0),
            "stats": {"cog": res.get("cog"), "cli": res.get("cli"),
                      "cog_per_k": res.get("cog_per_k"), "cli_per_k": res.get("cli_per_k")}}


# 2026-12-19 阶段28 缺口⑤：现代词穿帮黑名单（古装/历史书不许出现）
_MODERN_WORDS = (
    "电线杆", "电线", "电灯", "电话", "手机", "电视", "电脑", "互联网", "网络", "网吧",
    "汽车", "卡车", "公交车", "地铁", "火车", "飞机", "空调", "冰箱", "洗衣机",
    "数据", "系统", "程序", "软件", "塑料", "橡胶", "咖啡", "巧克力", "汉堡",
    "相机", "照相机", "摄像机", "麦克风", "耳机", "充电", "电池", "电梯",
)
_MODERN_WORD_RE = re.compile("|".join(re.escape(w) for w in sorted(_MODERN_WORDS, key=len, reverse=True)))


def run_modern_word_check(text: str, genre: str = "") -> dict[str, Any]:
    """现代词穿帮扫查：正文命中现代词黑名单报 P1（阶段28 缺口⑤）。

    阶段V（V6）：按题材开关——题材含「都市/现代/异能/系统」时不跑古装现代词黑名单
    （电话/塑料等在都市题材是正常物件，不是穿帮）。
    """
    src = str(text or "")
    g = str(genre or "")
    if any(m in g for m in ("都市", "现代", "异能", "系统")):
        return {"ok": True, "status": "skipped", "result": [], "p0": 0, "p1": 0, "p2": 0,
                "skipped_reason": f"题材「{g}」为现代/都市背景，不适用古装现代词黑名单",
                "stats": {"genre": g, "skipped": True, "hits": {}, "words": len(_MODERN_WORDS)}}
    hits: dict[str, list[str]] = {}
    for m in _MODERN_WORD_RE.finditer(src):
        w = m.group(0)
        frag = src[max(0, m.start() - 12): min(len(src), m.end() + 12)].replace("\n", " ")
        hits.setdefault(w, []).append(frag)
    issues = []
    for w, frags in hits.items():
        issues.append({
            "level": "P1",
            "kind": "现代词穿帮",
            "detail": f"出现现代词「{w}」×{len(frags)}（首次：…{frags[0]}…）",
            "hint": f"删掉「{w}」，换成本书时代物件或直接删句；时代物件对照章纲卡/世界观",
        })
    return {"ok": True, "result": issues, "p0": 0, "p1": len(issues), "p2": 0,
            "stats": {"hits": {w: len(f) for w, f in hits.items()}, "words": len(_MODERN_WORDS)}}


_DURATION_TOKEN_RE = re.compile(
    r"(半个?月|[一二两三四五六七八九十百\d]+个月|[一二两三四五六七八九十百\d]+个?时辰|[一二两三四五六七八九十百半\d]+(?:天|日))"
)
_DUR = _DURATION_TOKEN_RE.pattern
# 期限语境（不是正文里随便一个「第三天」都当期限）：
_BODY_DEADLINE_RES = (
    re.compile(r"(?:限(?:期)?|期限)[^。；\n]{0,8}?(" + _DUR + r")"),
    re.compile(r"(" + _DUR + r")(?:之?内|之?后|以内|的工夫|工夫|期限|为限)"),
    re.compile(r"(?:给|宽限|限期|须在?|要在|务必在|要求)[^。；，\n]{0,6}?(" + _DUR + r")"),
)
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_num(s: str) -> float | None:
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return float(s)
    if s == "半":
        return 0.5
    if s == "十":
        return 10.0
    if "十" in s:
        left, _, right = s.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        if left and left not in _CN_DIGITS:
            return None
        if right and right not in _CN_DIGITS:
            return None
        return float(tens * 10 + ones)
    if len(s) == 1 and s in _CN_DIGITS:
        return float(_CN_DIGITS[s])
    return None


def _duration_days(token: str) -> float | None:
    """把期限词折算成天数用于一致性比对（月按 30 天，时辰按 1/12 天）。"""
    t = (token or "").strip()
    if not t:
        return None
    if t in ("半月", "半个月"):
        return 15.0
    if t.endswith("个月"):
        n = _cn_to_num(t[:-2])
        return None if n is None else n * 30.0
    if t.endswith("时辰"):
        n = _cn_to_num(t[:-2].removesuffix("个"))
        return None if n is None else n / 12.0
    if t.endswith(("天", "日")):
        n = _cn_to_num(t[:-1])
        return None if n is None else n
    return None


def _extract_deadline_tokens(text: str) -> list[str]:
    """只取期限语境里的期限词（限半月 / 三天后 / 给我三天 / 三天的工夫）。

    普通叙述里的「第三天」不算期限，避免误报；同一文本多个期限按出现顺序保留。
    """
    src = str(text or "")
    hits: list[tuple[int, str]] = []
    for rx in _BODY_DEADLINE_RES:
        for m in rx.finditer(src):
            hits.append((m.start(), m.group(1)))
    hits.sort(key=lambda x: x[0])
    out: list[str] = []
    for _, tok in hits:
        if tok not in out:
            out.append(tok)
    return out


def run_deadline_check(text: str, book_dir: Path, chapter: int | None) -> dict[str, Any]:
    """期限一致性：正文期限必须包含章纲卡规定的期限（阶段28 缺口⑤）。

    章纲卡写「限半月销」，正文必须出现半月/半个月；写成三天/五日/缺失均报 P1。
    章纲卡不存在或未识别到期限词时标 unavailable，不静默当通过。
    """
    if not chapter:
        return {"ok": True, "status": "unavailable", "note": "未指定章节，无法比对章纲卡期限",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    card_path = Path(book_dir) / "outlines" / "02_章纲卡" / f"第{int(chapter):02d}章.md"
    if not card_path.is_file():
        return {"ok": True, "status": "unavailable", "note": f"章纲卡不存在：{card_path.name}",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    card_text = card_path.read_text(encoding="utf-8-sig", errors="replace")
    card_toks = _extract_deadline_tokens(card_text)
    card_norm = {}
    for t in card_toks:
        d = _duration_days(t)
        if d is not None:
            card_norm.setdefault(d, t)
    if not card_norm:
        return {"ok": True, "status": "unavailable", "note": "章纲卡未识别到明确期限词",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    body_toks = _extract_deadline_tokens(text)
    body_norm = {}
    for t in body_toks:
        d = _duration_days(t)
        if d is not None:
            body_norm.setdefault(d, t)
    issues: list[dict[str, Any]] = []
    if not body_norm:
        issues.append({
            "level": "P1", "kind": "期限缺失",
            "detail": f"章纲卡期限「{'/'.join(card_norm.values())}」在正文中未出现",
            "hint": "按章纲卡原文落地期限，不许省略或另编",
        })
    elif not any(d in body_norm for d in card_norm):
        issues.append({
            "level": "P1", "kind": "期限不一致",
            "detail": (f"章纲卡期限「{'/'.join(card_norm.values())}」未落地，"
                       f"正文出现「{'/'.join(body_norm.values())}」"),
            "hint": "期限必须与章纲卡一致（半月就是半月，不许写三天/五日）",
        })
    else:
        extra = {d: t for d, t in body_norm.items() if d not in card_norm}
        if extra:
            issues.append({
                "level": "P1", "kind": "期限不一致",
                "detail": (f"章纲卡期限「{'/'.join(card_norm.values())}」，"
                           f"正文另写期限「{'/'.join(extra.values())}」"),
                "hint": "期限必须与章纲卡一致（半月就是半月，不许写三天/五日）",
            })
    return {"ok": True, "result": issues, "p0": 0, "p1": len(issues), "p2": 0,
            "stats": {"card": list(card_norm.values()), "body": list(body_norm.values()),
                      "card_days": sorted(card_norm), "body_days": sorted(body_norm)}}


def run_entity_graph_check(text: str, book_dir: Path, chapter: int | None = None) -> dict[str, Any]:
    """阶段D：写后实体图谱一致性机检（可算量，不是 AI 自觉）。

    ① 本章新出现实体未入库（正文句首候选 / scene events / 待确认实体未进正式卡或图谱）；
    ② 与已知关系冲突（同一实体身份矛盾、物品/地点固定位置矛盾）。
    阈值/级别在 entity_graph_service 单一来源；本函数只做接线与统一结构。
    """
    try:
        from server.services import entity_graph_service as EGS
        res = EGS.check_chapter_entities(Path(book_dir), text, chapter)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"实体图谱检查失败：{e}", "result": [],
                "p0": 0, "p1": 0, "p2": 0}
    if not res.get("ok"):
        return {"ok": False, "error": str(res.get("error") or "实体图谱检查失败"),
                "result": [], "p0": 0, "p1": 0, "p2": 0}
    issues = res.get("result") or []
    return {
        "ok": True,
        "result": issues,
        "p0": sum(1 for i in issues if i.get("level") == "P0"),
        "p1": sum(1 for i in issues if i.get("level") == "P1"),
        "p2": sum(1 for i in issues if i.get("level") == "P2"),
        "stats": res.get("stats") or {},
    }


def collect_issues(gates: dict[str, Any]) -> list[dict[str, Any]]:
    """把每项机检的输出统一成 {level,kind,detail,hint,from} 清单。

    2026-12-08：体检路由原来手写三份解析（正判据/文风/区间），
    番茄必查跑完却没人读，ai_tone 等新项更是无处分发。
    汇总只此一处，新增判据不用再改路由。
    """
    out: list[dict[str, Any]] = []
    for name, r in (gates.get("results") or {}).items():
        if not isinstance(r, dict) or not r.get("ok"):
            continue
        items = r.get("result")
        if name == "style_guard" and isinstance(items, (list, tuple)) and len(items) == 3:
            items = items[0]
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                lv = str(it.get("level") or "P2").upper()
                if lv not in ("P0", "P1", "P2"):
                    lv = "P2"
                kind = str(it.get("kind") or name)
                if name == "style_guard" and "灌水" in kind:
                    continue  # 基准样本与整章长度不同，灌水判据不适用
                item = {
                    "level": lv,
                    "kind": kind,
                    "detail": str(it.get("detail") or ""),
                    "hint": str(it.get("hint") or ""),
                    "from": name,
                }
                # 阶段AK：编辑器一致性捉虫（P2）带 source="editor_debug"，让前端区分硬门禁 vs 提示
                if it.get("source"):
                    item["source"] = str(it["source"])
                out.append(item)
        for d in r.get("drift") or []:
            out.append({"level": "P2", "kind": "数字区间漂移", "detail": str(d),
                        "hint": "", "from": name})
    return out


def count_gate_p0(gates: dict[str, Any]) -> int:
    """统计门禁结果 P0 条数（优先读 summary，否则重算）。"""
    for key in ("summary", "level_summary"):
        s = gates.get(key)
        if isinstance(s, dict) and "p0" in s:
            try:
                return int(s.get("p0") or 0)
            except (TypeError, ValueError):
                break
    return sum(1 for i in collect_issues(gates) if i["level"] == "P0")


def run_all(text: str, task: str, book_dir: Path, book_slug: str, baseline: str = "",
            chapter: int | None = None) -> dict[str, Any]:
    """跑全部机检。返回统一结构，明确标出哪项失败/不可用（不静默当通过）。

    返回值里带 duration_ms（P2-11）与 checks（通过项 / 失败项，P1-02 验收要求），
    落 evidence 时原样写进去，历史里可审计"这次跑了多久、哪项没跑"。

    2026-12-08：从 4 项扩到 8 项。原来只跑 positive/fanqie/style/word_range，
    引擎里 35 项判据大半在门外；ai_tone 的翻案腔、声纹串味、对答墙、
    认知动词都是能判死的硬伤，必须进闸口。
    """
    import time

    t0 = time.perf_counter()
    results: dict[str, Any] = {}
    problems: list[str] = []

    pc = run_positive_check(text, task, book_dir)
    results["positive_check"] = pc
    if not pc.get("ok"):
        problems.append(f"正判据不可用：{pc.get('error')}")

    fq = run_fanqie_check(text)
    results["fanqie"] = fq
    if not fq.get("ok"):
        problems.append(f"番茄必查不可用：{fq.get('error')}")

    at = run_ai_tone(text)
    results["ai_tone"] = at
    if not at.get("ok"):
        problems.append(f"去 AI 味机检不可用：{at.get('error')}")

    cv = run_character_voice(text, book_slug, book_dir, chapter)
    results["character_voice"] = cv
    if not cv.get("ok"):
        problems.append(f"声纹判据不可用：{cv.get('error')}")

    dw = run_dialogue_wall(text, chapter)
    results["dialogue_wall"] = dw
    if not dw.get("ok"):
        problems.append(f"对答墙判据不可用：{dw.get('error')}")

    cl = run_cliches(text, book_dir)
    results["cliches"] = cl
    if not cl.get("ok"):
        problems.append(f"陈词判据不可用：{cl.get('error')}")

    # 2026-12-10 数字门禁（MiroFish 方案 P1）：book_dir 可由 chapter 定位推导
    nc = run_number_check(text, book_dir)
    results["number_check"] = nc
    if not nc.get("ok"):
        problems.append(f"数字门禁不可用：{nc.get('error')}")

    if baseline.strip():
        sg = run_style_guard(baseline, text)
        results["style_guard"] = sg
        if not sg.get("ok"):
            problems.append(f"文风闸门不可用：{sg.get('error')}")
    else:
        results["style_guard"] = {"ok": False, "skipped": "无基准样本"}

    wr = run_word_range(text, book_slug)
    results["word_range"] = wr
    if not wr.get("ok"):
        problems.append(f"区间守护不可用：{wr.get('error')}")

    # 2026-12-19 阶段12：非对白叙述地板（读 drafts/scene_第NN章_narration.json 的结构化 beats）。
    # 文件不存在时明确标 unavailable，不误判为通过；存在则结果计入下方 collect_issues/level_summary。
    _nf_note = "未找到本章 narration.json（无叙述规划），此项未检测"
    _nf_doc = None
    if chapter:
        _nf_path = Path(book_dir) / "drafts" / f"scene_第{int(chapter):02d}章_narration.json"
        if _nf_path.is_file():
            try:
                import json as _json
                _nf_doc = _json.loads(_nf_path.read_text(encoding="utf-8-sig"))
                results["narration_floor"] = run_narration_floor(_nf_doc)
            except Exception as e:  # noqa: BLE001
                results["narration_floor"] = {
                    "ok": False, "error": f"narration.json 读取失败：{e}", "p1": 0, "p2": 0, "result": []}
        else:
            results["narration_floor"] = {
                "ok": True, "status": "unavailable", "note": _nf_note,
                "result": [], "p1": 0, "p2": 0}
    else:
        results["narration_floor"] = {
            "ok": True, "status": "unavailable", "note": "未指定章节，无法定位 narration.json，此项未检测",
            "result": [], "p1": 0, "p2": 0}

    # 2026-12-20 阶段V：V1 节拍落地 / V2 口头禅配额 + 2-3字词复读 / V3 在场人闭集 / V4 规则原词。
    try:
        from server.services import narrative_quality_service as _nq
    except Exception as e:  # noqa: BLE001
        _nq = None
        problems.append(f"叙事结构机检不可用：{e}")
    if _nq is not None:
        # V1 节拍落地：narration 的 voice / flip reasoning / cost / idle 是否落进正文
        if chapter and _nf_doc is not None:
            try:
                results["beat_landing_check"] = _nq.run_beat_landing_check(text, _nf_doc)
            except Exception as e:  # noqa: BLE001
                results["beat_landing_check"] = {
                    "ok": False, "error": f"节拍落地检查失败：{e}", "result": [], "p1": 0, "p2": 0}
        else:
            results["beat_landing_check"] = {
                "ok": True, "status": "unavailable",
                "note": "未找到本章 narration.json（无叙述规划），节拍落地未检测",
                "result": [], "p1": 0, "p2": 0}
        # V2 口头禅配额 + 2-3 字词复读（P2）
        try:
            results["catchphrase_quota_check"] = _nq.run_catchphrase_quota_check(
                text, book_dir if book_dir else None)
        except Exception as e:  # noqa: BLE001
            results["catchphrase_quota_check"] = {
                "ok": False, "error": f"口头禅配额检查失败：{e}", "result": [], "p1": 0, "p2": 0}
        # V3 场景计划在场人闭集（读 drafts/scene_第NN章_plan.json）
        _plan_doc = None
        if chapter:
            _pl_path = Path(book_dir) / "drafts" / f"scene_第{int(chapter):02d}章_plan.json"
            if _pl_path.is_file():
                try:
                    import json as _json2
                    _plan_doc = _json2.loads(_pl_path.read_text(encoding="utf-8-sig"))
                except Exception as e:  # noqa: BLE001
                    results["plan_presence_check"] = {
                        "ok": False, "error": f"scene_plan.json 读取失败：{e}",
                        "result": [], "p0": 0, "p1": 0, "p2": 0}
        if _plan_doc is not None:
            try:
                _known = _nq.character_names_for_plan(book_dir)
                results["plan_presence_check"] = _nq.run_plan_presence_check(
                    _plan_doc, _known, chapter or 1)
            except Exception as e:  # noqa: BLE001
                results["plan_presence_check"] = {
                    "ok": False, "error": f"在场人闭集检查失败：{e}", "result": [], "p0": 0, "p1": 0, "p2": 0}
        elif "plan_presence_check" not in results:
            results["plan_presence_check"] = {
                "ok": True, "status": "unavailable",
                "note": "未找到本章 scene_plan.json，在场人闭集未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
        # V4 规则原词受管（卷纲能力规则「」原词 → 正文）
        if chapter:
            try:
                results["rule_terms_check"] = _nq.run_rule_terms_check(text, book_dir, chapter)
            except Exception as e:  # noqa: BLE001
                results["rule_terms_check"] = {
                    "ok": False, "error": f"规则原词检查失败：{e}", "result": [], "p0": 0, "p1": 0, "p2": 0}
        else:
            results["rule_terms_check"] = {
                "ok": True, "status": "unavailable", "note": "未指定章节，规则原词未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0}
        # AG（2026-12-21）：对白落地机检（P1 打回）——events.line 必须落成正文对白 + 对白汉字不低于 QUANT 下限。
        # 读 drafts/scene_第NN章_events.json；文件缺失标 unavailable，读取失败标 failed，不静默当通过。
        _ev_doc = None
        _ev_err = ""
        if chapter:
            _ev_path = Path(book_dir) / "drafts" / f"scene_第{int(chapter):02d}章_events.json"
            if _ev_path.is_file():
                try:
                    import json as _json3
                    _ev_doc = _json3.loads(_ev_path.read_text(encoding="utf-8-sig"))
                except Exception as e:  # noqa: BLE001
                    _ev_err = f"events.json 读取失败：{e}"
        if _ev_err:
            results["dialogue_landing_check"] = {
                "ok": False, "error": _ev_err, "result": [], "p0": 0, "p1": 0, "p2": 0}
        elif _ev_doc is not None:
            try:
                results["dialogue_landing_check"] = _nq.check_dialogue_landing(text, _ev_doc)
            except Exception as e:  # noqa: BLE001
                results["dialogue_landing_check"] = {
                    "ok": False, "error": f"对白落地检查失败：{e}", "result": [], "p0": 0, "p1": 0, "p2": 0}
        else:
            results["dialogue_landing_check"] = {
                "ok": True, "status": "unavailable",
                "note": "未找到本章 events.json（无事件日志），对白落地未检测",
                "result": [], "p0": 0, "p1": 0, "p2": 0}

    # 2026-12-19 阶段14：正文推理翻层句式复读兜底（不依赖 narration.json，纯正文计数）。
    results["narration_repetition"] = run_narration_repetition(text)

    # 2026-12-20 阶段O：生机感告警；阶段Q（方案3）降为 P2，只告警不阻断。
    results["alive_check"] = run_alive_check(text)

    # 2026-12-20 阶段R：声纹防复读 + 自称撞车/复读 + 逐角色脾气钩子（P2）。
    try:
        results["voice_repetition_check"] = run_voice_repetition_check(text, book_dir, chapter or 1)
    except Exception as e:  # noqa: BLE001
        results["voice_repetition_check"] = {
            "ok": False, "error": f"声纹复读检查失败：{e}",
            "result": [], "p1": 0, "p2": 0,
        }
        problems.append(f"声纹复读检查不可用：{e}")

    # 2026-12-19 阶段28 缺口⑤：现代词穿帮锁 + 章纲卡期限一致性。
    # 阶段V（V6）：按题材开关——都市/现代/异能/系统题材不跑古装现代词黑名单。
    _genre = _nq.book_genre(book_dir) if _nq is not None else ""
    results["modern_word_check"] = run_modern_word_check(text, genre=_genre)
    try:
        results["deadline_check"] = run_deadline_check(text, book_dir, chapter)
    except Exception as e:  # noqa: BLE001
        results["deadline_check"] = {
            "ok": False, "error": f"期限一致性检查失败：{e}", "result": [], "p0": 0, "p1": 0, "p2": 0}
        problems.append(f"期限一致性不可用：{e}")

    # 2026-12-20 阶段D：实体图谱一致性（本章新出现实体未入库 / 与已知图谱身份或位置冲突）。
    eg = run_entity_graph_check(text, book_dir, chapter)
    results["entity_graph_check"] = eg
    if not eg.get("ok"):
        problems.append(f"实体图谱检查不可用：{eg.get('error')}")

    # 2026-12-20 阶段Y3：三类跨段语义一致性（道具状态 / 人物身份 / 纪年），P2 只告警不阻断。
    # 回放验证（O/Q/R/U/V 零误报 + 抓到阶段W 稿二三处硬伤）达标后才接入此闸口。
    try:
        from server.services import semantic_consistency as _sem_svc

        results["semantic_consistency"] = _sem_svc.run_semantic_checks(
            text, book_dir=book_dir if book_dir else None)
    except Exception as e:  # noqa: BLE001
        results["semantic_consistency"] = {
            "ok": False, "error": f"语义一致性检查失败：{e}",
            "result": [], "p0": 0, "p1": 0, "p2": 0,
        }
        problems.append(f"语义一致性检查不可用：{e}")

    # 2026-12-21 阶段AK（C3）：编辑器一致性捉虫（数字自洽 / 钱流权责 / 专名归属 / 整句重复）。
    # 全部 P2 提示、source="editor_debug"，只提示人改，**不阻断**（不进 problems，不影响采纳闸口）。
    try:
        from server.services import manuscript_debug_service as _md_svc

        results["manuscript_debug"] = _md_svc.run_manuscript_debug(text)
    except Exception as e:  # noqa: BLE001
        results["manuscript_debug"] = {
            "ok": False, "error": f"一致性捉虫失败：{e}",
            "result": [], "p0": 0, "p1": 0, "p2": 0,
        }

    checks: dict[str, str] = {}
    for name, r in results.items():
        if not r.get("ok"):
            checks[name] = "skipped" if r.get("skipped") else "failed"
        elif r.get("status") == "unavailable":
            checks[name] = "unavailable"
        else:
            checks[name] = "ok"
    duration_ms = round((time.perf_counter() - t0) * 1000, 1)
    issues = collect_issues({"results": results})
    p0 = sum(1 for i in issues if i["level"] == "P0")
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    level_summary = {
        "p0": p0,
        "p1": p1,
        "p2": p2,
        "exit": 2 if (p0 or p1 or problems) else 0,
        "blocking": bool(p0 or p1 or problems),
        "verdict": "不可放行" if (p0 or p1 or problems) else "可放行",
        "source": "gate_service",
    }

    return {
        "ok": not problems,
        "problems": problems,
        "results": results,
        "level_summary": level_summary,
        "all_available": all(r.get("ok") for r in results.values()),
        "checks": checks,
        "passed": [k for k, v in checks.items() if v == "ok"],
        "failed": [k for k, v in checks.items() if v != "ok"],
        "duration_ms": duration_ms,
    }
