"""LLM 口径量化：文风指标、漂移检测、给质检看的事实清单与汉字字数（单一来源 style_library.QUANT）。"""
from __future__ import annotations

from typing import Any

def detect_style_drift(draft_text: str, baseline: dict) -> list[dict]:
    """文风漂移检测（2026-12-09 新增，缺口 #14）。

    和「对阈值」不同：这里比的是**本草稿 vs 本书前文均值**，看的是"是不是换了个人在写"。
    baseline 来自 production._prev_prose_fingerprint（第 2 章起才有）。

    返回 issues 列表（可直接塞进质检结果），无漂移时返回空列表。
    """
    import re as _re
    if not baseline:
        return []

    body = _re.sub(r"^---\n.*?\n---\n", "", draft_text or "", flags=_re.S)

    def han(x: str) -> int:
        """统计字符串中的汉字个数。"""
        return len(_re.findall(r"[\u4e00-\u9fff]", x))

    total = han(body)
    if total < 100:
        return []

    sents = [s.strip() for s in _re.split(r"[。！？…]", body) if han(s) > 0]
    slens = sorted(han(s) for s in sents)
    paras = [x.strip() for x in body.split("\n") if x.strip()]
    plens = sorted(han(x) for x in paras if han(x) > 0)
    quotes = _re.findall(r"[“「]([^”」]{1,400})[”」]", body)
    dlg = sum(han(q) for q in quotes)
    now = {
        "sent_median": slens[len(slens) // 2] if slens else 0,
        "para_median": plens[len(plens) // 2] if plens else 0,
        "dialogue_ratio": round(dlg / total * 100, 1),
        "exclamation": body.count("！") + body.count("!"),
    }

    issues: list[dict] = []

    def add(kind: str, cur, base, why: str, level: str = "P2"):
        """向问题列表追加一条文风量化漂移告警。"""
        issues.append({
            "level": level,
            "type": "文风量化",
            "quote": "",
            "why": f"{kind}漂移：本章 {cur}，前文均值 {base:.0f}。{why}",
            "fix": f"按前文区间调整（目标是回到 {base:.0f} 附近），不要建立新的写法习惯",
        })

    b = baseline
    # 句长漂移：偏离 40% 以上
    if b.get("sent_median") and now["sent_median"]:
        d = abs(now["sent_median"] - b["sent_median"]) / b["sent_median"]
        if d > 0.40:
            add("句长中位", f"{now['sent_median']} 字", b["sent_median"],
                "句子忽长忽短会让读者觉得换了个人在写。")
    # 段长漂移：偏离 50% 以上
    if b.get("para_median") and now["para_median"]:
        d = abs(now["para_median"] - b["para_median"]) / b["para_median"]
        if d > 0.50:
            add("段长中位", f"{now['para_median']} 字", b["para_median"],
                "段落节奏变了，读者会感到读起来不像同一本书。")
    # 对白占比漂移：绝对差 >12 个百分点
    if b.get("dialogue_ratio"):
        d = abs(now["dialogue_ratio"] - b["dialogue_ratio"])
        if d > 12:
            add("对白占比", f"{now['dialogue_ratio']}%", b["dialogue_ratio"],
                "对白比例突变是最明显的文风漂移信号。")

    return issues


def measure_style(text: str) -> dict[str, Any]:
    """确定性算出文风量化指标（不靠模型自带的感觉）。

    为什么必须代码算：模型自己数不准汉字数和对白占比，
    让它"自己判断对白够不够"等于没检查（AGENTS T1：不能靠 AI 自觉）。
    """
    import re as _re

    body = _re.sub(r"^---\n.*?\n---\n", "", text or "", flags=_re.S)

    def han(s: str) -> int:
        """统计字符串中的汉字个数。"""
        return len(_re.findall(r"[\u4e00-\u9fff]", s))

    total = han(body)
    quotes = _re.findall(r"[“「]([^”」]{1,400})[”」]", body)
    dlg = sum(han(q) for q in quotes)
    paras = [p.strip() for p in body.split("\n") if p.strip()]
    lens = sorted(han(p) for p in paras if han(p) > 0)
    return {
        "han": total,
        "dialogue_han": dlg,
        "dialogue_ratio": round(dlg / total * 100, 1) if total else 0.0,
        "dialogue_lines": len(quotes),
        "paragraphs": len(lens),
        "para_median": lens[len(lens) // 2] if lens else 0,
        "para_longest": lens[-1] if lens else 0,
        "exclamation": body.count("！") + body.count("!"),
    }


def format_measure(m: dict[str, Any]) -> str:
    """把量化结果写成给质检看的事实清单。

    ⚠ 口径单一来源：全部从 style_library.QUANT 取，不在这里另写一套数字。
    （2026-12-09 踩过：契约写 2200–2600、质检判 2200–2800，模型按契约写却被判超标/漏判）
    """
    from server.prompting.style_library import QUANT

    lo, hi = 40, 55
    ratio = m["dialogue_ratio"]
    dh_lo, dh_hi = QUANT["dialogue_han_lo"], QUANT["dialogue_han_hi"]
    dlg = m["dialogue_han"]
    # 绝对量优先：模型看百分比要做除法，看"对白汉字够不够"是直接可数的。
    if dlg < dh_lo:
        d_verdict = f"**低于下限，必须补对话**（还差 {dh_lo - dlg} 字）"
    elif dlg > dh_hi:
        d_verdict = f"高于上限（多了 {dlg - dh_hi} 字），可删冗余寒暄"
    else:
        d_verdict = "达标"

    ratio_note = "达标" if lo <= ratio <= hi else ("偏低" if ratio < lo else "偏高")

    w_lo, w_hi = QUANT["chapter_words_lo"], QUANT["chapter_words_hi"]
    han = m["han"]
    w_verdict = "达标" if w_lo <= han <= w_hi else ("**低于下限，要补场面**" if han < w_lo else "**高于上限，要删重复与无效描写（先删叙述，别删对白）**")

    pm, pl = QUANT["para_median_max"], QUANT["para_longest_max"]
    ex = QUANT["exclamation_max"]
    return "\n".join([
        f"- **对白汉字：{dlg} 字**（硬指标 {dh_lo}–{dh_hi}）→ {d_verdict}",
        f"- 对白占比：{ratio}%（参考值 {lo}–{hi}%，{ratio_note}；占比受字数影响，**以绝对量为准**）",
        f"- 对白句数：{m['dialogue_lines']}",
        f"- 全章汉字：{han}（要求 {w_lo}–{w_hi}）→ {w_verdict}",
        f"- 段落数：{m['paragraphs']}",
        f"- **段长中位：{m['para_median']} 字**（要求 ≤{pm}）→ {'达标' if m['para_median'] <= pm else '**超标**'}",
        f"- **最长段：{m['para_longest']} 字**（要求 ≤{pl}）→ {'达标' if m['para_longest'] <= pl else '**超标**'}",
        f"- 感叹号：{m['exclamation']}（要求 ≤{ex}）→ {'达标' if m['exclamation'] <= ex else '**超标**'}",
    ])



def word_count(text: str) -> int:
    """汉字数（只数 CJK，不含标点/空白）。

    2026-12-13：原为 len(去空白)，标点被算成字，与 QUANT/机检口径打架；
    同一章 2749 汉字会报 3226，修复轮据此反复删改越修越长。
    """
    from server.prompting.style_library import hanzi_count

    return hanzi_count(text)
