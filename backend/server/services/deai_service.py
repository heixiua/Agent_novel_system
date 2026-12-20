"""去AI味本地检测（零 token）：AI 腔词表扫描 + 文风量化 + 生机感三闸「死气指纹」。

单一来源（T7）：
- 词表 / 阈值 / 四档 band 全部来自 server.prompting.style_library（QUANT + 共用词表）
- 文风量化复用 llm.measure.measure_style（汉字口径 = style_library.hanzi_count）

本模块只算不写正文：detect 只读文本；改写（`/api/deai/rewrite`）走已有 AI text-task，
候选文本返回给前端、人点「采用」才进编辑区（T1：不靠 AI 自觉直接落盘）。
检测历史落 `evidence/deai_第NN章_history.jsonl`（与 gate-history 的 *.json 不冲突）。
"""
from __future__ import annotations

import json
import re
import statistics
from datetime import datetime
from pathlib import Path

from server.prompting.style_library import (
    AI_TONE_WORDS,
    ATTITUDE_PARTICLES,
    ATTITUDE_SYMBOLS,
    ATTITUDE_WORDS,
    DEAD_TEMPLATE_PATTERNS,
    ENDING_HOOK_RE,
    NON_INFO_DIALOGUE_WORDS,
    PERSON_MARKERS,
    QUANT,
    QUOTE_RE,
    REVERSAL_RE,
    count_cliche_hits,
    count_voice_sample_hits,
    hanzi_count,
)
from server.services.llm.measure import measure_style

DEAI_NOTE = "本地确定性检测（零 token）；只拦 AI 腔与死气指纹，不能证明好读——最终仍需人读。"


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def split_paragraphs(text: str) -> list[str]:
    """自然段：跳过空行 / markdown 标题 / 分隔线（与 body 口径一致）。"""
    out: list[str] = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        out.append(s)
    return out


def _han_prefix(text: str, n: int) -> str:
    """取前 n 个汉字对应的前缀（开场窗口按汉字数算，不按字符数）。"""
    cnt = 0
    for i, ch in enumerate(text):
        if "\u4e00" <= ch <= "\u9fff":
            cnt += 1
            if cnt >= n:
                return text[: i + 1]
    return text


def _attitude_count(text: str) -> int:
    """态度标记数（生机感研究口径）：！？……—— + 语气词 + 口语夸张/转折词。"""
    n = sum(text.count(sym) for sym in ATTITUDE_SYMBOLS)
    n += sum(text.count(w) for w in ATTITUDE_WORDS)
    n += sum(text.count(p) for p in ATTITUDE_PARTICLES)
    return n


def _has_emotion(s: str) -> bool:
    """对白是否带情绪标记（情绪对白口径）。"""
    if any(sym in s for sym in ATTITUDE_SYMBOLS) or "!" in s or "?" in s:
        return True
    if any(w in s for w in ATTITUDE_WORDS):
        return True
    return any(p in s for p in ATTITUDE_PARTICLES)


def _is_non_info(q: str) -> bool:
    """非信息对白粗筛：吐槽/骂词/夸张/≥2 个语气词/短反问短感叹（无信息量）。"""
    qq = q.strip()
    if any(w in qq for w in NON_INFO_DIALOGUE_WORDS):
        return True
    if sum(qq.count(p) for p in ATTITUDE_PARTICLES) >= 2:
        return True
    short = hanzi_count(qq) <= 12
    if short and ("？" in qq or "?" in qq or "！" in qq or "!" in qq):
        return True
    return False


# ---------------------------------------------------------------------------
# 1) 本地 AI 腔词表扫描
# ---------------------------------------------------------------------------

def scan_paragraphs(text: str) -> tuple[list[dict], int]:
    """按段扫 AI 腔词表，返回 (红线段落列表, 总命中次数)。

    长词优先并遮罩：命中「空气仿佛凝固」后不会再重复计一次「仿佛」。
    """
    paras = split_paragraphs(text)
    words = sorted(AI_TONE_WORDS, key=len, reverse=True)
    rows: list[dict] = []
    total = 0
    for idx, p in enumerate(paras, start=1):
        masked = p
        counts: dict[str, int] = {}
        for w in words:
            n = masked.count(w)
            if n:
                counts[w] = n
                masked = masked.replace(w, "\u0000" * len(w))
        if not counts:
            continue
        hits = sorted(
            ({"word": w, "count": n, "fix": AI_TONE_WORDS[w]} for w, n in counts.items()),
            key=lambda h: (-h["count"], -len(h["word"]), h["word"]),
        )
        fixes: list[str] = []
        for h in hits:
            if h["fix"] not in fixes:
                fixes.append(h["fix"])
        n_total = sum(counts.values())
        total += n_total
        rows.append(
            {
                "idx": idx,
                "words": [{"word": h["word"], "count": h["count"]} for h in hits],
                "count": n_total,
                "fix": "；".join(fixes),
                "excerpt": p[:36] + ("…" if len(p) > 36 else ""),
            }
        )
    return rows, total


# ---------------------------------------------------------------------------
# 2) 文风量化 + 生机感三闸（opening_alive / dialogue_alive / rhythm_alive）
# ---------------------------------------------------------------------------

def _gate(checks: list[dict]) -> dict:
    fails = [c["detail"] for c in checks if not c["pass"]]
    return {"pass": not fails, "checks": checks, "fails": fails}


def collect_metrics(text: str) -> dict:
    """确定性算出生机感三闸与文风指标（全部阈值读 QUANT，不在这里写数字）。

    2026-12-20 阶段T 口径注记：
    - `attitude_*` / `emo_dialogue_ratio` 降级为中性诊断字段（ATTITUDE_WORDS 已不作活气正向信号，
      也不再判「态度词不足」/「情绪对白不足」）；emotion 对白比例仅供人读参考。
    - 新增 `cliche_*`（AI 通用口语贴片，密度 > deai_cliche_per_k_hi → 告警）与
      `voice_sample_*`（生计/身份/处境/关系话句式命中，只入 metrics，不设阈值）。
    """
    paras = split_paragraphs(text)
    m = measure_style(text)
    han = int(m["han"])
    para_lens = [hanzi_count(p) for p in paras]
    mean_len = statistics.mean(para_lens) if para_lens else 0.0
    cv = round(statistics.pstdev(para_lens) / mean_len, 3) if mean_len else 0.0
    short_paras = sum(1 for L in para_lens if L <= int(QUANT["deai_short_para_max"]))
    exclaim = text.count("！") + text.count("!")
    symbol_count = (
        text.count("！") + text.count("？") + text.count("……") + text.count("——")
    )
    symbol_per_k = round(symbol_count / han * 1000, 1) if han else 0.0
    attitude = _attitude_count(text)
    attitude_per_k = round(attitude / han * 1000, 1) if han else 0.0

    # 2026-12-20 阶段T：口癖贴片 + 四类口语句式命中（替代「态度词表」判据）
    cliche_counts, cliche_total = count_cliche_hits(text)
    cliche_per_k = round(cliche_total / han * 1000, 2) if han else 0.0
    voice_hits = count_voice_sample_hits(text)

    # 死气模板（旁白里数；对白里的口头禅不算）
    narration = re.sub(QUOTE_RE, "", text)
    tpl_counts = {t: narration.count(t) for t in DEAD_TEMPLATE_PATTERNS}
    tpl_total = sum(tpl_counts.values())
    tpl_hi = int(QUANT["deai_template_reuse_hi"])
    tpl_hit = any(v >= tpl_hi for v in tpl_counts.values())

    # 开场 300 字（opening_alive）
    body = "\n".join(paras)
    opening = _han_prefix(body, int(QUANT["deai_opening_han"]))
    o_quotes = len(re.findall(QUOTE_RE, opening))
    o_att = _attitude_count(opening)
    o_rev = len(re.findall(REVERSAL_RE, opening))
    first_has_person = bool(paras) and any(p in paras[0] for p in PERSON_MARKERS)

    # 对白（dialogue_alive）
    quotes = re.findall(QUOTE_RE, text)
    emo = sum(1 for q in quotes if _has_emotion(q))
    emo_ratio = round(emo / len(quotes), 3) if quotes else 0.0
    non_info = sum(1 for q in quotes if _is_non_info(q))

    # 章末钩子（rhythm_alive）
    last = paras[-1] if paras else ""
    ending_hook = bool(re.search(ENDING_HOOK_RE, last)) or (
        bool(last)
        and hanzi_count(last) <= int(QUANT["deai_ending_hook_max_han"])
        and any(p in last for p in PERSON_MARKERS)
    )

    return {
        "han": han,
        "para_count": len(paras),
        "dialogue_han": int(m["dialogue_han"]),
        "dialogue_ratio": m["dialogue_ratio"],
        "dialogue_lines": len(quotes),
        "para_median": int(m["para_median"]),
        "para_longest": int(m["para_longest"]),
        "exclamation": int(m["exclamation"]),
        "para_len_cv": cv,
        "short_paragraphs": short_paras,
        "exclaim_count": exclaim,
        "symbol_count": symbol_count,
        "symbol_per_k": symbol_per_k,
        "attitude_count": attitude,
        "attitude_per_k": attitude_per_k,
        "cliche_counts": cliche_counts,
        "cliche_count": cliche_total,
        "cliche_per_k": cliche_per_k,
        "voice_sample_hits": voice_hits,
        "voice_sample_total": voice_hits.get("total", 0),
        "template_counts": tpl_counts,
        "template_total": tpl_total,
        "template_hit": tpl_hit,
        "opening": {
            "first300_dialogue_quotes": o_quotes,
            "first300_attitude_markers": o_att,
            "first300_reversal_markers": o_rev,
            "first_paragraph_has_person": first_has_person,
        },
        "emo_dialogue_lines": emo,
        "emo_dialogue_ratio": emo_ratio,
        "non_info_dialogue_lines": non_info,
        "ending_hook": ending_hook,
        "ending_text": last[-40:],
    }


def build_gates(mt: dict) -> dict:
    """生机感三闸（告警级）：opening_alive / dialogue_alive / rhythm_alive。"""
    q = QUANT
    o = mt["opening"]
    opening_checks = [
        {
            "key": "first300_dialogue_or_attitude",
            "detail": f"前300字对白{o['first300_dialogue_quotes']}句 / 态度标记{o['first300_attitude_markers']}个"
                      f"（要 对白≥{q['deai_opening_dialogue_lo']} 或 态度≥{q['deai_opening_attitude_lo']}）",
            "pass": (o["first300_dialogue_quotes"] >= int(q["deai_opening_dialogue_lo"]))
                    or (o["first300_attitude_markers"] >= int(q["deai_opening_attitude_lo"])),
        },
        {
            "key": "first300_reversal",
            "detail": f"前300字反差标记{o['first300_reversal_markers']}个（要 ≥{q['deai_opening_reversal_lo']}）",
            "pass": o["first300_reversal_markers"] >= int(q["deai_opening_reversal_lo"]),
        },
        {
            "key": "first_paragraph_has_person",
            "detail": f"首段含人称代词：{'是' if o['first_paragraph_has_person'] else '否'}",
            "pass": bool(o["first_paragraph_has_person"]),
        },
    ]
    dialogue_checks = [
        {
            # 2026-12-20 阶段T：原 emo_dialogue_ratio（情绪对白占比）判据撤销——它依赖已降级的
            # ATTITUDE_WORDS，只是诊断项（metrics 里仍保留 emo_dialogue_ratio），不再进闸门/死气指纹。
            # 换成口癖贴片密度：AI 通用口语贴片 > 0.3/千字 = 口癖告警（密度实测见阶段T回执）。
            "key": "cliche_per_k",
            "detail": f"口癖贴片 {mt.get('cliche_per_k', 0.0)}/千字（要 ≤{q['deai_cliche_per_k_hi']}）"
                      + (f"：命中 {mt.get('cliche_counts')}" if mt.get("cliche_counts") else ""),
            "pass": float(mt.get("cliche_per_k", 0.0)) <= float(q["deai_cliche_per_k_hi"]),
        },
        {
            "key": "non_info_dialogue_lines",
            "detail": f"非信息对白 {mt['non_info_dialogue_lines']} 句（要 ≥{q['deai_non_info_dialogue_lo']}）",
            "pass": mt["non_info_dialogue_lines"] >= int(q["deai_non_info_dialogue_lo"]),
        },
    ]
    rhythm_checks = [
        {
            "key": "para_len_cv",
            "detail": f"段落长度 CV {mt['para_len_cv']}（要 ≥{q['deai_para_cv_lo']}）",
            "pass": mt["para_len_cv"] >= float(q["deai_para_cv_lo"]),
        },
        {
            "key": "short_paragraphs",
            "detail": f"≤{q['deai_short_para_max']}字短段 {mt['short_paragraphs']} 个（要 ≥{q['deai_short_paras_lo']}）",
            "pass": mt["short_paragraphs"] >= int(q["deai_short_paras_lo"]),
        },
        {
            "key": "symbol_density_per_k",
            "detail": f"情绪标点密度 {mt['symbol_per_k']}/千字（要 ≥{q['deai_symbol_per_k_lo']}）",
            "pass": mt["symbol_per_k"] >= float(q["deai_symbol_per_k_lo"]),
        },
        {
            "key": "template_reuse",
            "detail": f"死气模板复读：{mt['template_counts']}（任一 ≥{q['deai_template_reuse_hi']} 即命中）",
            "pass": not mt["template_hit"],
        },
        {
            "key": "ending_hook",
            "detail": f"章末钩子：{'有' if mt['ending_hook'] else '无'}（末段「{mt['ending_text']}」）",
            "pass": bool(mt["ending_hook"]),
        },
    ]
    return {
        "opening_alive": _gate(opening_checks),
        "dialogue_alive": _gate(dialogue_checks),
        "rhythm_alive": _gate(rhythm_checks),
    }


def build_dead_fingerprint(mt: dict, gates: dict) -> list[dict]:
    """死气指纹清单（告警级）：命中 = 像机器在走流程；每条带可算量与修法。"""
    q = QUANT
    tpl_hi = int(q["deai_template_reuse_hi"])
    hit_tpl = {k: v for k, v in (mt["template_counts"] or {}).items() if v >= tpl_hi}
    tpl_detail = (
        "、".join(f"「{k}」×{v}" for k, v in hit_tpl.items())
        if hit_tpl
        else f"最高 {max(mt['template_counts'].values(), default=0)} 次（阈值 {tpl_hi}）"
    )
    return [
        {
            "key": "template_reuse",
            "label": "心理模板复读（先当是…再一想）",
            "hit": bool(mt["template_hit"]),
            "detail": tpl_detail,
            "fix": "删掉模板句，改成人物当下的具体动作或一句原话",
        },
        {
            "key": "low_para_cv",
            "label": "段落长度太平（CV 低）",
            "hit": mt["para_len_cv"] < float(q["deai_para_cv_lo"]),
            "detail": f"段落 CV {mt['para_len_cv']}（下限 {q['deai_para_cv_lo']}）",
            "fix": "长短交错：一段重场面后紧跟一句短段砸节奏",
        },
        {
            "key": "short_paras_low",
            "label": "≤12 字短段太少",
            "hit": mt["short_paragraphs"] < int(q["deai_short_paras_lo"]),
            "detail": f"短段 {mt['short_paragraphs']} 个（下限 {q['deai_short_paras_lo']}）",
            "fix": "每章至少 3 处一句成段的短段（动作/判决/报价）",
        },
        {
            "key": "low_symbol_density",
            "label": "情绪标点密度低",
            "hit": mt["symbol_per_k"] < float(q["deai_symbol_per_k_lo"]),
            "detail": f"！？……—— {mt['symbol_per_k']}/千字（下限 {q['deai_symbol_per_k_lo']}）",
            "fix": "把最重的情绪落到问号/省略号/破折号上，别全用句号铺平",
        },
        {
            # 2026-12-20 阶段T：原 low_attitude（叙述者零态度，态度词<18/千字）撤销——
            # 态度词已降级为中性；换成口癖贴片过密（AI 通用口语贴片是 AI 味本身）。
            "key": "cliche_overuse",
            "label": "口癖贴片过密（AI 通用口语）",
            "hit": float(mt.get("cliche_per_k", 0.0)) > float(q["deai_cliche_per_k_hi"]),
            "detail": f"口癖 {mt.get('cliche_count', 0)} 处 / {mt.get('cliche_per_k', 0.0)} 每千字（上限 {q['deai_cliche_per_k_hi']}）"
                      + ("：" + "、".join(f"「{k}」×{v}" for k, v in (mt.get("cliche_counts") or {}).items())
                         if mt.get("cliche_counts") else ""),
            "fix": "删掉通用口语贴片（你认不认/算谁的/跑不了/两清…），换成这个人物从他自己的生计/处境里长出来的一句原话",
        },
        {
            "key": "opening_flat",
            "label": "前 300 字没活人/反差",
            "hit": not gates["opening_alive"]["pass"],
            "detail": "；".join(gates["opening_alive"]["fails"]) or "通过",
            "fix": "前 300 字内给具名人物 + 具体动作 + 一处反常/一句带脾气的对白",
        },
        {
            "key": "dialogue_flat",
            "label": "对白不是活人话",
            "hit": not gates["dialogue_alive"]["pass"],
            "detail": "；".join(gates["dialogue_alive"]["fails"]) or "通过",
            "fix": "加带情绪的短句、吐槽/反问；让不同角色说话长度不一样",
        },
        {
            "key": "no_ending_hook",
            "label": "章末没有钩子",
            "hit": not mt["ending_hook"],
            "detail": f"末段「{mt['ending_text']}」",
            "fix": "末句停在反转/疑问/揭露或一个具体动作上，不用氛围意象收束",
        },
    ]


def _style_fails(mt: dict) -> list[str]:
    """量化契约违例（QUANT 单一来源；与 gate/质检同一套数）。"""
    q = QUANT
    fails: list[str] = []
    if mt["dialogue_han"] < int(q["dialogue_han_lo"]):
        fails.append(f"对白汉字 {mt['dialogue_han']} < {q['dialogue_han_lo']}")
    if mt["para_median"] > int(q["para_median_max"]):
        fails.append(f"段长中位 {mt['para_median']} > {q['para_median_max']}")
    if mt["para_longest"] > int(q["para_longest_max"]):
        fails.append(f"最长段 {mt['para_longest']} > {q['para_longest_max']}")
    if mt["exclamation"] > int(q["exclamation_max"]):
        fails.append(f"感叹号 {mt['exclamation']} > {q['exclamation_max']}")
    return fails


def pick_band(score: float) -> dict:
    """分数分档：QUANT['deai_bands'] 从高到低匹配（阈值只写那一处）。"""
    for b in QUANT["deai_bands"]:
        if score >= b["min"]:
            return b
    return QUANT["deai_bands"][-1]


# ---------------------------------------------------------------------------
# 3) 合成报告
# ---------------------------------------------------------------------------

def analyze(text: str) -> dict:
    """本地检测主入口：纯函数，detect 与 rewrite 复检共用同一份计算。"""
    han = hanzi_count(text)
    if not text.strip() or han == 0:
        return {"ok": True, "available": False, "reason": "本章还没有正文"}

    paragraphs, hits_total = scan_paragraphs(text)
    mt = collect_metrics(text)
    gates = build_gates(mt)
    dead_items = build_dead_fingerprint(mt, gates)
    dead_hits = sum(1 for d in dead_items if d["hit"])
    style_fails = _style_fails(mt)

    density = hits_total / han * 1000
    # 口径（阶段T 核实）：deai_words 权重 0.4 只扫 AI_TONE_WORDS（AI 腔词表：仿佛/微微/缓缓…），
    # **不是** ATTITUDE_WORDS，因此保留 0.4 不变；口癖贴片（AI_CLICHE_PHRASES）走
    # dead_fingerprint 的 cliche_overuse 项（0.4 死气分权重）+ alive_check 的 P2 口癖告警。
    word_score = min(100.0, density / float(QUANT["deai_words_per_k_full"]) * 100)
    dead_score = 100.0 * dead_hits / max(len(dead_items), 1)
    style_score = 100.0 * len(style_fails) / 4
    w = QUANT["deai_weights"]
    score = int(round(
        w["words"] * word_score + w["dead"] * dead_score + w["style"] * style_score
    ))
    score = max(0, min(100, score))
    band = pick_band(score)

    return {
        "ok": True,
        "available": True,
        "chars": han,
        "score": score,
        "band": band["label"],
        "band_key": band["key"],
        "components": {
            "word_score": round(word_score, 1),
            "word_density_per_k": round(density, 2),
            "hits": hits_total,
            "dead_score": round(dead_score, 1),
            "dead_hits": dead_hits,
            "dead_total": len(dead_items),
            "style_score": round(style_score, 1),
            "style_fails": style_fails,
            "weights": w,
        },
        "paragraphs": paragraphs,
        "metrics": mt,
        "gates": gates,
        "dead_fingerprint": dead_items,
        "thresholds": {
            "bands": QUANT["deai_bands"],
            "deai_opening_han": QUANT["deai_opening_han"],
            "deai_para_cv_lo": QUANT["deai_para_cv_lo"],
            "deai_short_paras_lo": QUANT["deai_short_paras_lo"],
            "deai_symbol_per_k_lo": QUANT["deai_symbol_per_k_lo"],
            "deai_emo_dialogue_ratio_lo": QUANT["deai_emo_dialogue_ratio_lo"],
            "deai_non_info_dialogue_lo": QUANT["deai_non_info_dialogue_lo"],
            "deai_template_reuse_hi": QUANT["deai_template_reuse_hi"],
            "deai_attitude_per_k_lo": QUANT["deai_attitude_per_k_lo"],
            "deai_cliche_per_k_hi": QUANT["deai_cliche_per_k_hi"],
        },
        "note": DEAI_NOTE,
    }


def compare_reports(before: dict, after: dict) -> dict:
    """复检并排对比：分数/分档/命中词/红线段落。"""
    b_words = {w["word"] for p in before.get("paragraphs", []) for w in p["words"]}
    a_words = {w["word"] for p in after.get("paragraphs", []) for w in p["words"]}
    return {
        "score_before": before["score"],
        "score_after": after["score"],
        "delta": after["score"] - before["score"],
        "band_before": before["band"],
        "band_after": after["band"],
        "improved": after["score"] < before["score"],
        "hits_before": before["components"]["hits"],
        "hits_after": after["components"]["hits"],
        "dead_hits_before": before["components"]["dead_hits"],
        "dead_hits_after": after["components"]["dead_hits"],
        "red_paragraphs_before": len(before.get("paragraphs", [])),
        "red_paragraphs_after": len(after.get("paragraphs", [])),
        "words_fixed": sorted(b_words - a_words),
        "words_left": sorted(a_words),
        "chars_before": before["chars"],
        "chars_after": after["chars"],
    }


# ---------------------------------------------------------------------------
# 4) 检测历史（落 evidence/*.jsonl，读回校验 T3）
# ---------------------------------------------------------------------------

def history_path(root: str | Path, chapter: int) -> Path:
    """返回指定章去 AI 味历史记录的 jsonl 路径。"""
    return Path(root) / "evidence" / f"deai_第{int(chapter):02d}章_history.jsonl"


def read_history(root: str | Path, chapter: int, limit: int | None = None) -> list[dict]:
    """读取去 AI 味历史记录，最新在前，最多 limit 条。"""
    p = history_path(root, chapter)
    if not p.is_file():
        return []
    rows: list[dict] = []
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict):
            rows.append(rec)
    rows.reverse()  # 最新在前
    n = int(limit if limit is not None else QUANT["deai_history_max"])
    return rows[:n]


def make_history_record(report: dict, *, chapter: int, source: str, via: str) -> dict:
    """由检测报告构造一条历史记录字典。"""
    return {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "chapter": int(chapter),
        "via": via,
        "source": source,
        "score": report["score"],
        "band": report["band"],
        "band_key": report["band_key"],
        "chars": report["chars"],
        "hits": report["components"]["hits"],
        "dead_hits": report["components"]["dead_hits"],
    }


def append_history(root: str | Path, chapter: int, record: dict) -> list[dict]:
    """追加一条并读回校验（T3：落盘必须读回来确认），返回最新 history。"""
    p = history_path(root, chapter)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")
    raw = p.read_text(encoding="utf-8").splitlines()
    last = raw[-1] if raw else ""
    if json.loads(last) != json.loads(line):
        raise RuntimeError("deai 检测历史写入后读回不一致")
    return read_history(root, chapter)