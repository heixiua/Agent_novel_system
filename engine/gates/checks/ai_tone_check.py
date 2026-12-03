# -*- coding: utf-8 -*-
"""ai_tone_check.py — 去 AI 味检查器（2026-11-11）

## 来源

规则来自开源项目 writing-dna-skill 的 `lieflat-less-ai-tone`：
    https://github.com/larashero3-dotcom/writing-dna-skill
协议 MIT（见 03_协作/会话装填/skill/LICENSE-writing-dna-skill.txt）
规则原文：[03_协作/会话装填/skill/质检/less-ai-tone/SKILL.md](...)

## 为什么单独写一个而不直接调 skill

skill 是给 LLM 读的说明书。但其中 **8 条规则有明确触发标记**，可以纯代码判定，
秒级出结果、100% 稳定、不烧 token。剩下 3 条（相邻句同构、拟人喻体、
定语过长）需要语义判断，留给 LLM 或人。

## 与 style_rules.py 的分工

  style_rules.py    黑名单：禁用词、模板句（我们自己的）
  ai_tone_check.py  规则化：AI 腔句式（来自上游，有实测倍率）

两者互补，都要跑。

## 关键设计：白名单式

上游 SKILL.md 的核心约束是「没命中规则就逐字保留，不凭语感改」。
所以本模块**只报告**，不改写。改写由会话或人做，且必须守住信息守恒：
改写后的每个实词都要能在原文找到出处。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

# 每千字上限（依据上游实测的人类侧均值，取偏宽松值避免误杀）
THRESHOLDS = {
    "dash": 1.0,        # 破折号：人类 0.80/千字
    "colon_hint": 0.15, # 提示语冒号：人类 0.08
    "enum_comma": 2.0,  # 顿号罗列：人类 1.78
}


def _per_k(n: int, chars: int) -> float:
    return round(n / max(chars, 1) * 1000, 2)


# ─────────────────────────────────────────────────────────────────
# 规则 1：翻案腔
# 人类 0 / AI 高频。这是最典型的 AI 腔。
# ─────────────────────────────────────────────────────────────────
RE_FLIP = re.compile(
    r"不是[^，。！？；]{1,30}[，,]?\s*而是"
    # 2026-11-12 补：skill 文档（less-ai-tone SKILL.md L96）早已写明翻案腔
    # 还包括「不是 A，是 B」「不是 A。而是 B」「A 不重要，重要的是 B」，
    # 但这里一直只实现了「而是」形态 —— 于是第 1 章 4 处「不是A，是B」
    # 全部漏检，质检/打磨跑 novel_check 都报 P0=0，用户读了却觉得怪。
    # 文档定义了、代码没实现 = 守卫静默失效，与 world_check 缺 rules.yaml 同类。
    r"|不是[^，。！？；]{1,30}[，,]\s*(?!而)是"
    r"|不是[^，。！？；]{1,30}[。.]\s*而是"
    r"|[^，。！？；]{1,12}不重要[，,]\s*重要的是"
    # 2026-11-12 第二轮补（打磨会话实报）：
    # 「不在A，在B / 不在A，是B」变体，同样先立误解再推翻。
    # 之前第 1 章删过同款句，作家写第 2 章照旧稿复沓又带回来，
    # RE_FLIP 依旧 P0=0 放过 —— 守卫再次静默失效。
    # 排除「他不在登记台，在休息室」这类纯方位陈述：A 段须含
    # 判断/归因词（错/问题/原因/关键/根本/毛病/症结/不在话下 等）
    # 或以「错的不在 / 问题不在」起头。
    r"|(?:错|问题|原因|关键|根本|毛病|症结|差别|分寸)[^，。！？；]{0,8}不在[^，。！？；]{1,30}[，,]\s*(?:在|是)[^，。！？；]{1,30}"
    r"|错的不在[^，。！？；]{1,30}[，,]\s*在[^，。！？；]{1,30}"
    r"|并非[^，。！？；]{1,30}[，,]?\s*而是"
    r"|不在于[^，。！？；]{1,30}[，,]?\s*而在于"
    r"|与其说[^，。！？；]{1,30}[，,]?\s*不如说"
    r"|看似[^，。！？；]{1,20}[，,]?\s*实则"
    r"|表面[^，。！？；]{1,20}[，,]?\s*实际"
    r"|你以为[^。！？]{1,30}[，,]?\s*其实"
    # 「说到底」只在句首/标点后才算翻案腔起手式。
    # 否则「他说到底还是没答应」会被当成翻案腔（说到底=说/到底 分词），
    # 这是 P0 误报，会让作家白改一轮。
    r"|答案恰恰相反|回头才发现|(?<![一-龥])说到底"
)


# ─────────────────────────────────────────────────────────────────
# 规则 4：破折号滥用
# ─────────────────────────────────────────────────────────────────
RE_DASH = re.compile(r"——")


# ─────────────────────────────────────────────────────────────────
# 规则 5：提示语冒号（只抓提示语那类，普通冒号不动）
# 口诀：人类侧极低，稳定，可以放心查
# ─────────────────────────────────────────────────────────────────
RE_COLON_HINT = re.compile(
    r"(?:一句话总结|一句话概括|核心是|关键在于|原因如下|结论是|"
    r"本质上|换句话说|简单说|说白了)\s*[：:]"
)


# ─────────────────────────────────────────────────────────────────
# 规则 6：序数词当小标题（连续三个以上才报）
# ─────────────────────────────────────────────────────────────────
RE_ORDINAL_HEAD = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?[一二三四五六七八九十]、\S", re.M)


# ─────────────────────────────────────────────────────────────────
# 规则 7：拟人化喻体（理想化职业人格）
# ─────────────────────────────────────────────────────────────────
RE_ANTHRO = re.compile(
    r"像(?:一个|一位|个|位)(?:耐心的|沉默的|严格的|无形的|永不疲倦的|"
    r"智慧的|全能的|隐形的)?(?:导师|秘书|助手|顾问|管家|审查员|"
    r"实习生|守门人|法官|医生)"
    r"|相当于(?:一个|一位|个|位)(?:耐心的|沉默的|严格的|无形的)?"
    r"(?:导师|秘书|助手|顾问|管家|审查员|实习生|守门人)"
)


# ─────────────────────────────────────────────────────────────────
# 规则 8：把已有的具体数据写回概括表述
# 只在该段里同时有具体数字和概括词时才报
# ─────────────────────────────────────────────────────────────────
RE_VAGUE = re.compile(
    r"显著提升|大幅增长|明显改善|显著提高|大幅提升|"
    r"效率的提升|大量的|众多的|极大(?:地)?提高"
)
RE_NUMBER = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|倍|万|亿|千|百|个|人|天|年|月|小时|分钟|秒|元|块)")


# ─────────────────────────────────────────────────────────────────
# 规则 9：禁用起手式
# ─────────────────────────────────────────────────────────────────
RE_OPENER_BAN = re.compile(
    r"(?:^|(?<=[。！？\n]))\s*(?:说白了|说穿了|先说结论|直说吧)[，,]"
)


# ─────────────────────────────────────────────────────────────────
# 规则 10：翻译腔（只保留五种里可正则的三种）
# ─────────────────────────────────────────────────────────────────
RE_WHEN_CLAUSE = re.compile(r"^当[^。！？]{2,40}时[，,]", re.M)
# 句首连接词当路标（段首连续出现才算，这里只统计）
RE_CONNECT_HEAD = re.compile(
    r"(?:^|(?<=[。！？\n]))\s*(?:然而|因此|此外|与此同时|换言之|总而言之|"
    r"首先|其次|最后)[，,]"
)
RE_RESTATE = re.compile(r"这(?:意味着|表明|说明|就是)|换句话说[，,]")


# ─────────────────────────────────────────────────────────────────
# 规则 11：段首零主语评论
# ─────────────────────────────────────────────────────────────────
RE_ZERO_SUBJECT = re.compile(
    r"^(?:听起来|看起来|说白了|值得注意的是|更重要的是|关键在于|"
    r"问题在于|意味着|不难看出)[^。！？]{0,40}[。！？]",
    re.M)
RE_ANAPHOR = re.compile(r"[这那其此]|上面|上文|前面|刚才")


def check(text: str) -> Dict[str, Any]:
    """跑全部可代码化的规则。返回问题清单。"""
    chars = len(re.sub(r"\s", "", text or ""))
    issues: List[dict] = []

    def add(level: str, rule: str, hits: List[str], note: str = ""):
        if not hits:
            return
        issues.append({
            "level": level,
            "rule": rule,
            "count": len(hits),
            "per_1k": _per_k(len(hits), chars),
            "samples": hits[:4],
            "note": note,
        })

    # 1 翻案腔 —— 最典型，无条件报
    add("P0", "1.翻案腔（不是A而是B）",
        [m.group(0) for m in RE_FLIP.finditer(text)],
        "人类几乎不写这种句式。直接从正面下判断。")

    # 4 破折号 —— 超阈值才报
    dashes = RE_DASH.findall(text)
    if _per_k(len(dashes), chars) > THRESHOLDS["dash"]:
        add("P1", "4.破折号滥用", dashes,
            f"每千字 {_per_k(len(dashes), chars)} 处（人类均值 0.80）。"
            f"改完整句子或换逗号句号。")

    # 5 提示语冒号
    hints = [m.group(0) for m in RE_COLON_HINT.finditer(text)]
    add("P1", "5.提示语冒号", hints,
        "提示语不承担信息时删掉，直接写内容。")

    # 6 序数词小标题 —— 连续三个以上才报
    ords = RE_ORDINAL_HEAD.findall(text)
    if len(ords) >= 3:
        add("P1", "6.序数词当小标题", ords,
            "连续三个以上「一、二、三」编号的小标题。")

    # 7 拟人喻体
    add("P0", "7.拟人化喻体", [m.group(0) for m in RE_ANTHRO.finditer(text)],
        "「像一位耐心的导师」这类理想化职业人格比喻，人类极少用。")

    # 8 具体数据被写回概括
    for seg in re.split(r"\n\s*\n", text):
        if RE_NUMBER.search(seg) and RE_VAGUE.search(seg):
            add("P1", "8.具体数据写回概括",
                [m.group(0) for m in RE_VAGUE.finditer(seg)],
                "同段已有具体数字，却用「显著提升」概括。"
                "把数字提到概括词的位置。")
            break

    # 9 禁用起手式
    add("P1", "9.禁用起手式",
        [m.group(0).strip() for m in RE_OPENER_BAN.finditer(text)],
        "删掉「说白了」「先说结论」，直接给判断。")

    # 10 翻译腔（三种可正则的）
    add("P1", "10a.「当…时」前置从句",
        [m.group(0)[:40] for m in RE_WHEN_CLAUSE.finditer(text)],
        "中文更常把时间说明放句中或句后。")
    add("P1", "10b.句首连接词当路标",
        [m.group(0).strip() for m in RE_CONNECT_HEAD.finditer(text)],
        "「然而/因此/此外」放句首是英文习惯，中文多嵌在句中。")
    add("P1", "10c.「这意味着」式复述",
        [m.group(0) for m in RE_RESTATE.finditer(text)],
        "后一句与前一句同义时删掉复述。")

    # 11 段首零主语评论
    zs = []
    for m in RE_ZERO_SUBJECT.finditer(text):
        seg = m.group(0)
        if not RE_ANAPHOR.search(seg):
            zs.append(seg[:40])
    add("P1", "11.段首零主语评论", zs,
        "段首抛评论没交代对象，补个「这」或交代清楚。")

    p0 = sum(1 for i in issues if i["level"] == "P0")
    p1 = sum(1 for i in issues if i["level"] == "P1")

    return {
        "chars": chars,
        "p0_rules": p0,
        "p1_rules": p1,
        "issues": issues,
        "note": "这是**可代码化**的 8 条规则。"
                "另有 3 条需语义判断（相邻句同构、定语过长、比喻贴切度），"
                "由会话或人审。",
        "hard_rule": "只报告不改写。改写时守住信息守恒："
                     "改写后每个实词都要能在原文指出出处。",
    }


def _main() -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(description="去 AI 味检查（代码级）")
    ap.add_argument("--file", default=None, help="要检查的文本文件")
    ap.add_argument("--text", default=None, help="直接传文本")
    args = ap.parse_args()

    if args.file:
        t = Path(args.file).read_text(encoding="utf-8")
    elif args.text:
        t = args.text
    else:
        t = sys.stdin.read()

    r = check(t)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    # 2026-11-18 加：给 gate_all 一个可解析的尾行（原来只有 json，闸门读不到 P1/P2，
    # 这个工具做完了却一直没进闸，等于没做）。p1_rules = P1；p0_rules 也算阻塞级，归 P1。
    print(f"P1: {r.get('p1_rules', 0) + r.get('p0_rules', 0)}  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
