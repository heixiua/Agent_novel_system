"""一键开书：从零生成书级材料 + 第 1 章章纲卡，再调用现有章节生成链路写第 1 章。

2026-12-14 安全重构：材料生成与校验拆到 book_bootstrap_content.py；
本文件只保留任务编排 run()，并原样 re-export 原有名字，调用方不用改。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from lib.db import get_session_factory
from lib.models import Book, User
from server.prompting.registry import get_prompt
from server.prompting.style_library import read_style_contract, render_style_contract
from server.services import llm_service
from server.services.node_runner import (
    node_retry_limit,
    persist_node_retries,
    run_node_with_retry,
)
from server.services.book_consistency import (
    BIG_PAYOFF_MAX_GAP,
    P1,
    _check_arc_coverage,
    _check_chapter_mentions,
    _parse_arcs,
    check_card_hook,
    check_chapter1_design,
    check_tone_leaks,
    format_issues,
    main_chapter_positions,
    payoff_chapter_positions,
    validate_book_consistency,
)

from server.services.book_bootstrap_content import (
    _CARD_REQUIRED,
    _FORESHADOW_REQUIRED,
    _STORY_LINES,
    _STORY_REQUIRED,
    _STORY_REQUIRED_EXTENDED,
    _STORY_ROLES,
    _WORLD_BLOCKS,
    _append_card_foreshadows,
    _append_foreshadows,
    _as_list,
    _book_json,
    _brief,
    _cast_md,
    _characters_json,
    _check_foreshadow,
    _check_graph_forces,
    _check_graph_places,
    _check_graph_power,
    _check_sections,
    _check_storyline,
    _check_suspense,
    _foreshadow_json,
    _foreshadow_md,
    _han_count,
    _has_five_stage_foreshadow,
    _items_json,
    _locations_json,
    _normalize_card,
    _normalize_core,
    _normalize_graph,
    _normalize_world,
    _parse_foreshadow_text,
    _parse_storyline_text,
    _parse_suspense_text,
    _parse_world_text,
    _pick,
    _require,
    _require_fields,
    _roles_md,
    _save_raw,
    _section_body,
    _seed_blocked_chapter,
    _setting_md,
    _storyline_markdown,
    _text,
    _write_verified,
    check_world_era_naming,
    foreshadow_for_chapter,
    write_card,
    write_core,
    write_foreshadow,
    write_numbers_skeleton,
    write_storyline,
    write_suspense,
    write_world,
)



_SLUG_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")

# 阶段I：第 1 卷卷纲独立成 prompt，分 6 次调用（骨架 ①②③ 一次 + ④⑤⑥⑦⑧ 各一次）。
# 阈值/段结构常量只在这里一处定义（单一来源）；测试直接 import 这些常量。
VOLUME_OUTLINE_SECTIONS = (
    "## 〇、卷契约与对标回看",
    "## 一、卷级核心问题（八项）",
    "## 二、卷内章位表（逐章一行）",
    "## 三、阶段设计（四阶段）",
    "## 四、卷纲→章纲接口（四块×九项）",
    "## 五、群像背景声音",
    "## 六、本卷严禁提前释放的底牌",
    "## 七、写手硬口径",
)
VOLUME_OUTLINE_MIN_HAN = 3000
VOLUME_CHAPTERS_DEFAULT = 40
_VOLUME_PARTS: tuple[tuple[str, str, str], ...] = (
    ("skeleton", "〇卷契约与对标回看 + 一卷级核心问题（八项） + 二卷内章位表（逐章一行）",
     "一次写前三段，卷内章位表必须逐章一行、恰好覆盖全卷章数"),
    ("stage_design", "三阶段设计（四阶段）",
     "按章位表把全卷分成四个连续阶段，每阶段写满核心目标/推进的线/释放的信息/阶段末悬念状态/阶段末衔接问题/本段不写的"),
    ("interface", "四卷纲→章纲接口（四块×九项）",
     "为四个阶段各写一个接口块，每块写满 9 项，窗口与阶段完全对齐"),
    ("voices", "五群像背景声音",
     "写 5 人表格：声音｜在哪出没｜口头禅｜固定动作"),
    ("cards", "六本卷严禁提前释放的底牌",
     "写 6 条“只许露 X、不许出现 Y”，标明适用章段，与总纲终局储备一致"),
    ("rules", "七写手硬口径",
     "写 8–12 条可检查的写手硬口径，覆盖年龄/数字账/章末纪律/每3-4章动账/视角/毒舌边界/七人记忆点"),
)


def _volume_chapter_count(book) -> int:
    """按目标字数估第 1 卷章数（默认 40 章；12–40 章封顶），只用于卷纲规格。"""
    tw = int(getattr(book, "target_words", 0) or 0)
    if tw <= 0:
        return VOLUME_CHAPTERS_DEFAULT
    return max(12, min(VOLUME_CHAPTERS_DEFAULT, round(tw / 2500)))


def _strip_code_fence(text: str) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    t = re.sub(r"^```[A-Za-z0-9_-]*\s*\n?", "", t)
    t = re.sub(r"\n?```\s*$", "", t)
    return t.strip()


def _correction_block(correction: str, prev_raw: str = "", *, limit: int = 3000,
                      tail: str = "只输出修正后的完整结果，不要解释。") -> str:
    """拼自修复提示块：上次输出（供对照）+ correction 纠偏提示 + 输出要求。"""
    out = "\n\n## 上次输出不合格（只修下面列出的问题）\n" + str(correction or "").strip()
    if prev_raw:
        out += "\n\n## 上次输出（供对照，不要照抄错误）\n" + str(prev_raw)[:limit]
    return out + "\n\n" + tail


def _json_invalid_correction(raw_text: str, fields: str, extra: str = "") -> str:
    """拼 JSON 不合法纠偏：上次输出前 200 字 + 必须输出合法 JSON + 只含字段清单。"""
    head = str(raw_text or "").strip()[:200]
    lines = [
        "上次输出前 200 字：" + (head or "（空）"),
        f"必须输出合法 JSON（只输出一个 JSON 对象，不要代码围栏、不要解释），只含字段：{fields}。",
    ]
    if extra:
        lines.append(extra)
    return "\n".join(lines)


def _core_correction(exc: Exception, raw_text: str) -> str:
    """拼核心卡纠偏：JSON 不合法（前 200 字 + 字段清单）。"""
    return _json_invalid_correction(
        raw_text,
        "title、logline、themes（数组）、setting、protagonist（name、identity、want、flaw、voice）",
    )


def _cast_correction(exc: Exception, raw_text: str) -> str:
    """拼角色卡纠偏：JSON 不合法（前 200 字+字段清单）或 characters 缺失/不是数组。"""
    msg = str(exc)
    if "characters" in msg and "JSON" not in msg:
        return (
            f"上次输出不合格：{msg}\n"
            "characters 必须是固定 7 个角色的非空数组（主角必须在第一位，每人 name/role/description/voice 齐全）；"
            "chapter_seed 必须含 opening_event / chapter_question / ending_hook。"
        )
    return _json_invalid_correction(
        raw_text,
        "characters（固定 7 个角色的数组，主角第一，每人含 name/role/description/voice 等字段）、"
        "chapter_seed（opening_event、chapter_question、ending_hook）",
    )


_WORLD_KEY_BLOCK = {
    "worldview_md": "世界观设定", "canon_md": "口径表", "outline_md": "总纲",
    "volume_md": "卷纲", "arc_md": "卷弧", "clock_md": "时间线", "price_md": "价目与道具",
}
_WORLD_ARC_SAMPLE = (
    "<<<卷弧>>>\n# 第 1 卷卷弧\n"
    "### 弧1：弧名（第1–14章）\n- 弧内节拍：……；……；……\n- 时间带：……\n- 必须回收：……\n- 弧末钩子：……\n"
    "### 弧2：弧名（第15–28章）\n- 弧内节拍：……；……；……\n- 时间带：……\n- 必须回收：……\n- 弧末钩子：……\n"
    "（至少两节 `### 弧N：…`，合计 ≥100 汉字）"
)


def _check_world_arc_heads(arc_md: str) -> None:
    """卷弧弧界格式机检（与 book_consistency._check_arc_coverage 同口径），不合法抛 ValueError。"""
    if not _parse_arcs(arc_md or ""):
        raise ValueError("未识别到卷弧弧界（要求 `### 弧N：弧名（第X–Y章）`）")


def _validate_world_consistency(world_pkg: dict, chapter_count: int) -> list[dict]:
    """书级材料一致性前置机检（复用 book_consistency 同口径）：卷弧覆盖 + 总纲/卷纲章号范围，返回 P1 issues。"""
    n = max(1, int(chapter_count or 1))
    issues: list[dict] = []
    stats: dict = {"chapter_count": n}
    _check_arc_coverage(str((world_pkg or {}).get("arc_md") or ""), n, issues, stats)
    _check_chapter_mentions(
        str((world_pkg or {}).get("outline_md") or ""),
        str((world_pkg or {}).get("volume_md") or ""),
        n, issues, stats,
    )
    return [i for i in issues if i.get("level") == P1]


def _world_consistency_error(issues: list[dict]) -> ValueError:
    """把书级一致性 P1 issues 包成带明细的 ValueError（issues 挂在 err.issues 供纠偏取结构化字段）。"""
    err = ValueError("书级材料一致性机检未通过（P1）：" + format_issues(issues, limit=10))
    err.issues = issues  # type: ignore[attr-defined]
    return err


def _chapter_oob_correction(issues: list[dict], chapter_count: int) -> str:
    """章号越界定点纠偏（总纲/卷纲）：列超界章号 + 合法范围 1..N + 改成范围内章号。"""
    n = max(1, int(chapter_count or 1))
    labels = {"outline": "总纲", "volume": "卷纲"}
    parts: list[str] = []
    for i in issues:
        d = i.get("detail") or {}
        src = labels.get(str(i.get("source") or ""), "书级材料")
        nums = d.get("chapters") or []
        nums_txt = "、".join(f"第{x}章" for x in nums) if nums else "（见上）"
        parts.append(
            f"书级材料一致性机检不通过（P1）：{src}出现{nums_txt}超出 1..{n}，改成范围内章号（1..{n}）；"
            f"所有「第N章」的 N 必须是 1–{n} 的整数，后续卷的章号不要写进总纲/卷纲"
        )
    return "；".join(parts)


def _world_consistency_correction(issues: list[dict], chapter_count: int, raw_text: str = "") -> str:
    """书级一致性前置机检定点纠偏：按 issue 类型列弧号/弧段/章号/合法范围与改法 + 格式示例 + 上次输出前 200 字。"""
    n = max(1, int(chapter_count or 1))
    labels = {"outline": "总纲", "volume": "卷纲"}
    arc_related = False
    parts: list[str] = []
    for i in issues:
        code = str(i.get("code") or "")
        d = i.get("detail") or {}
        if code == "arc_missing":
            arc_related = True
            parts.append("未识别到卷弧弧界（要求 `### 弧N：弧名（第X–Y章）`）；每条弧标题行必须逐字符合该格式，如 `### 弧1：弧名（第1–14章）`")
        elif code == "arc_range_invalid":
            arc_related = True
            parts.append(
                f"弧{d.get('arc')} 章界须在 1..{n}，你写的 {d.get('start')}–{d.get('end')} 越界"
                f"（起点 ≥1、终点 ≥起点、终点 ≤{n}）；把该弧章界改成 1..{n} 内且首尾相接"
            )
        elif code == "arc_chapter_gap":
            arc_related = True
            frm, to = d.get("from"), d.get("to")
            if d.get("next_arc") is not None:
                parts.append(
                    f"卷弧须从第1章连续覆盖到第{n}章，缺第 {frm}–{to} 章（弧{d.get('next_arc')}从第{int(to) + 1}章起）；"
                    f"把该弧起点改成第{frm}章或补上缺的弧，让相邻弧首尾相接"
                )
            else:
                parts.append(
                    f"卷弧须从第1章连续覆盖到第{n}章，缺第 {frm}–{to} 章（只覆盖到第{int(frm) - 1}章）；"
                    f"把最后一弧的终点延到第{n}章"
                )
        elif code == "arc_chapter_overlap":
            arc_related = True
            parts.append(
                f"弧{d.get('arc')} 与前一弧在第 {d.get('from')}–{d.get('to')} 章重叠，改首尾相接"
                f"（弧{d.get('arc')}的起点应为上一弧终点+1，重叠章只能归一条弧）"
            )
        elif code == "chapter_out_of_range":
            src = labels.get(str(i.get("source") or ""), "书级材料")
            nums = d.get("chapters") or []
            nums_txt = "、".join(f"第{x}章" for x in nums) if nums else "（见上）"
            parts.append(
                f"{src}出现{nums_txt}超出 1..{n}，改成范围内章号（1..{n}）；"
                f"所有「第N章」的 N 必须是 1–{n} 的整数，后续卷的章号不要写进总纲/卷纲"
            )
        else:
            parts.append(format_issues([i]))
    lines = ["书级材料一致性机检未通过（P1）："]
    lines.extend(f"- {p}。" for p in parts)
    if arc_related:
        lines.append("卷弧每条弧的标题行必须逐字符合 `### 弧N：弧名（第X–Y章）`；卷弧格式示例：\n" + _WORLD_ARC_SAMPLE)
    lines.append("只改上面点名的问题，其余块内容与格式保持不变；输出完整七块书级材料（<<<世界观设定>>> … <<<END>>>），不要解释。")
    head = str(raw_text or "").strip()[:200]
    if head:
        lines.append("上次输出前 200 字：" + head)
    return "\n".join(lines)


def _world_retry_correction(exc: Exception, raw_text: str, chapter_count: int) -> str:
    """world 节点纠偏入口：带结构化 issues 的一致性错误走定点纠偏，其余（缺块/缺节/弧界格式）走 _world_correction。"""
    issues = getattr(exc, "issues", None)
    if isinstance(issues, list) and issues:
        return _world_consistency_correction(issues, chapter_count, raw_text)
    return _world_correction(exc, raw_text)


def _world_correction(exc: Exception, raw_text: str) -> str:
    """拼世界观纠偏：缺字段列缺失块名+格式示例，缺节/过短列硬要求，带上次输出前 200 字。"""
    msg = str(exc)
    lines = [f"上次输出不合格：{msg}"]
    m = re.search(r"缺字段：(\w+)", msg)
    if m and m.group(1) in _WORLD_KEY_BLOCK:
        key = m.group(1)
        block = _WORLD_KEY_BLOCK[key]
        lines.append(
            f"缺的是 <<<{block}>>> 这一块（字段 {key}）。必须按顺序输出各块纯文本，分隔符独占一行："
            "<<<世界观设定>>>、<<<口径表>>>、<<<总纲>>>、<<<卷弧>>>、<<<时间线>>>、<<<价目与道具>>>，最后 <<<END>>>。"
        )
        if key == "arc_md":
            lines.append("卷弧格式示例：\n" + _WORLD_ARC_SAMPLE)
        elif key == "worldview_md":
            lines.append("世界观必须含七节：## 一、力量体系 … ## 七、开篇切入点（每节写满）。")
        elif key == "outline_md":
            lines.append("总纲必须含七节：## 一、一句话卖点 … ## 七、写作硬约束（每节写满）。")
        elif key == "canon_md":
            lines.append("口径表必须是 Markdown 表格：| 类别 | 口径 | 说明 |，≥8 行数据。")
    elif "块分隔符" in msg:
        lines.append(
            "必须按顺序输出各块纯文本：<<<世界观设定>>>、<<<口径表>>>、<<<总纲>>>、<<<卷弧>>>、<<<时间线>>>、<<<价目与道具>>>，"
            "最后 <<<END>>>；分隔符独占一行，块内不要写 JSON。"
        )
    elif "弧界" in msg or "弧N" in msg or "弧1" in msg:
        lines.append(
            "卷弧的每一条弧，标题行必须逐字符合 `### 弧N：弧名（第X–Y章）`（半角数字 + 全角冒号 + 全角括号写章界，"
            "例：`### 弧1：分家的代价（第1–14章）`）；弧界从第 1 章起首尾相接覆盖到最后一章，"
            "不能写成 `## 第一弧` 或漏掉（第X–Y章）。卷弧格式示例：\n" + _WORLD_ARC_SAMPLE
        )
    elif "缺节" in msg:
        lines.append(
            "缺的节标题必须原样照抄 prompt 列出的标题：世界观七节（## 一、力量体系 … ## 七、开篇切入点）、"
            "总纲七节（## 一、一句话卖点 … ## 七、写作硬约束）、时间线（## 故事起点 / ## 已知信息边界）、"
            "价目与道具（## 一、价目表 / ## 二、道具清单）。"
        )
    elif "卷弧" in msg:
        lines.append("卷弧格式示例：\n" + _WORLD_ARC_SAMPLE)
    elif "口径表" in msg:
        lines.append("口径表格式示例：\n| 类别 | 口径 | 说明 |\n|---|---|---|\n| 时间锚 | 三月初三卯时开门 | 逐章沿用 |\n（≥8 行数据）")
    elif "过短" in msg:
        lines.append("各块汉字下限：世界观设定 ≥400、口径表 ≥120、总纲 ≥250、卷弧 ≥100，写满再输出。")
    else:
        lines.append("必须输出合法纯文本世界观（<<<世界观设定>>> … <<<END>>>），不要解释。")
    head = str(raw_text or "").strip()[:200]
    if head:
        lines.append("上次输出前 200 字：" + head)
    return "\n".join(lines)


def _roster_names(core: dict) -> list[str]:
    """角色表全部人名（主角 + characters，保序去重）。"""
    names: list[str] = []
    p = (core or {}).get("protagonist")
    if isinstance(p, dict) and _text(p.get("name")):
        names.append(_text(p.get("name")))
    for c in (core or {}).get("characters") or []:
        n = _text(c.get("name")) if isinstance(c, dict) else _text(c)
        if n and n not in names:
            names.append(n)
    return names


def _name_typo_correction(issues: list[dict], core: dict) -> str:
    """人名错字定点纠偏：列角色表人名 + 你写的 X 不在其中 + 改成逐字一致的最近名。"""
    roster = _roster_names(core)
    roster_txt = "、".join(roster) or "（空）"
    parts: list[str] = []
    other: list[dict] = []
    for i in issues:
        if i.get("code") == "name_typo":
            d = i.get("detail") or {}
            wrong = str(d.get("found") or "")
            right = str(d.get("expected") or "")
            parts.append(
                f"角色表人名：{roster_txt}；你写的「{wrong}」不在其中，改成逐字一致的最近名「{right}」（全文统一用角色表原名，不许改字）。"
            )
        else:
            other.append(i)
    if other:
        parts.append(format_issues(other))
    return "骨架一致性机检不通过：" + "；".join(parts)


def _storyline_correction(exc: Exception, raw_text: str) -> str:
    """拼故事线纠偏：具体校验错误 + 四线分隔符/必填字段/合法 role + 上次输出前 200 字。"""
    need = "、".join(_STORY_REQUIRED_EXTENDED)
    lines = [
        f"上次输出不合格：{exc}",
        f"必须输出四个块：<<<{'>>>、<<<'.join(_STORY_LINES)}>>>，每块块头第一行写 `读者主问题: ……？`；"
        f"每个节点 `### 线名/NN｜标题` 下用 `- key: value` 写全：{need}；"
        f"role 只能 {'/'.join(_STORY_ROLES)}；expected_payoff 写 `第X章·小兑现` 或 `第X章·大兑现`；touches 至少跨一条别的线。",
    ]
    head = str(raw_text or "").strip()[:200]
    if head:
        lines.append("上次输出前 200 字：" + head)
    return "\n".join(lines)


def _suspense_correction(exc: Exception, raw_text: str) -> str:
    """拼悬念地图纠偏：四块分隔符 + 信息表 7 列 ≥6 条 + 上次输出前 200 字。"""
    lines = [
        f"上次输出不合格：{exc}",
        "必须按顺序输出四块：<<<信息表>>>、<<<倒叙用法>>>、<<<读者的钟>>>、<<<阶段扣留清单>>>，最后 <<<END>>>；"
        "信息表是 7 列（id + 6 字段）Markdown 表格、6–20 条数据行，reader_gap 列不许空，"
        "forces_action 列写清谁因此改变了什么决定（≥6 字）。",
    ]
    head = str(raw_text or "").strip()[:200]
    if head:
        lines.append("上次输出前 200 字：" + head)
    return "\n".join(lines)


def _foreshadow_correction(exc: Exception, raw_text: str) -> str:
    """拼伏笔纠偏：两块分隔符 + 五段必填/us 两处/discipline 禁令 + 上次输出前 200 字。"""
    lines = [
        f"上次输出不合格：{exc}",
        "必须输出 <<<伏笔列表>>> 与 <<<不许埋伏>>> 两块（结束 <<<END>>>）；每条 `### F00N｜名称` 下用 `- key: value` 写全："
        f"{'、'.join(_FORESHADOW_REQUIRED)}；use 至少 2 处（用 ｜ 分隔且作用不同）；recover ≥20 字；"
        "reader_feel ≥15 字；discipline 必须含「不许/不得/禁止」。",
    ]
    head = str(raw_text or "").strip()[:200]
    if head:
        lines.append("上次输出前 200 字：" + head)
    return "\n".join(lines)


def _card_correction(exc: Exception, raw_text: str, structure: str = "full") -> str:
    """拼章纲卡纠偏：JSON 不合法（前 200 字+字段清单）或五节结构缺节/空节。

    阶段AI：structure=minimal 时第一节标题按「1 件事」纠偏，并提醒第 5 节逐字写规则前置句。
    """
    from server.services.structure_mode import MINIMAL_RULE_ANCHOR, is_minimal
    from server.services.book_bootstrap_content import card_required

    minimal = is_minimal(structure)
    msg = str(exc)
    heads = "；".join(card_required(structure))
    first_head = "本章必发生的 1 件事" if minimal else "本章必发生的 3 件事"
    rule_note = (f"第 5 节第一句必须逐字写「{MINIMAL_RULE_ANCHOR}」；" if minimal else "")
    if "JSON" not in msg:
        return (
            f"上次输出不合格：{msg}\n"
            f"chapter_title 必填；chapter_card_md 必须含五个二级标题且每节有正文：{heads}；{rule_note}"
            "chapter_cast 是对象数组（name/level/purpose）；foreshadows 是数组。\n"
            "上次输出前 200 字：" + (str(raw_text or "").strip()[:200] or "（空）")
        )
    return _json_invalid_correction(
        raw_text,
        f"chapter_title、chapter_card_md（必须含五节：{first_head} / 必须扣留（信息边界） / 章末钩子 / "
        f"视角与 POV 不知道什么 / 给写手的口气与拍感）、chapter_cast（数组：name/level/purpose）、foreshadows（数组）"
        + (f"；第 5 节第一句逐字写「{MINIMAL_RULE_ANCHOR}」" if minimal else ""),
    )


def _merge_volume_parts(parts: list[str]) -> str:
    """合并 6 段卷纲：骨架带总标题，其余段只保留各自的二级标题正文。"""
    if not parts:
        return ""
    skeleton = parts[0].strip()
    if "# 第 1 卷卷纲" not in skeleton:
        skeleton = "# 第 1 卷卷纲\n\n" + skeleton
    out = [skeleton]
    for p in parts[1:]:
        body = re.sub(r"^#\s*第\s*1\s*卷卷纲\s*\n+", "", p.strip())
        out.append(body.strip())
    return "\n\n".join(x for x in out if x).rstrip() + "\n"


def _volume_outline_problem(text: str) -> str:
    """卷纲确定性机检：八段齐全 + 汉字下限（不靠模型自觉）。"""
    t = (text or "").strip()
    if not t:
        return "卷纲为空"
    missing = [h for h in VOLUME_OUTLINE_SECTIONS if h not in t]
    if missing:
        return "卷纲缺段：" + "、".join(missing)
    n = _han_count(t)
    if n < VOLUME_OUTLINE_MIN_HAN:
        return f"卷纲汉字数 {n} < {VOLUME_OUTLINE_MIN_HAN}"
    return ""


def _generate_volume_outline(book, core: dict, world: dict, style_contract: str,
                             premise: str, writer_model: str, hooks, on_retry=None) -> dict:
    """阶段I：独立 prompt 分 6 次调用生成第 1 卷卷纲，合并后确定性校验；失败段带纠偏同段重试。"""
    chapter_count = _volume_chapter_count(book)
    # 阶段I2：节点编号与大兑现章位由代码确定（T1），prompt 只负责照抄，
    # 避免模型在 40 行表里自己数错 主线/支线/大兑现间隔。
    main_positions = main_chapter_positions(chapter_count)
    main_set = set(main_positions)
    payoff_positions = payoff_chapter_positions(chapter_count)
    node_plan, node_table_rows, mi, bi = [], [], 0, 0
    payoff_set = set(payoff_positions)
    for ch in range(1, chapter_count + 1):
        if ch in main_set:
            mi += 1
            label = f"主线/{mi:02d}"
        else:
            bi += 1
            label = f"支线/{bi:02d}"
        node_plan.append(f"第{ch}章={label}")
        suffix = "（大兑现）" if ch in payoff_set else ""
        node_table_rows.append(
            f"| {ch} | （替换为本章1–3句具体事件，至少含一个数字/价格/物件/动作） | {label}{suffix} |"
        )
    base = {
        "name": book.name,
        "genre": book.genre or "（未指定）",
        "style": book.style or "（未指定）",
        "style_contract": style_contract,
        "premise": premise or core["chapter_seed"]["opening_event"],
        "setting": core["setting"],
        "protagonist": json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
        "characters": json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
        "chapter_seed": json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        "worldview": world["worldview_md"],
        "canon": world["canon_md"],
        "outline": world["outline_md"],
        "arc": world["arc_md"],
        "chapter_count": str(chapter_count),
        "max_payoff_gap": str(BIG_PAYOFF_MAX_GAP),
        "min_payoffs": str(len(payoff_positions)),
        "main_nodes": str(len(main_positions)),
        "branch_nodes": str(chapter_count - len(main_positions)),
        "node_label_plan": "；".join(node_plan),
        "node_label_table": "\n".join(node_table_rows),
        "payoff_points": "、".join(f"第{x}章" for x in payoff_positions),
    }
    parts: list[str] = []
    part_stats: list[dict] = []
    models: list[str] = []
    total_attempts = 1 + node_retry_limit()

    def _gen_part(idx: int, prior_err: str = "", prior_raw: str = "", attempt_base: int = 0) -> tuple[str, str]:
        """生成/修复第 idx 段卷纲（0 基）：校验失败带纠偏同段重试，最多 total_attempts 次。"""
        part, part_name, part_goal = _VOLUME_PARTS[idx]
        if hooks.cancelled():
            raise ValueError("用户取消（卷纲生成中）")
        previous = _merge_volume_parts(parts[:idx]) if idx > 0 else "（这是第一部分，尚无前文；请先写骨架。）"
        if len(previous) > 8000:
            previous = previous[-8000:]
        prompt = get_prompt("book_volume_outline").render(
            **base, part=part, part_name=part_name, part_goal=part_goal, previous=previous,
        )
        last_err, last_raw, txt, used_model = prior_err, prior_raw, "", ""
        accepted = False
        for attempt in range(1, total_attempts + 1):
            body = prompt if (attempt == 1 and not last_err) else (
                prompt + _correction_block(last_err, last_raw, limit=4000, tail="只输出本轮指定段，不要解释。")
            )
            rr = llm_service._chat(
                "writer", [{"role": "user", "content": body}],
                max_tokens=8000, timeout=360,
                model=writer_model, cancel_check=hooks.cancelled,
            )
            err, raw_this = "", ""
            if not rr.get("ok"):
                err = f"book_volume_outline[{part}] 模型调用失败：{str(rr.get('error') or '模型调用失败')}"
                raw_this = rr.get("text") or ""
            else:
                txt = _strip_code_fence(rr.get("text") or "")
                raw_this = txt
                if not txt:
                    err = "模型返回空"
                elif part == "skeleton":
                    miss = [h for h in VOLUME_OUTLINE_SECTIONS[:3] if h not in txt]
                    if miss:
                        err = "骨架缺段：" + "、".join(miss) + "（必须一次写全前三段）"
                    else:
                        # 阶段I2：骨架先过卷纲自洽机检（章号越界/计数不一致/人名错字），
                        # 不合格当场触发本轮重试，避免后面 5 次调用白写。
                        sk_report = validate_book_consistency(
                            core=core, arc_md="", outline_md="", volume_md=txt,
                            chapter_count=chapter_count, check_arc=False,
                        )
                        blocking = sk_report["p1"] + [
                            i for i in sk_report["p2"] if i.get("code") == "name_typo"
                        ]
                        if blocking:
                            # 阶段AF：章号越界走定点纠偏（与 world 前置同口径），其余沿用 _name_typo_correction
                            oob = [i for i in blocking if i.get("code") == "chapter_out_of_range"]
                            other = [i for i in blocking if i.get("code") != "chapter_out_of_range"]
                            msgs = []
                            if oob:
                                msgs.append(_chapter_oob_correction(oob, chapter_count))
                            if other:
                                msgs.append(_name_typo_correction(other, core))
                            err = "；".join(msgs)
                else:
                    # idx（0 基）=1 stage_design -> sections[3]；=2 interface -> sections[4]；… =5 rules -> sections[7]
                    want_heading = VOLUME_OUTLINE_SECTIONS[idx + 2]
                    if want_heading not in txt:
                        err = f"本轮必须且只能写「{want_heading}」，上次输出缺这个标题"
            if not err:
                used_model = str(rr.get("model") or "")
                accepted = True
                break
            last_err, last_raw = err, raw_this
            if on_retry is not None:
                try:
                    on_retry({"node": "world", "stage": f"volume_outline.{part}",
                              "attempt": attempt_base + attempt,
                              "error": err, "correction": err})
                except Exception:  # noqa: BLE001 - 审计失败不阻断卷纲生成
                    pass
        if not accepted or not txt:
            if "模型调用失败" in last_err:
                raise RuntimeError(last_err)
            raise ValueError(f"book_volume_outline[{part}] 输出不合格：{last_err or '空输出'}")
        return txt, used_model

    for idx, (part, part_name, part_goal) in enumerate(_VOLUME_PARTS):
        txt, used_model = _gen_part(idx)
        parts.append(txt)
        models.append(used_model)
        part_stats.append({"part": part, "han": _han_count(txt), "chars": len(txt)})
        hooks.progress("world", 21 + idx + 1,
                       f"第 1 卷卷纲 {idx + 1}/{len(_VOLUME_PARTS)}：{part_name}（{_han_count(txt)} 汉字）")
    merged = _merge_volume_parts(parts)
    problem = _volume_outline_problem(merged)
    if problem:
        raise ValueError(problem)

    def _merged_report() -> dict:
        return validate_book_consistency(
            core=core, arc_md="", outline_md=world.get("outline_md", ""),
            volume_md=merged, chapter_count=chapter_count, check_arc=False,
        )

    merged_report = _merged_report()
    # 阶段AF：合并后 P1 若只是「卷纲章号越界」，定位到含越界章号的具体段、只重跑该段（带定点 correction）；
    # 重试上限仍走 bootstrap_node_retries；其它 P1 或修复耗尽才抛（保留原错误格式）。
    repair_round = 0
    while merged_report["p1"]:
        p1 = merged_report["p1"]
        oob = [i for i in p1 if i.get("code") == "chapter_out_of_range" and i.get("source") == "volume"]
        if not oob or len(oob) != len(p1) or repair_round >= node_retry_limit():
            raise ValueError("卷纲一致性机检未通过：" + format_issues(p1))
        bad_idx: list[int] = []
        for pi, ptxt in enumerate(parts):
            tmp_issues: list[dict] = []
            _check_chapter_mentions("", ptxt, chapter_count, tmp_issues, {})
            if tmp_issues:
                bad_idx.append(pi)
        if not bad_idx:
            raise ValueError("卷纲一致性机检未通过：" + format_issues(p1))
        repair_round += 1
        corr = _chapter_oob_correction(oob, chapter_count)
        if on_retry is not None:
            try:
                on_retry({"node": "world", "stage": "volume_outline.merged",
                          "attempt": repair_round * total_attempts,
                          "error": format_issues(p1), "correction": corr})
            except Exception:  # noqa: BLE001 - 审计失败不阻断卷纲修复
                pass
        for pi in bad_idx:
            part = _VOLUME_PARTS[pi][0]
            txt, used_model = _gen_part(
                pi, prior_err=corr, prior_raw=parts[pi],
                attempt_base=repair_round * total_attempts,
            )
            parts[pi] = txt
            models[pi] = used_model
            part_stats[pi] = {"part": part, "han": _han_count(txt), "chars": len(txt)}
            hooks.progress("world", 21 + pi + 1,
                           f"第 1 卷卷纲修复 {repair_round}/{node_retry_limit()}：{_VOLUME_PARTS[pi][1]}重写（{_han_count(txt)} 汉字）")
        merged = _merge_volume_parts(parts)
        problem = _volume_outline_problem(merged)
        if problem:
            raise ValueError(problem)
        merged_report = _merged_report()
    return {
        "text": merged,
        "model": next((m for m in reversed(models) if m), ""),
        "models": models,
        "han": _han_count(merged),
        "chars": len(merged),
        "chapter_count": chapter_count,
        "parts": part_stats,
    }
_PLACEHOLDER_NAME_RE = re.compile(
    r"^(新书(实验|测试|试写|稿|本|名)?|未命名|未定|待定|无题|新建小说|新小说|小说|测试书?|占位名?)"
    r"([\s_\-·]*[0-9A-Za-z一二三四五六七八九十]*)?$"
)


def _slugify_book_name(name: str) -> str:
    """与 routers/books.py::_slug 同口径，保证目录名与建书时一致。"""
    s = _SLUG_RE.sub("_", str(name or "").strip())
    return s.strip("_") or "book"


def _is_placeholder_book_name(name: str) -> bool:
    """判断是否占位书名（空 / 新书 / 未命名 / 新书实验 等）。"""
    n = str(name or "").strip()
    if not n:
        return True
    return bool(_PLACEHOLDER_NAME_RE.match(n))


async def _maybe_rename_book_from_title(session, book, core_title: str, force: bool = False) -> dict:
    """阶段28 缺口④：一键开书时用核心卡生成的 title 覆盖占位书名。

    - 占位名（或显式 auto_name=True）才覆盖，用户自己起的真书名不动；
    - 目录真源与 DB 同步：旧目录 rename 到新 slug，book.name/slug/content_root 一起改；
    - 失败时回滚目录移动并抛错，绝不只改一半。
    """
    old_name = str(getattr(book, "name", "") or "")
    new_title = str(core_title or "").strip()
    if not (force or _is_placeholder_book_name(old_name)):
        return {"renamed": False, "reason": "keep_user_name", "name": old_name}
    if not new_title or _is_placeholder_book_name(new_title):
        return {"renamed": False, "reason": "core_title_placeholder", "name": old_name}
    if new_title == old_name:
        return {"renamed": False, "reason": "same_name", "name": old_name}

    from sqlalchemy import select

    old_slug = str(getattr(book, "slug", "") or "")
    old_root = Path(book.content_root)
    base_slug = _slugify_book_name(new_title)
    new_slug = base_slug
    owner_id = getattr(book, "owner_id", "")
    bid = getattr(book, "id", "")
    while True:
        hit = (await session.execute(
            select(Book).where(Book.owner_id == owner_id, Book.slug == new_slug)
        )).scalar_one_or_none()
        if hit is None or getattr(hit, "id", None) == bid:
            break
        new_slug = f"{base_slug}_{str(bid)[-4:] or 'x'}"
        if new_slug == base_slug:
            new_slug = f"{base_slug}_2"
        # 若带后缀还撞（极罕见），换后缀再试
        base_slug = new_slug + "x"

    new_root = old_root.parent / new_slug
    moved = False
    if new_slug != old_slug and old_root.exists() and old_root.resolve() != new_root.resolve():
        if new_root.exists():
            # 目标目录已存在（历史残留 / 并发），不硬覆盖，保持原名不重命名目录
            return {"renamed": False, "reason": "target_exists", "name": old_name}
        old_root.rename(new_root)
        moved = True

    book.name = new_title
    book.slug = new_slug
    book.content_root = str(new_root)
    try:
        await session.commit()
        try:
            await session.refresh(book)
        except Exception:  # noqa: BLE001
            pass
    except Exception:
        if moved and new_root.exists() and not old_root.exists():
            new_root.rename(old_root)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    return {"renamed": True, "from": old_name, "to": new_title,
            "old_slug": old_slug, "new_slug": new_slug, "moved_dir": moved}


def _degraded_entry(node: str, reason: str, raw_path: str) -> dict:
    """阶段K（G-01）：降级但不静默——每个被跳过的节点都留一条可回传记录。

    主设计不变：节点校验失败仍不阻断开书；但必须把「哪个节点 / 为什么 / 原始输出备查路径 / 时间」
    写进任务结果 degraded[]，不再只藏在 hooks 进度文本里。
    """
    return {
        "node": str(node or ""),
        "reason": str(reason or "")[:300],
        "raw_path": str(raw_path or ""),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


async def run(payload: dict, hooks) -> dict:
    """worker runner：核心卡 → 世界观/卷纲 → 第 1 章卡 → 第 1 章正文/质检/采纳。"""
    book_id = str(payload.get("book_id") or "")
    user_id = str(payload.get("user_id") or "")
    premise = str(payload.get("premise") or "").strip()
    degraded: list[dict] = []
    if not book_id or not user_id:
        return {"_failed": True, "error": "一键开书缺 book_id/user_id"}

    factory = get_session_factory()
    async with factory() as session:
        book = (await session.get(Book, book_id))
        user = (await session.get(User, user_id))
        if book is None:
            return {"_failed": True, "error": "小说不存在"}
        if user is None:
            return {"_failed": True, "error": "用户不存在"}

        # 阶段E：停在 check 的一键开书任务，作者点「继续」后直接从 check 接着跑
        # （开书材料与第 1 章草稿已落盘，不重跑前面的材料生成）。
        if str(payload.get("_resume_from_pause") or "") == "check":
            from server.routers.production import _async_generate
            from server.services.structure_mode import is_minimal, normalize_structure

            _resume_payload = {
                "book_id": book_id,
                "user_id": user_id,
                "chapter": 1,
                "instruction": "",
                "idem_key": f"bootstrap:{book_id}:ch01",
                "auto_apply": True,
                "repair_rounds": 2,
                "expand_short": True,
                "scene_sim": True,
                "pause_at": payload.get("pause_at") or [],
                "_resume_from_pause": "check",
                "_resume_draft": payload.get("_resume_draft") or "",
                "_resume_of": payload.get("_resume_of") or "",
            }
            if is_minimal(payload.get("structure")):
                _resume_payload["structure"] = normalize_structure(payload.get("structure"))
            return await _async_generate(_resume_payload, hooks)

        llm_service.set_user_context(user.id)
        llm_service.set_book_context(book_id)
        ready = await llm_service.generation_readiness(user.id, "writer")
        if not ready.get("ready"):
            return {"_failed": True, "code": "NO_MODEL", "error": ready.get("hint")}
        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消"}

        writer_model = await llm_service.resolve_model_for_role(user.id, "writer")
        qc_model = await llm_service.resolve_model_for_role(user.id, "qc")

        # 2026-12-09 加：节点执行器（记录/评审/产出校验），已抽到 node_runner.py
        # 阶段H：run() 改为读 workflow 模板驱动（engine/workflows/book_bootstrap.json），
        # 节点顺序/契约/出口/评审回流/进度配置都来自模板数据，行为与原写死逻辑一致。
        from server.services.node_contract import load_workflow
        from server.services.node_runner import NodeRunner, ensure_task_nodes

        workflow = load_workflow("book_bootstrap")
        _task_id = str(getattr(hooks, "task_id", "") or payload.get("task_id") or "")
        _runner = NodeRunner(
            book_id=book_id, hooks=hooks, qc_model=qc_model,
            chat=llm_service._chat, get_prompt=get_prompt,
            cancel_check=hooks.cancelled,
            workflow=workflow, task_id=_task_id,
        )
        _record = _runner.record
        _check_outputs = _runner.check_outputs
        _review_node = _runner.review
        if _task_id:
            try:
                await ensure_task_nodes(session, _task_id, book_id=book_id, workflow=workflow)
                await session.commit()
            except Exception:  # noqa: BLE001 - 节点表初始化失败不阻断开书
                await session.rollback()

        def _node_progress(node_id: str, *, step: str, pct: int, note: str) -> None:
            """进度配置也读模板（缺省用调用方给的兜底值）。"""
            spec = workflow.node(node_id)
            pg = (spec.progress if spec else {}) or {}
            hooks.progress(
                str(pg.get("step") or step),
                int(pg["pct"]) if pg.get("pct") is not None else pct,
                str(pg.get("note") or note),
            )

        _node_progress("core", step="bootstrap", pct=6, note="定书名、主角、核心冲突…")
        hooks.checkpoint({"stage": "bootstrap", "book_id": book_id})

        def _on_node_retry(rec: dict) -> None:
            """节点级重试审计：记进 runner.retry_log，收尾随 node_runs 落盘。"""
            _runner.note_retry(rec)

        core_prompt = get_prompt("book_bootstrap").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or "（作者未给一句话设定，请按书名与题材自行建立一个能写长的高概念）",
            target_words=str(book.target_words or 200000),
        )
        _core_state = {"text": "", "model": ""}

        def _gen_core(attempt: int, correction: str) -> str:
            """调模型写书级核心卡；重试时带上次输出与纠偏提示。"""
            body = core_prompt if attempt == 1 else core_prompt + _correction_block(
                correction, _core_state["text"], limit=3000, tail="只输出修好的完整 JSON，不要解释。")
            rr = llm_service._chat(
                "writer", [{"role": "user", "content": body}],
                max_tokens=6000, timeout=300, model=writer_model,
                cancel_check=hooks.cancelled,
            )
            if hooks.cancelled():
                raise RuntimeError("用户取消（核心卡）")
            if not rr.get("ok"):
                raise ValueError(str(rr.get("error") or "核心卡模型调用失败"))
            _core_state["text"] = rr.get("text") or ""
            _core_state["model"] = str(rr.get("model") or "")
            return _core_state["text"]

        def _validate_core(text: str) -> dict:
            """校验核心卡是合法 JSON 对象（复用 parse_json_loose 容错）。"""
            raw = llm_service.parse_json_loose(text)
            if not isinstance(raw, dict):
                raise ValueError("核心卡没有返回合法 JSON")
            return raw

        try:
            raw_core, _core_attempts = run_node_with_retry(
                "core", _gen_core, _validate_core,
                correction_fn=lambda e, raw, a: _core_correction(e, raw or _core_state["text"]),
                on_retry=_on_node_retry,
                cancel_check=hooks.cancelled,
            )
        except Exception as e:  # noqa: BLE001
            core_text = _core_state["text"]
            if not core_text:
                return {"_failed": True, "error": str(e)}
            raw_path = _save_raw(book, "core", core_text)
            preview = core_text[:600].replace("\n", " ")
            return {"_failed": True, "error": f"核心卡没有返回合法 JSON（长度 {len(core_text)}，raw={raw_path}；前 600 字：{preview}）"}

        # 核心卡之后、角色卡之前：风格范式还没落盘，但同一份模板可以先用；
        # 写盘后 `write_core` 会把同一份写到 bible/风格范式.md，后续节点从这里读回。
        style_contract = render_style_contract(book.style or "")

        # 核心卡与角色卡拆成两次短调用：单次 JSON 越长，越容易在 characters 中途截断。
        hooks.progress("bootstrap", 12, "核心已定；生成角色声纹与第 1 章种子…")
        cast_prompt = get_prompt("book_cast").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract,
            premise=premise or "（作者未给一句话设定，请按书名与题材建立一个能写长的高概念）",
            setting=_text(raw_core.get("setting")) or "（核心卡未给世界一句话，按书名与设定补一条能逼主角做选择的规则）",
            protagonist=json.dumps(raw_core.get("protagonist") or {}, ensure_ascii=False, indent=2),
        )
        _cast_state = {"text": "", "model": ""}

        def _gen_cast(attempt: int, correction: str) -> str:
            """调模型写角色声纹卡；重试时带上次输出与纠偏提示。"""
            body = cast_prompt if attempt == 1 else cast_prompt + _correction_block(
                correction, _cast_state["text"], limit=3000, tail="只输出修好的完整 JSON，不要解释。")
            rr = llm_service._chat(
                "writer", [{"role": "user", "content": body}],
                max_tokens=16000, timeout=420, model=writer_model,
                cancel_check=hooks.cancelled,
            )
            if hooks.cancelled():
                raise RuntimeError("用户取消（角色卡）")
            if not rr.get("ok"):
                raise ValueError(str(rr.get("error") or "角色卡模型调用失败"))
            _cast_state["text"] = rr.get("text") or ""
            _cast_state["model"] = str(rr.get("model") or "")
            return _cast_state["text"]

        def _validate_cast(text: str) -> dict:
            """校验角色卡是合法 JSON 对象且 characters 不缺（复用 parse_json_loose）。"""
            raw = llm_service.parse_json_loose(text)
            if not isinstance(raw, dict):
                raise ValueError("角色卡没有返回合法 JSON")
            if not isinstance(raw.get("characters"), list) or not raw.get("characters"):
                if not (isinstance(raw_core.get("characters"), list) and raw_core.get("characters")):
                    raise ValueError("角色卡缺少 characters（必须是非空数组）")
            return raw

        try:
            raw_cast, _cast_attempts = run_node_with_retry(
                "core", _gen_cast, _validate_cast,
                correction_fn=lambda e, raw, a: _cast_correction(e, raw or _cast_state["text"]),
                on_retry=lambda rec: _on_node_retry({**rec, "stage": "cast"}),
                cancel_check=hooks.cancelled,
            )
        except Exception as e:  # noqa: BLE001
            cast_text = _cast_state["text"]
            # 旧格式核心卡可能已自带 characters / chapter_seed；有就继续，没有才失败。
            if ("模型调用失败" in str(e)
                    and isinstance(raw_core.get("characters"), list) and raw_core.get("characters")):
                raw_cast = {}
            elif not cast_text:
                return {"_failed": True, "error": str(e)}
            else:
                raw_path = _save_raw(book, "cast", cast_text)
                preview = cast_text[:600].replace("\n", " ")
                return {"_failed": True, "error": f"角色卡没有返回合法 JSON（长度 {len(cast_text)}，raw={raw_path}；前 600 字：{preview}）"}

        merged = dict(raw_core)
        merged.update(raw_cast or {})
        try:
            core = _normalize_core(merged)
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡不完整：{e}"}

        # 阶段28 缺口④：占位书名 / auto_name=True → 用核心卡 title 改名，DB 与目录同步。
        rename_info = {"renamed": False}
        try:
            rename_info = await _maybe_rename_book_from_title(
                session, book, str(core.get("title") or ""),
                force=bool(payload.get("auto_name")),
            )
            if rename_info.get("renamed"):
                hooks.progress("bootstrap", 13,
                               f"书名按核心卡改为《{rename_info.get('to')}》（原占位「{rename_info.get('from')}」）")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"书名/目录改名失败：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（核心卡写盘前）"}
        try:
            core_files = write_core(book, core)
            _check_outputs("core", list(core_files))
            _record("core", True, list(core_files),
                    summary=f"书名《{core.get('title')}》；主角 {str((core.get('protagonist') or {}).get('name') or '')}"
                            + (f"；改名《{rename_info.get('from')}》→《{rename_info.get('to')}》"
                               if rename_info.get("renamed") else ""),
                    attempt=max(_core_attempts, _cast_attempts))
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"核心卡写盘失败：{e}"}

        style_contract = read_style_contract(book.content_root) or style_contract
        _node_progress("world", step="world", pct=20,
                       note="核心卡已落盘；生成世界观、口径表与第 1 卷卷纲…")
        hooks.checkpoint({"stage": "world", "book_id": book_id, "files": sorted(core_files)})

        # 阶段AF：章节数沿用现有唯一口径 _volume_chapter_count(book)（按 book.target_words 估；core 卡无目标章节数字段），
        # 与 world prompt / 卷纲生成 / 后置一致性机检同一来源，不另造。
        world_chapter_count = _volume_chapter_count(book)
        world_prompt = get_prompt("book_world").render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=style_contract,
            premise=premise or core["chapter_seed"]["opening_event"],
            setting=core["setting"],
            protagonist=json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
            chapter_count=str(world_chapter_count),
        )
        _world_state = {"text": "", "model": ""}

        def _gen_world(attempt: int, correction: str) -> str:
            """调模型写书级材料（六块纯文本）；重试时带上次输出与纠偏提示。"""
            body = world_prompt if attempt == 1 else world_prompt + _correction_block(
                correction, _world_state["text"], limit=4000, tail="只输出修正后的书级材料（<<<世界观设定>>> … <<<END>>>），不要解释。")
            rr = llm_service._chat(
                "writer", [{"role": "user", "content": body}],
                max_tokens=12000, timeout=360, model=writer_model,
                cancel_check=hooks.cancelled,
            )
            if hooks.cancelled():
                raise RuntimeError("用户取消（世界观）")
            if not rr.get("ok"):
                raise ValueError(str(rr.get("error") or "世界观模型调用失败"))
            _world_state["text"] = rr.get("text") or ""
            _world_state["model"] = str(rr.get("model") or "")
            return _world_state["text"]

        def _validate_world(text: str) -> dict:
            """校验并归一化世界观六块材料；书级一致性（弧界覆盖/章号范围）前置到本节点校验。"""
            raw = llm_service.parse_json_loose(text)
            pkg = _normalize_world(
                raw if isinstance(raw, dict) and raw.get("worldview_md") else text)
            # 阶段AE：弧界格式；阶段AF：arc_range_invalid / arc_chapter_gap / arc_chapter_overlap /
            # chapter_out_of_range 用 book_consistency 同一函数前置到 world 节点，issues 非空带明细抛错只重跑 world。
            issues = _validate_world_consistency(pkg, world_chapter_count)
            if issues:
                raise _world_consistency_error(issues)
            return pkg

        try:
            world, _world_attempts = run_node_with_retry(
                "world", _gen_world, _validate_world,
                correction_fn=lambda e, raw, a: _world_retry_correction(
                    e, raw or _world_state["text"], world_chapter_count),
                on_retry=_on_node_retry,
                cancel_check=hooks.cancelled,
            )
        except Exception as e:  # noqa: BLE001
            world_text = _world_state["text"]
            if not world_text and "模型调用失败" in str(e):
                return {"_failed": True, "error": str(e)}
            raw_path = _save_raw(book, "world", world_text)
            preview = world_text[:600].replace("\n", " ")
            return {"_failed": True, "error": f"世界观不完整：{e}（raw={raw_path}；前 600 字：{preview}）"}

        # 阶段I：卷纲从 book_world 拆出，独立 prompt 分 6 次调用（骨架①②③ + ④⑤⑥⑦⑧ 各一次）。
        # 旧格式（书级材料自带 volume_md）仅作为兼容兜底；新生成优先独立卷纲。
        legacy_volume = str(world.get("volume_md") or "").strip()
        volume_info: dict = {}
        try:
            volume_info = _generate_volume_outline(
                book, core, world, style_contract,
                premise or core["chapter_seed"]["opening_event"], writer_model, hooks,
                on_retry=_on_node_retry,
            )
            world["volume_md"] = volume_info["text"]
            hooks.progress("world", 28, f"第 1 卷卷纲已分步生成：{volume_info['han']} 汉字（{volume_info['chapter_count']} 章）")
            hooks.checkpoint({"stage": "volume_outline", "book_id": book_id,
                              "han": volume_info["han"], "parts": volume_info["parts"]})
        except Exception as e:  # noqa: BLE001
            if legacy_volume:
                world["volume_md"] = legacy_volume
                hooks.progress("world", 28,
                               f"独立卷纲未合格，沿用书级材料里的旧卷纲：{str(e)[:60]}")
            else:
                _save_raw(book, "volume_outline_fail", str(e))
                return {"_failed": True, "error": f"第 1 卷卷纲生成失败：{e}"}

        # 阶段I2：书级一致性机检（卷弧覆盖 1..N / 章号不越界 / 节奏密度自洽 / 人名错字）。
        # P1 直接拦下，不再把错稿写进后续故事线与第 1 章章纲卡。
        book_chapter_count = int(volume_info.get("chapter_count") or _volume_chapter_count(book))
        consistency_report = validate_book_consistency(
            core=core,
            arc_md=world.get("arc_md", ""),
            outline_md=world.get("outline_md", ""),
            volume_md=world.get("volume_md", ""),
            chapter_count=book_chapter_count,
        )
        if consistency_report["p1"]:
            _save_raw(book, "book_consistency_fail",
                      json.dumps(consistency_report, ensure_ascii=False, indent=1))
            return {
                "_failed": True,
                "error": "书级材料一致性机检未通过（P1）："
                         + format_issues(consistency_report["p1"]),
            }
        if consistency_report["p2"]:
            hooks.progress("world", 29,
                           "书级材料一致性提示（P2）：" + format_issues(consistency_report["p2"]))

        # 阶段Z1：书级命名纪年提示（P2，不阻断）——书内用虚构纪年时，口径表/价目道具/世界观等
        # 命名不得夹带真实朝代或纪年词（阶段Y 实证：架空「宁和」书里物件叫「民国座钟」→ 正文纪年打架）。
        try:
            era_naming = check_world_era_naming(world)
        except Exception:  # noqa: BLE001
            era_naming = []
        if era_naming:
            hooks.progress("world", 29,
                           "书级命名纪年提示（P2）：" + "；".join(str(i.get("detail") or "")
                                                              for i in era_naming[:3]))

        hooks.progress("world", 29, "书级材料已生成；正在压结构化世界图谱…")
        hooks.checkpoint({"stage": "graph", "book_id": book_id})

        def _graph_part(prompt_name: str, stage: str, validator, **vars_) -> dict:
            """一块一块生成：单次输出短、校验失败只重试这一块，不拖垮整本开书。"""
            prompt = get_prompt(prompt_name).render(**vars_)
            last_error, last_raw, raw_path = "", "", ""
            total_attempts = 1 + node_retry_limit()
            for attempt in range(1, total_attempts + 1):
                body = prompt if attempt == 1 else (
                    prompt
                    + _correction_block(last_error, last_raw, limit=4000, tail="只输出修好的完整 JSON，不要解释。")
                )
                rr = llm_service._chat(
                    "writer",
                    [{"role": "user", "content": body}],
                    max_tokens=3000,
                    timeout=240,
                    model=writer_model,
                    cancel_check=hooks.cancelled,
                )
                if not rr.get("ok"):
                    last_error = str(rr.get("error") or "模型调用失败")
                    last_raw = rr.get("text") or ""
                    if attempt >= total_attempts:
                        raw_path = _save_raw(book, f"{stage}_fail", last_raw)
                        raise RuntimeError(f"{stage} 模型调用失败：{last_error}")
                else:
                    raw = rr.get("text") or ""
                    try:
                        return validator(llm_service.parse_json_loose(raw))
                    except Exception as e:  # noqa: BLE001
                        last_error, last_raw = str(e), raw
                        raw_path = _save_raw(book, f"{stage}_try{attempt}", raw)
                _on_node_retry({"node": "world", "stage": stage, "attempt": attempt,
                                "error": last_error, "correction": last_error})
            raise ValueError(f"{stage} 不合格：{last_error}（raw={raw_path}）")

        base = {
            "name": book.name,
            "genre": book.genre or "（未指定）",
            "style": book.style or "（未指定）",
            "setting": core["setting"],
            "protagonist": json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            "characters": json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            "worldview_md": world["worldview_md"],
            "canon_md": world["canon_md"],
            "volume_md": world["volume_md"],
        }
        graph = {}
        try:
            graph.update(_graph_part("book_world_graph_power", "world_graph_power",
                                     _check_graph_power, **base))
            forces_part = _graph_part("book_world_graph_forces", "world_graph_forces",
                                      _check_graph_forces, **base)
            graph.update(forces_part)
            force_names = {_text(f.get("name")) for f in forces_part["forces"] if _text(f.get("name"))}
            forces_json = json.dumps(
                [{"name": _text(f.get("name")), "type": _text(f.get("type"))}
                 for f in forces_part["forces"]], ensure_ascii=False, indent=1)
            places_part = _graph_part("book_world_graph_places", "world_graph_places",
                                      lambda pkg: _check_graph_places(pkg, force_names),
                                      forces_json=forces_json, **base)
            graph.update(places_part)
            graph = _normalize_graph(graph)
        except Exception as e:  # noqa: BLE001
            # 2026-12-09 改：图谱不合格不再整体失败。
            # 六块书级材料（世界观/口径表/总纲/卷纲/卷弧/时间线）已经生成成功，
            # 那是这次开书最贵的一次调用产物；图谱是可后补的（canon_sync / outline_roll 都会碰），
            # 六块是不可再生的。降级策略：保存六块，图谱留空，把失败原因落盘备查。
            raw_path = _save_raw(book, "world_graph_fail", f"世界图谱未合格：{e}")
            degraded.append(_degraded_entry("world_graph", str(e), raw_path))
            graph = {}
            hooks.progress("world", 26, f"世界图谱未合格，已保留六块书级材料；图谱待补（{str(e)[:60]}）")

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（世界观写盘前）"}
        try:
            world_files = write_world(book, world, graph)
            _check_outputs("world", list(world_files))
            _record("world", True, list(world_files),
                    summary=f"七块书级材料；图谱 {'有' if graph else '降级（无图谱）'}")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"世界观写盘失败：{e}"}

        # ---------- 故事线 + 信息悬念地图（2026-12-09 新增）----------
        # 位置：world 落盘之后、章纲卡之前。理由：章纲卡要引用故事线节点，
        # 而故事线又要靠卷纲弧表定位章号。
        _node_progress("storyline", step="storyline", pct=30,
                       note="书级材料已落盘；生成故事线节点…")

        def _chat_once(prompt_id: str, *, max_tokens: int = 8000, timeout: int = 300,
                       correction: str = "", prev_raw: str = "", tail: str = "",
                       **kw) -> str:
            """跑一次模型拿纯文本；失败直接抛 ValueError（由节点级重试接管）。"""
            pr = get_prompt(prompt_id).render(**kw)
            body = pr if not correction else pr + _correction_block(
                correction, prev_raw, limit=3000, tail=tail or "只输出修正后的完整结果，不要解释。")
            rr = llm_service._chat("writer", [{"role": "user", "content": body}],
                                   max_tokens=max_tokens, timeout=timeout,
                                   model=writer_model, cancel_check=hooks.cancelled)
            if hooks.cancelled():
                raise RuntimeError(f"{prompt_id} 用户取消")
            if not rr.get("ok") or not (rr.get("text") or "").strip():
                raise ValueError(f"{prompt_id} 模型调用失败：{str(rr.get('error') or '模型返回空')}")
            return rr.get("text") or ""

        story_md = ""
        first_story_md = ""
        first_story_blocks: dict[str, list[dict]] = {}
        first_story_files: dict = {}
        first_n = 0
        story_kw = dict(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or core["chapter_seed"]["opening_event"],
            worldview=world["worldview_md"],
            volume=world["volume_md"],
            arc=world["arc_md"],
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        )
        _story_state = {"raw": ""}

        def _gen_story(attempt: int, correction: str) -> str:
            """调模型写故事线四线节点文本；重试时带上次输出与纠偏提示。"""
            _story_state["raw"] = _chat_once(
                "book_storyline", max_tokens=16000, timeout=420,
                correction=correction, prev_raw=_story_state["raw"], **story_kw)
            return _story_state["raw"]

        def _validate_story(text: str) -> dict:
            """解析故事线四块文本并做硬校验（复用既有 _parse_storyline_text/_check_storyline）。"""
            blocks = _parse_storyline_text(text)
            _check_storyline(blocks, require_extended=True)
            return blocks

        story_md = ""
        first_story_md = ""
        first_story_blocks: dict[str, list[dict]] = {}
        first_story_files: dict = {}
        first_n = 0
        try:
            story_blocks, _story_attempts = run_node_with_retry(
                "storyline", _gen_story, _validate_story,
                correction_fn=lambda e, raw, a: _storyline_correction(e, raw or _story_state["raw"]),
                on_retry=_on_node_retry,
                cancel_check=hooks.cancelled,
            )
            story_files = write_storyline(book, story_blocks)
            final_story_blocks = story_blocks
            first_story_blocks = story_blocks
            first_story_files = story_files
            first_story_md = _storyline_markdown(story_blocks)
            first_n = sum(len(v) for v in story_blocks.values())
            _check_outputs("storyline", list(story_files))
            _old_n = len(getattr(story_files, "removed", []) or [])
            _record("storyline", True, list(story_files),
                    summary=f"{first_n} 个节点"
                            + (f"；清理旧节点 {_old_n} 个" if _old_n else ""),
                    attempt=_story_attempts)

            # 2026-12-09 加：故事线评审（对标官方「故事线评审」节点）
            # 注意：这里必须现场生成评审内容——story_md 在 try 块末尾才赋值，
            # 早调用会传空字符串（2026-12-09 实跑踩过：评审报"提交内容为空"）。
            _rv = _review_node("storyline", "故事线节点",
                               _storyline_markdown(story_blocks), attempt=1)
            # 阶段H：评审退回后的去向读模板 exits（storyline:review 修改 → storyline）
            _retry_target = workflow.exit_target("storyline:review", str(_rv.get("exit") or ""))
            if str(_rv.get("exit") or "") == "修改" and _retry_target == "storyline":
                hooks.progress("storyline", 30, f"故事线评审退回，重做一次：{str(_rv.get('summary'))[:50]}")
                # 阶段O：重做稿必须先在内存里通过解析+硬校验，再覆盖磁盘；
                # 任何一步失败都回退保留首次通过版 story_blocks/story_md，不再置空。
                try:
                    _story_state2 = {"raw": ""}

                    def _gen_story2(attempt: int, correction: str) -> str:
                        """评审退回后重调模型重写故事线；重试时带上次输出与纠偏提示。"""
                        _story_state2["raw"] = _chat_once(
                            "book_storyline", max_tokens=16000, timeout=420,
                            correction=correction, prev_raw=_story_state2["raw"], **story_kw)
                        return _story_state2["raw"]

                    sb2, _attempts2 = run_node_with_retry(
                        "storyline", _gen_story2, _validate_story,
                        correction_fn=lambda e, raw, a: _storyline_correction(e, raw or _story_state2["raw"]),
                        on_retry=lambda rec: _on_node_retry({**rec, "stage": "storyline.redo"}),
                        cancel_check=hooks.cancelled,
                    )
                    story_files = write_storyline(book, sb2)
                    final_story_blocks = sb2
                    n_story2 = sum(len(v) for v in sb2.values())
                    _old_n2 = len(getattr(story_files, "removed", []) or [])
                    _record("storyline", True, list(story_files),
                            summary=f"评审退回后重做：{n_story2} 个节点"
                                    + (f"；清理旧节点 {_old_n2} 个" if _old_n2 else ""), attempt=2)
                    # 重做稿也要过评审；attempt=2 时 parse_review 会强制改判通过，
                    # 避免评审-重做无限循环，同时把二次评审写进节点链。
                    _rv2 = _review_node("storyline", "故事线节点",
                                        _storyline_markdown(sb2), attempt=2)
                    if _rv2.get("exit") == "修改":
                        hooks.progress("storyline", 30,
                                       f"故事线二次评审仍退回，按重做稿继续：{str(_rv2.get('summary'))[:50]}")
                except Exception as e2:  # noqa: BLE001
                    raw_path = _save_raw(book, "storyline_fail",
                                         f"评审退回后重做稿不合格，已回退到上一版（{first_n} 个节点）：{e2}")
                    degraded.append(_degraded_entry(
                        "storyline",
                        f"重做稿不合格，已回退到上一版（评审前首次通过版，{first_n} 个节点）：{e2}",
                        raw_path,
                    ))
                    final_story_blocks = first_story_blocks
                    story_files = first_story_files
                    hooks.progress("storyline", 30,
                                   f"故事线重做稿未合格，已回退保留上一版（{first_n} 个节点；{str(e2)[:50]}）")
            story_md = _storyline_markdown(final_story_blocks)
            n_story = sum(len(v) for v in final_story_blocks.values())
        except Exception as e:  # noqa: BLE001
            # 故事线首次生成失败不阻断开书（同图谱降级策略）：留 raw 备查，继续往下走。
            raw_path = _save_raw(book, "storyline_fail", str(e))
            if first_story_md:  # 首次已通过，后续意外异常也回退保留上一版，不置空
                degraded.append(_degraded_entry(
                    "storyline",
                    f"重做/评审异常，已回退到上一版（评审前首次通过版，{first_n} 个节点）：{e}",
                    raw_path,
                ))
                final_story_blocks = first_story_blocks
                story_files = first_story_files
                story_md = first_story_md
                n_story = first_n
                hooks.progress("storyline", 30,
                               f"故事线后续异常，已回退保留上一版（{first_n} 个节点；{str(e)[:50]}）")
            else:
                degraded.append(_degraded_entry("storyline", str(e), raw_path))
                story_files = {}
                n_story = 0
                story_md = ""
                _record("storyline", False, [],
                        summary="故事线首次未合格，已降级跳过", error=str(e)[:200])
                try:
                    _record("storyline:review", False, [],
                            summary="故事线上游未生成，评审跳过", error=str(e)[:200])
                except Exception:  # noqa: BLE001 - 节点记录失败不阻断开书
                    pass
                hooks.progress("storyline", 30, f"故事线未合格，已跳过（{str(e)[:60]}）")

        # 阶段I2：故事线也纳入人名错字机检（P2 只提示，不阻断开书）。
        try:
            consistency_report = validate_book_consistency(
                core=core,
                arc_md=world.get("arc_md", ""),
                outline_md=world.get("outline_md", ""),
                volume_md=world.get("volume_md", ""),
                chapter_count=book_chapter_count,
                story_md=story_md,
            )
        except Exception as e:  # noqa: BLE001
            consistency_report["story_name_check_error"] = str(e)[:160]

        _node_progress("suspense", step="suspense", pct=31,
                       note=f"故事线 {n_story} 个节点；生成信息悬念地图…")
        _susp_state = {"raw": ""}
        _susp_kw = dict(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or core["chapter_seed"]["opening_event"],
            worldview=world["worldview_md"],
            volume=world["volume_md"],
            storyline=story_md or "（故事线缺失，按卷纲弧表自行排章）",
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
        )

        def _gen_susp(attempt: int, correction: str) -> str:
            """调模型写信息悬念地图四块文本；重试时带上次输出与纠偏提示。"""
            _susp_state["raw"] = _chat_once(
                "book_suspense", correction=correction,
                prev_raw=_susp_state["raw"], **_susp_kw)
            return _susp_state["raw"]

        def _validate_susp(text: str) -> dict:
            """解析悬念地图四块并做硬校验（复用既有 _parse_suspense_text/_check_suspense）。"""
            pkg = _parse_suspense_text(text)
            _check_suspense(pkg)
            return pkg

        try:
            susp_pkg, _susp_attempts = run_node_with_retry(
                "suspense", _gen_susp, _validate_susp,
                correction_fn=lambda e, raw, a: _suspense_correction(e, raw or _susp_state["raw"]),
                on_retry=_on_node_retry,
                cancel_check=hooks.cancelled,
            )
            susp_files = write_suspense(book, susp_pkg)
            _check_outputs("suspense", list(susp_files))
            _record("suspense", True, list(susp_files), summary="信息悬念地图四块齐",
                    attempt=_susp_attempts)
            susp_md = (Path(book.content_root) / "canon" / "信息悬念地图.md").read_text(encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            raw_path = _save_raw(book, "suspense_fail", str(e))
            degraded.append(_degraded_entry("suspense", str(e), raw_path))
            susp_files = {}
            susp_md = ""
            _record("suspense", False, [], summary="信息悬念地图未合格，已降级跳过", error=str(e)[:200])
            hooks.progress("suspense", 31, f"悬念地图未合格，已跳过（{str(e)[:60]}）")

        # ---------- 伏笔五段式（2026-12-09 新增）----------
        # 依赖故事线 + 悬念地图（知道哪些必须扣留，才知道伏笔能埋多深）。
        _node_progress("foreshadow", step="foreshadow", pct=31, note="生成伏笔五段式…")
        _fore_state = {"raw": ""}
        _fore_kw = dict(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            premise=premise or core["chapter_seed"]["opening_event"],
            worldview=world["worldview_md"],
            volume=world["volume_md"],
            storyline=story_md or "（故事线缺失）",
            suspense_map=susp_md or "（悬念地图缺失）",
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
        )

        def _gen_fore(attempt: int, correction: str) -> str:
            """调模型写五段式伏笔文本；重试时带上次输出与纠偏提示。"""
            _fore_state["raw"] = _chat_once(
                "book_foreshadow", correction=correction,
                prev_raw=_fore_state["raw"], **_fore_kw)
            return _fore_state["raw"]

        def _validate_fore(text: str) -> dict:
            """解析伏笔五段式并做硬校验（复用既有 _parse_foreshadow_text/_check_foreshadow）。"""
            pkg = _parse_foreshadow_text(text)
            _check_foreshadow(pkg)
            return pkg

        try:
            fore_pkg, _fore_attempts = run_node_with_retry(
                "foreshadow", _gen_fore, _validate_fore,
                correction_fn=lambda e, raw, a: _foreshadow_correction(e, raw or _fore_state["raw"]),
                on_retry=_on_node_retry,
                cancel_check=hooks.cancelled,
            )
            fore_files = write_foreshadow(book, fore_pkg)
            _check_outputs("foreshadow", list(fore_files))
            _record("foreshadow", True, list(fore_files),
                    summary=f"{len(fore_pkg['items'])} 条五段式伏笔", attempt=_fore_attempts)
        except Exception as e:  # noqa: BLE001
            raw_path = _save_raw(book, "foreshadow_fail", str(e))
            degraded.append(_degraded_entry(
                "foreshadow",
                f"五段式伏笔未合格，已降级；由章纲卡兜底生成基础伏笔（canon/foreshadow.json + canon/伏笔.md）：{e}",
                raw_path,
            ))
            fore_files = {}
            # 阶段O：章纲卡会兜底写 canon/foreshadow.json + canon/伏笔.md（简单格式，非五段式）。
            # 节点统一记为 done（带降级说明），不再留在 todo 造成“todo 但盘上有文件”的悬挂态。
            _record("foreshadow", True, ["canon/foreshadow.json", "canon/伏笔.md"],
                    summary="五段式未合格，已降级；由章纲卡兜底基础伏笔（非五段式）")
            hooks.progress("foreshadow", 31,
                           f"伏笔五段式未合格，已降级；将由章纲卡兜底基础伏笔（{str(e)[:60]}）")

        _node_progress("card", step="plan", pct=32,
                       note="书级材料已落盘；生成第 1 章章纲卡…")
        hooks.checkpoint({"stage": "plan", "book_id": book_id,
                          "files": sorted(core_files) + sorted(world_files)
                          + sorted(story_files) + sorted(susp_files) + sorted(fore_files)})

        # 阶段AI：结构模式（默认 full；只有显式 structure=minimal 才走极简测底实验）。
        from server.services.structure_mode import is_minimal, normalize_structure
        structure = normalize_structure(payload.get("structure"))
        card_prompt = get_prompt(
            "chapter_bootstrap_minimal" if is_minimal(structure) else "chapter_bootstrap"
        ).render(
            name=book.name,
            genre=book.genre or "（未指定）",
            style=book.style or "（未指定）",
            style_contract=read_style_contract(book.content_root) or "（本书风格范式未提供；按风格名执行）",
            premise=premise or core["chapter_seed"]["opening_event"],
            worldview=world["worldview_md"],
            canon=world["canon_md"],
            volume=world["volume_md"] + "\n\n" + world["arc_md"],
            protagonist=json.dumps(core.get("protagonist") or {}, ensure_ascii=False, indent=2),
            characters=json.dumps(core.get("characters") or [], ensure_ascii=False, indent=2),
            chapter_seed=json.dumps(core.get("chapter_seed") or {}, ensure_ascii=False, indent=2),
        )
        _card_state = {"text": "", "model": ""}

        def _gen_card(attempt: int, correction: str) -> str:
            """调模型写第 1 章章纲卡 JSON；重试时带上次输出与纠偏提示。"""
            body = card_prompt if attempt == 1 else card_prompt + _correction_block(
                correction, _card_state["text"], limit=3000, tail="只输出修好的完整 JSON，不要解释。")
            rr = llm_service._chat(
                "writer", [{"role": "user", "content": body}],
                max_tokens=6000, timeout=240, model=writer_model,
                cancel_check=hooks.cancelled,
            )
            if hooks.cancelled():
                raise RuntimeError("用户取消（章纲卡）")
            if not rr.get("ok"):
                raise ValueError(str(rr.get("error") or "章纲卡模型调用失败"))
            _card_state["text"] = rr.get("text") or ""
            _card_state["model"] = str(rr.get("model") or "")
            return _card_state["text"]

        def _validate_card(text: str) -> dict:
            """校验章纲卡 JSON 并用既有 _normalize_card 归一化。"""
            raw = llm_service.parse_json_loose(text)
            if not isinstance(raw, dict):
                raise ValueError("章纲卡没有返回合法 JSON")
            return _normalize_card(raw, core, structure=structure)

        try:
            card, _card_attempts = run_node_with_retry(
                "card", _gen_card, _validate_card,
                correction_fn=lambda e, raw, a: _card_correction(
                    e, raw or _card_state["text"], structure=structure),
                on_retry=_on_node_retry,
                cancel_check=hooks.cancelled,
            )
        except Exception as e:  # noqa: BLE001
            card_text = _card_state["text"]
            if not card_text or "模型调用失败" in str(e):
                return {"_failed": True, "error": str(e)}
            if str(e).startswith("章纲卡没有返回合法 JSON"):
                raw_path = _save_raw(book, "card", card_text)
                preview = card_text[:600].replace("\n", " ")
                return {"_failed": True, "error": f"章纲卡没有返回合法 JSON（长度 {len(card_text)}，raw={raw_path}；前 600 字：{preview}）"}
            return {"_failed": True, "error": f"章纲卡不完整：{e}"}

        if hooks.cancelled():
            return {"_failed": True, "error": "用户取消（章纲卡写盘前）"}
        try:
            card_files = write_card(book, card)
            _check_outputs("card", list(card_files))
            # 阶段28 缺口①：章纲卡落盘后把章纲卡提到的数字并进 canon/numbers.json；
            # 失败不阻断（world 阶段已落过一份合法空骨架/价目骨架）。
            try:
                write_numbers_skeleton(book, world, card)
            except Exception as e:  # noqa: BLE001
                hooks.progress("card", 42, f"数字骨架补充失败（保留世界阶段骨架）：{str(e)[:60]}")
            _record("card", True, list(card_files),
                    summary=f"第 1 章《{card.get('chapter_title')}》", attempt=_card_attempts)

            # 2026-12-09 加：章纲卡评审（12 维度是否真的写了、能不能照着写）
            _card_txt = str(card.get("chapter_card_md") or "")
            # 2026-12-20 阶段Q（方案1/2）：章纲卡声纹/硬规则段口气指令机检（P2，不阻断）。
            _card_tone_leaks = check_tone_leaks(chapter_card_md=_card_txt)
            if _card_tone_leaks:
                consistency_report["issues"].extend(_card_tone_leaks)
                consistency_report["p2"].extend(_card_tone_leaks)
                hooks.progress("card", 42,
                               f"章纲卡声纹告警（P2）：{_card_tone_leaks[0]['message'][:60]}")
            # 2026-12-20 阶段U：第1章设计机检（三条 P2 告警，不阻断）——
            # 大兑现章不得纯被夺 / 第1章要有主角做成 / 第1章同场至少 2 个具名角色。
            _ch1_cast = [
                c.get("name") for c in (card.get("chapter_cast") or [])
                if isinstance(c, dict) and c.get("name")
            ]
            _ch1_known = [
                str(c.get("name")).strip()
                for c in ([core.get("protagonist")] + list(core.get("characters") or []))
                if isinstance(c, dict) and c.get("name")
            ]
            _ch1_design = check_chapter1_design(
                volume_md=world.get("volume_md", ""),
                chapter_card_md=_card_txt,
                chapter1_cast=_ch1_cast,
                known_names=_ch1_known,
            )
            if _ch1_design:
                consistency_report["issues"].extend(_ch1_design)
                consistency_report["p2"].extend(_ch1_design)
                hooks.progress("card", 42,
                               f"第1章设计告警（P2）：{format_issues(_ch1_design)}")
            # 阶段V（V5）：章末钩子机检（第三节停在收束动作 → P2，不阻断）。
            _hook_issues = check_card_hook(_card_txt)
            if _hook_issues:
                consistency_report["issues"].extend(_hook_issues)
                consistency_report["p2"].extend(_hook_issues)
                hooks.progress("card", 42,
                               f"章末钩子告警（P2）：{format_issues(_hook_issues)}")
            _rv2 = _review_node("card", "第 1 章章纲卡", _card_txt, attempt=1)
            _card_exit = str(_rv2.get("exit") or "")
            _card_target = workflow.exit_target("card:review", _card_exit)
            # 现有行为：章纲卡评审修改只记录提示，出口仍去 draft（见模板 card:review）
            if _card_exit == "修改" and _card_target == "draft":
                hooks.progress("card", 42, f"章纲卡评审退回（草稿已落盘，继续生成正文）：{str(_rv2.get('summary'))[:46]}")
        except Exception as e:  # noqa: BLE001
            return {"_failed": True, "error": f"章纲卡写盘失败：{e}"}

        # 书级/章级 canon 文件已经落盘，但资产面板读的是 DB 索引。
        # 这里不建索引，一键开书后“设定/角色/悬念”会全是 0（2026-12-07 实拍）。
        try:
            from server.services.canon_sync import sync_assets

            assets_sync = await sync_assets(session, book)
        except Exception as e:  # noqa: BLE001
            assets_sync = {"ok": False, "error": str(e)[:300]}

        hooks.progress("card", 42, "章纲卡已落盘；开始写第 1 章…")
        hooks.checkpoint({"stage": "card", "book_id": book_id,
                          "files": sorted(card_files), "assets_sync": assets_sync})

    # 复用现有生成/质检/采纳链路：不重复实现 gates，也不绕过 P1 阻断。
    from server.routers.production import _async_generate

    _gen_payload = {
        "book_id": book_id,
        "user_id": user_id,
        "chapter": 1,
        "instruction": "",
        "idem_key": f"bootstrap:{book_id}:ch01",
        "auto_apply": True,
        "repair_rounds": 2,
        "expand_short": True,
        # 2026-12-13：默认走多角色场景模拟（MiroFish 路线），
        # 对白由角色 agent 出、叙述者合成；单写手不再是一键开书主路径。
        "scene_sim": True,
        "pause_at": payload.get("pause_at") or [],
    }
    # 阶段AI：只有极简实验显式传入时才往下传；默认 full 的 payload 与原来逐字一致。
    if is_minimal(structure):
        _gen_payload["structure"] = structure
    gen = await _async_generate(_gen_payload, hooks)
    if isinstance(gen, dict) and gen.get("_failed"):
        # 阶段AE：draft 节点（拆场/回合）失败时也把节点级重试审计写进 node_runs。
        for _rec in (gen.get("node_retries") or []):
            try:
                _runner.note_retry(_rec)
            except Exception:  # noqa: BLE001
                pass
        gen["degraded"] = degraded
        if _task_id and _runner.retry_log:
            try:
                async with factory() as _node_s:
                    await persist_node_retries(
                        _node_s, _task_id, _runner.retry_log,
                        book_id=book_id, workflow=workflow,
                    )
                    await _node_s.commit()
            except Exception as e:  # noqa: BLE001
                gen["node_runs_error"] = str(e)[:200]
        return gen
    if isinstance(gen, dict) and gen.get("_paused"):
        gen["degraded"] = degraded
        return gen
    gen = dict(gen or {})
    _draft_retries = list((gen.get("scene_sim") or {}).get("node_retries") or [])
    for _rec in _draft_retries:
        try:
            _runner.note_retry(_rec)
        except Exception:  # noqa: BLE001
            pass
    gen["degraded"] = degraded
    gen["book_id"] = book_id
    seeded = {}
    if gen.get("auto_apply_blocked") and gen.get("draft"):
        try:
            seeded = await _seed_blocked_chapter(
                session, book_id, 1, str(gen["draft"]), Path(book.content_root),
                str(card.get("chapter_title") or ""),
            )
            gen["seeded_draft"] = seeded
            gen["auto_apply_note"] = (
                str(gen.get("auto_apply_note") or "")
                + "；已把草稿写入第 1 章（status=draft），P1 未修，打开即可继续改"
            ).strip("；")
        except Exception as e:  # noqa: BLE001
            gen["seed_error"] = str(e)[:300]
    # 2026-12-09 加：draft / commit 两个节点也要留痕（它们由 _async_generate 内部完成）
    try:
        _record("draft", bool(gen.get("draft")), [str(gen.get("draft") or "")],
                summary=f"草稿 {gen.get('words') or '?'} 字；质检 {'过' if gen.get('check_pass') else '未过'}",
                attempt=1 + len(_draft_retries))
        _record("commit", bool(gen.get("chapter_written") or gen.get("seeded_draft")),
                ["chapters/第01章.md"],
                summary=("已采纳第 1 章" if gen.get("chapter_written")
                         else "草稿已落盘（P1 未过，未采纳）" if gen.get("seeded_draft")
                         else "未写入"))
    except Exception:  # noqa: BLE001
        pass

    # 阶段H：把节点链结果落进 node_runs 表（6 态状态机数据层）；失败不阻断开书
    if _task_id:
        try:
            from server.services.node_runner import persist_results

            async with factory() as _node_s:
                await persist_results(
                    _node_s, _task_id, _runner.results,
                    book_id=book_id, workflow=workflow,
                )
                await persist_node_retries(
                    _node_s, _task_id, _runner.retry_log,
                    book_id=book_id, workflow=workflow,
                )
                await _node_s.commit()
        except Exception as e:  # noqa: BLE001
            gen["node_runs_error"] = str(e)[:200]

    gen["bootstrap"] = {
        # 2026-12-09 加：节点链报告（对标官方 9 agent 的 session + 交接摘要）
        "node_chain": _runner.report(),
        "title": core.get("title"),
        "book_name": book.name,
        "rename_info": rename_info,
        "logline": core.get("logline"),
        "model": _core_state.get("model"),
        "world_model": _world_state.get("model"),
        "volume_outline": volume_info or None,
        "book_consistency": consistency_report,
        "card_tone_leaks": _card_tone_leaks,
        # 阶段K（G-01）：降级但不静默；全绿场景为 []
        "degraded": degraded,
        "card_model": _card_state.get("model"),
        # 阶段AE：节点级重试审计（attempt+失败原因+correction），与 node_runs 同源
        "node_retries": list(_runner.retry_log),
        "files": sorted(core_files) + sorted(world_files) + sorted(card_files),
        "world_graph": "canon/世界观图谱.json",
        "world_graph_counts": graph.get("assessment", {}).get("counts"),
        "chapter_title": card.get("chapter_title"),
        "chapter_card": "outlines/02_章纲卡/第01章.md",
        "assets_sync": assets_sync,
    }
    if is_minimal(structure):
        gen["bootstrap"]["structure"] = structure
    return gen
