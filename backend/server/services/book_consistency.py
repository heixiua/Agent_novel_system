"""阶段 I2：书级材料一致性确定性机检（代码能算的量，T7）。

覆盖 4 类产出一致性缺陷：
1. 卷弧弧界覆盖 1..本卷末章，无缝无重叠（P1）；
2. 总纲/卷纲出现的「第N章」不得大于本卷末章（P1）；
3. 卷纲声明的节奏密度数字必须与章位表实际一致（P1）；
4. 卷纲/总纲/故事线中的高置信人名错字必须对照角色卡（P2 提示）。

阈值与级别常量只在本模块定义（单一来源）；prompt 侧通过
`BIG_PAYOFF_MAX_GAP` / `min_big_payoffs()` 取用，不另写死。
"""
from __future__ import annotations

import math
import re
from typing import Any

P1 = "P1"
P2 = "P2"

ARC_START_CHAPTER = 1
BIG_PAYOFF_MAX_GAP = 5
MIN_BIG_PAYOFFS = 4

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}

# 常见单姓，用于把「秦九斤」这类近形错字与普通词语区分开。
_COMMON_SURNAMES = set(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
    "戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史"
    "唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟"
    "平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项"
    "祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田"
    "樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左"
    "石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段"
    "富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖"
    "武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙"
    "池乔阴郁胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍却璩桑桂濮牛寿"
    "通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖"
    "庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁"
    "勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯"
    "盖益桓公"
)

_ARC_HEADING_RE = re.compile(
    r"^\s*#{2,4}\s*弧\s*(\d+)\s*[：:]\s*(.*?)\s*[（(]\s*第\s*(\d+)\s*(?:章)?\s*"
    r"[-–—~～至到]\s*第?\s*(\d+)\s*章\s*[）)]\s*$"
)
_CHAPTER_MENTION_RE = re.compile(
    r"第\s*(\d+)\s*(?:章|[-–—~～至到]\s*第?\s*(\d+)\s*章)"
)
_NUM_TOKEN = r"[0-9零〇一二两三四五六七八九十百]+"


def min_big_payoffs(chapter_count: int) -> int:
    """按最大间隔常量反推最少需要几处大兑现（覆盖首尾）。"""
    n = max(1, int(chapter_count or 1))
    need = math.ceil((n - 1) / BIG_PAYOFF_MAX_GAP) + 1
    return max(MIN_BIG_PAYOFFS, need)


def main_chapter_positions(chapter_count: int, main_nodes: int = 12) -> list[int]:
    """确定性地把主线节点均匀铺到卷内（默认 12 个，随章数收紧）。"""
    n = max(1, int(chapter_count or 1))
    m = max(1, min(int(main_nodes or 12), n))
    if m == 1:
        return [1]
    return sorted({1 + (i * (n - 1)) // (m - 1) for i in range(m)})


def payoff_chapter_positions(chapter_count: int) -> list[int]:
    """确定性地给出大兑现章位（相邻章号差 ≤ BIG_PAYOFF_MAX_GAP，覆盖首尾）。"""
    n = max(1, int(chapter_count or 1))
    need = min_big_payoffs(n)
    if need <= 1:
        return [1]
    return sorted({1 + (i * (n - 1)) // (need - 1) for i in range(need)})


def _parse_cn_number(token: str) -> int | None:
    """把「四十」「十七」或阿拉伯数字转成 int；解析失败返回 None。"""
    s = str(token or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, current = 0, 0
    for ch in s:
        if ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
        elif ch == "十":
            if current == 0:
                current = 1
            total += current * 10
            current = 0
        elif ch == "百":
            if current == 0:
                current = 1
            total += current * 100
            current = 0
        else:
            return None
    return total + current


def _issue(code: str, level: str, message: str, source: str, detail: dict[str, Any] | None = None) -> dict:
    return {
        "code": code,
        "level": level,
        "message": message,
        "source": source,
        "detail": detail or {},
    }


def _parse_arcs(arc_md: str) -> list[dict]:
    arcs: list[dict] = []
    for line in (arc_md or "").replace("\r\n", "\n").splitlines():
        m = _ARC_HEADING_RE.match(line.strip())
        if not m:
            continue
        arcs.append({
            "index": int(m.group(1)),
            "name": m.group(2).strip(),
            "start": int(m.group(3)),
            "end": int(m.group(4)),
        })
    return arcs


def _check_arc_coverage(arc_md: str, chapter_count: int, issues: list[dict], stats: dict) -> None:
    arcs = _parse_arcs(arc_md)
    stats["arcs"] = arcs
    if not arcs:
        issues.append(_issue(
            "arc_missing", P1,
            "未识别到卷弧弧界（要求 `### 弧N：弧名（第X–Y章）`）", "arc",
        ))
        return

    for a in arcs:
        if a["start"] < ARC_START_CHAPTER or a["end"] < a["start"] or a["end"] > chapter_count:
            issues.append(_issue(
                "arc_range_invalid", P1,
                f"弧{a['index']} 章界第{a['start']}–{a['end']}章不合法（应在第1–{chapter_count}章内）",
                "arc", {"arc": a["index"], "start": a["start"], "end": a["end"]},
            ))

    intervals = sorted((a["start"], a["end"], a["index"]) for a in arcs)
    expected = ARC_START_CHAPTER
    for start, end, idx in intervals:
        if start > expected:
            issues.append(_issue(
                "arc_chapter_gap", P1,
                f"卷弧缺第{expected}–{start - 1}章无弧（弧{idx}从第{start}章起）",
                "arc", {"from": expected, "to": start - 1, "next_arc": idx},
            ))
        elif start < expected:
            overlap_end = min(end, expected - 1)
            if overlap_end >= start:
                issues.append(_issue(
                    "arc_chapter_overlap", P1,
                    f"卷弧第{start}–{overlap_end}章弧界重叠（弧{idx}与前一弧）",
                    "arc", {"from": start, "to": overlap_end, "arc": idx},
                ))
        expected = max(expected, end + 1)

    if expected <= chapter_count:
        issues.append(_issue(
            "arc_chapter_gap", P1,
            f"卷弧缺第{expected}–{chapter_count}章无弧（只覆盖到第{expected - 1}章）",
            "arc", {"from": expected, "to": chapter_count},
        ))


def _check_chapter_mentions(outline_md: str, volume_md: str, chapter_count: int, issues: list[dict], stats: dict) -> None:
    found_bad: dict[str, set[int]] = {}
    for source, text in (("outline", outline_md or ""), ("volume", volume_md or "")):
        for line in text.replace("\r\n", "\n").splitlines():
            for m in _CHAPTER_MENTION_RE.finditer(line):
                nums = [int(g) for g in m.groups() if g]
                for n in nums:
                    if n > chapter_count or n < 1:
                        found_bad.setdefault(source, set()).add(n)
    stats["out_of_range_chapters"] = {k: sorted(v) for k, v in found_bad.items()}
    labels = {"outline": "总纲", "volume": "卷纲"}
    for source, nums in found_bad.items():
        issues.append(_issue(
            "chapter_out_of_range", P1,
            f"{labels[source]}出现超出本卷第1–{chapter_count}章的章号："
            + "、".join(f"第{n}章" for n in sorted(nums)),
            source, {"chapters": sorted(nums), "chapter_count": chapter_count},
        ))


def _parse_chapter_table(volume_md: str) -> list[dict]:
    text = (volume_md or "").replace("\r\n", "\n")
    head = re.search(r"^##\s*二、卷内章位表.*$", text, re.M)
    if head:
        body = text[head.end():]
        nxt = re.search(r"^##\s+", body, re.M)
        if nxt:
            body = body[:nxt.start()]
    else:
        body = text
    rows: list[dict] = []
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        rows.append({
            "num": int(cells[0]),
            "event": cells[1],
            "node": cells[2],
        })
    return rows


def _node_ids(node_cell: str) -> set[str]:
    tokens = re.findall(r"([^\s/|｜,，、;；()（）]+)\s*/\s*(\d+)", node_cell or "")
    return {f"{label.strip()}/{num}" for label, num in tokens}


def _declared_count(text: str, label: str) -> int | None:
    m = re.search(rf"{label}节点\s*[：:]?\s*(?:共|一共|合计)?\s*({_NUM_TOKEN})\s*个", text or "")
    return _parse_cn_number(m.group(1)) if m else None


def _check_volume_self_consistency(volume_md: str, chapter_count: int, issues: list[dict], stats: dict) -> None:
    text = volume_md or ""
    rows = _parse_chapter_table(text)
    stats["chapter_table_rows"] = len(rows)
    if "## 二、卷内章位表" in text and not rows:
        issues.append(_issue(
            "chapter_table_missing", P1,
            "卷纲有章位表标题但没有可解析的逐章行（应为 `| 章 | 必须完成的事 | 线/节点 |`）",
            "volume",
        ))
    if rows:
        nums = sorted(r["num"] for r in rows)
        expected = list(range(1, chapter_count + 1))
        if nums != expected:
            missing = sorted(set(expected) - set(nums))
            extra = sorted(set(nums) - set(expected))
            detail_parts = []
            if missing:
                detail_parts.append("缺" + "、".join(str(n) for n in missing[:8])
                                    + ("…" if len(missing) > 8 else ""))
            if extra:
                detail_parts.append("多" + "、".join(str(n) for n in extra[:8])
                                    + ("…" if len(extra) > 8 else ""))
            if not detail_parts:
                detail_parts.append("有重复章号")
            issues.append(_issue(
                "chapter_table_rows_mismatch", P1,
                f"卷纲章位表应为第1–{chapter_count}章逐章一行（{chapter_count}行），实际{len(rows)}行："
                + "；".join(detail_parts),
                "volume", {"missing": missing, "extra": extra, "rows": len(rows)},
            ))

    main_ids: set[str] = set()
    branch_ids: set[str] = set()
    for r in rows:
        for nid in _node_ids(r["node"]):
            if nid.startswith("主线/"):
                main_ids.add(nid)
            else:
                branch_ids.add(nid)
    stats["main_nodes"] = sorted(main_ids)
    stats["branch_nodes"] = sorted(branch_ids)
    stats["actual_main_count"] = len(main_ids)
    stats["actual_branch_count"] = len(branch_ids)

    declared_main = _declared_count(text, "主线")
    declared_branch = _declared_count(text, "支线")
    stats["declared_main_count"] = declared_main
    stats["declared_branch_count"] = declared_branch
    if declared_main is not None and declared_main != len(main_ids):
        extra_msg = ""
        if all(x.startswith("主线/") for x in main_ids):
            expected_ids = {f"主线/{i:02d}" for i in range(1, declared_main + 1)}
            missing = sorted(expected_ids - main_ids)
            extra = sorted(main_ids - expected_ids)
            if missing:
                extra_msg += "（缺：" + "、".join(missing) + "）"
            if extra:
                extra_msg += "（多：" + "、".join(extra) + "）"
            if not extra_msg:
                extra_msg = "（有编号重复或未按 01..NN 编号）"
        issues.append(_issue(
            "main_node_count_mismatch", P1,
            f"卷纲声明主线节点{declared_main}个，但章位表实际去重后为{len(main_ids)}个{extra_msg}",
            "volume", {"declared": declared_main, "actual": len(main_ids), "ids": sorted(main_ids)},
        ))
    if declared_branch is not None and declared_branch != len(branch_ids):
        issues.append(_issue(
            "branch_node_count_mismatch", P1,
            f"卷纲声明支线节点{declared_branch}个，但章位表实际去重后为{len(branch_ids)}个",
            "volume", {"declared": declared_branch, "actual": len(branch_ids), "ids": sorted(branch_ids)},
        ))

    payoff_chapters = sorted({r["num"] for r in rows if "大兑现" in (r["event"] + r["node"])})
    gaps = [[a, b, b - a] for a, b in zip(payoff_chapters, payoff_chapters[1:])]
    stats["payoff_chapters"] = payoff_chapters
    stats["payoff_gaps"] = gaps

    m_pc = re.search(rf"大兑现\s*(?:共|一共|合计)?\s*({_NUM_TOKEN})\s*处", text)
    declared_payoff_count = _parse_cn_number(m_pc.group(1)) if m_pc else None
    stats["declared_payoff_count"] = declared_payoff_count
    if declared_payoff_count is not None and declared_payoff_count != len(payoff_chapters):
        issues.append(_issue(
            "payoff_count_mismatch", P1,
            f"卷纲声明大兑现{declared_payoff_count}处，但章位表实际标出{len(payoff_chapters)}处",
            "volume", {"declared": declared_payoff_count, "actual": len(payoff_chapters),
                       "chapters": payoff_chapters},
        ))

    declared_gap = None
    for pat in (
        rf"(?:相邻两处|相邻|两个)大兑现[^。\n]{{0,12}}?间隔\s*[^。\n]{{0,8}}?(?:不超过|≤|<=|至多|最多)\s*({_NUM_TOKEN})\s*章",
        rf"大兑现[^。\n]{{0,30}}?间隔\s*[^。\n]{{0,8}}?(?:不超过|≤|<=|至多|最多)\s*({_NUM_TOKEN})\s*章",
    ):
        m_gap = re.search(pat, text)
        if m_gap:
            declared_gap = _parse_cn_number(m_gap.group(1))
            break
    stats["declared_payoff_interval"] = declared_gap
    if declared_gap is not None and gaps:
        exceeded = [g for g in gaps if g[2] > declared_gap]
        if exceeded:
            a, b, gap = exceeded[0]
            issues.append(_issue(
                "payoff_gap_exceeded", P1,
                f"卷纲声明相邻大兑现间隔不超过{declared_gap}章，但章位表第{a}→{b}章相隔{gap}章",
                "volume", {"declared": declared_gap, "gaps": gaps, "violations": exceeded},
            ))


def _known_character_names(core: dict) -> list[str]:
    names: set[str] = set()
    p = (core or {}).get("protagonist")
    if isinstance(p, dict) and p.get("name"):
        names.add(str(p.get("name")).strip())
    for c in (core or {}).get("characters") or []:
        if isinstance(c, dict):
            n = str(c.get("name") or "").strip()
            if n:
                names.add(n)
        elif isinstance(c, str) and c.strip():
            names.add(c.strip())
    names.discard("")
    return sorted(names, key=lambda s: (-len(s), s))


def _near_typos(text: str, known_names: list[str]) -> set[tuple[str, str]]:
    """高置信近形错字：同长度、仅 1 字不同、首字为常见姓（或同姓）。"""
    known_set = set(known_names)
    found: set[tuple[str, str]] = set()
    if not text or not known_names:
        return found
    for seg_m in re.finditer(r"[\u4e00-\u9fff]+", text):
        seg = seg_m.group(0)
        for known in known_names:
            if len(known) < 3:
                continue
            L = len(known)
            if len(seg) < L:
                continue
            for i in range(0, len(seg) - L + 1):
                cand = seg[i:i + L]
                if cand == known or cand in known_set:
                    continue
                diff = [j for j in range(L) if cand[j] != known[j]]
                if len(diff) != 1:
                    continue
                if cand[0] in _COMMON_SURNAMES or cand[0] == known[0]:
                    found.add((cand, known))
    return found


def _check_names(texts: dict[str, str], known_names: list[str], issues: list[dict], stats: dict) -> None:
    typos: dict[tuple[str, str], set[str]] = {}
    for source, text in texts.items():
        for wrong, correct in _near_typos(text or "", known_names):
            typos.setdefault((wrong, correct), set()).add(source)
    stats["name_typos"] = [
        {"found": w, "expected": c, "sources": sorted(srcs)}
        for (w, c), srcs in sorted(typos.items())
    ]
    labels = {"volume": "卷纲", "outline": "总纲", "story": "故事线"}
    for (wrong, correct), sources in sorted(typos.items()):
        src_label = "/".join(labels.get(s, s) for s in sorted(sources))
        issues.append(_issue(
            "name_typo", P2,
            f"疑似人名错字：{src_label}出现「{wrong}」，角色卡姓名为「{correct}」",
            ",".join(sorted(sources)), {"found": wrong, "expected": correct, "sources": sorted(sources)},
        ))


# 2026-12-20 阶段Q（方案1/2）：断掉“卷纲对标回看口气 → 章纲卡声纹抄录”的传导链。
# 只做 P2 告警，不阻断；两段各自命中口气词且同段没有「脾气钩子」才报。
_VOLUME_TONE_RE = re.compile(r"冷硬|克制|报价.{0,12}抱怨|语气|口吻|腔调")
_CARD_TONE_RE = re.compile(r"冷硬|克制|像在算账|报价先于")
_HOOK_MARK = "脾气钩子"


def _volume_benchmark_segment(volume_md: str) -> str:
    """截取卷纲「对标回看」段：跳过标题里的“对标回看”，从正文项到下一个加粗小节/二级标题。"""
    text = (volume_md or "").replace("\r\n", "\n")
    m = None
    for mm in re.finditer(r"对标回看", text):
        line_start = text.rfind("\n", 0, mm.start()) + 1
        if not re.match(r"^#{1,4}\s", text[line_start:mm.start()]):
            m = mm
            break
    if not m:
        return ""
    rest = text[m.end():]
    end = re.search(r"\n\s*(?:\*\*节奏密度|#{1,4}\s)", rest)
    return rest[:end.start()] if end else rest


def _chapter_card_voice_segment(chapter_card_md: str) -> str:
    """截取章纲卡「给写手的口气与拍感」段（旧卡兼容「给写手的硬规则」）。"""
    text = (chapter_card_md or "").replace("\r\n", "\n")
    m = re.search(r"##\s*五、给写手的口气与拍感", text)
    if not m:
        # 旧 12 节卡：不删旧卡支持，仍按原硬规则段做口气机检。
        m = re.search(r"##\s*四、给写手的硬规则", text)
    if not m:
        return ""
    rest = text[m.end():]
    end = re.search(r"\n##\s", rest)
    return rest[:end.start()] if end else rest


def check_tone_leaks(*, volume_md: str = "", chapter_card_md: str = "") -> list[dict]:
    """机检口气指令传导（阶段Q，P2 告警）：

    1) 卷纲「对标回看」段命中冷硬/克制/报价…抱怨/语气/口吻/腔调，且同段无「脾气钩子」
       → `volume_tone_leak`「卷纲写了口气指令」；
    2) 章纲卡「给写手的硬规则」段命中冷硬/克制/像在算账/报价先于，且段内无「脾气钩子」
       → `card_tone_leak`「声纹抄了冷硬模板」。
    """
    issues: list[dict] = []
    vseg = _volume_benchmark_segment(volume_md)
    if vseg and _HOOK_MARK not in vseg:
        m = _VOLUME_TONE_RE.search(vseg)
        if m:
            issues.append(_issue(
                "volume_tone_leak", P2,
                f"卷纲写了口气指令（命中「{m.group(0)}」）：不学项只写情节结构/信息处理方式，"
                "口气由风格与角色声纹决定",
                "volume", {"match": m.group(0), "excerpt": vseg.strip()[:240]},
            ))
    cseg = _chapter_card_voice_segment(chapter_card_md)
    if cseg and _HOOK_MARK not in cseg:
        m = _CARD_TONE_RE.search(cseg)
        if m:
            issues.append(_issue(
                "card_tone_leak", P2,
                f"声纹抄了冷硬模板（命中「{m.group(0)}」）：一句话语气必须落成「脾气钩子「……」」，"
                "不得抄冷硬克制/像在算账/报价先于抱怨",
                "card", {"match": m.group(0), "excerpt": cseg.strip()[:240]},
            ))
    return issues


# ---------------------------------------------------------------- 阶段U：第1章设计机检（P2 告警，不阻断）
# 用户连判样张“一般”后对照《冒姓琅琊》第 1 章定位：卷纲/章纲卡把第 1 章写成了
# “一个半人 + 被扣光的信息 + 主角挨打”。三条机检：大兑现章不得纯被夺 / 第1章要有主角做成 /
# 第1章同场至少 2 个具名角色。主动动词表只在这一个地方定义（单一来源）。
_ACTIVE_DEED_VERBS = (
    "做成", "做到", "拿到", "拿回", "到手", "得手", "折现", "识破", "看穿", "试出",
    "试探", "反问", "套出", "逼住", "逼出", "逼问", "逼出", "拦住", "拦下", "挡住",
    "挡下", "反将", "赢", "赚", "占了", "占到便宜", "抢回", "夺回", "揪出", "拆穿",
    "点破", "算清", "算准", "对质", "质问", "盘问", "验出", "测出", "认出", "听出",
    "看出", "戳穿", "揭穿", "拿下", "讨回", "骗过", "诈出", "压住", "怼回", "回击",
    "试", "逼", "查清", "查实", "查到", "翻出", "翻到", "揪住", "抓住",
    "抢先", "换回", "挣到", "揭出", "揪", "抄下", "抄到", "记下", "写下", "撕下",
    "收进", "对完", "对上", "问清", "问出", "拨通", "拧开", "拍出", "刻上", "掏出",
    "摸出", "找出", "按住", "摁住", "堵住", "抢到", "抢下", "撞破", "摸清", "核实",
    "印证", "套住", "收下", "揽下", "顶下", "挣下",
)
_ACTIVE_DEED_RE = re.compile("|".join(sorted(set(_ACTIVE_DEED_VERBS), key=len, reverse=True)))
_PASSIVE_MARKERS = ("被", "遭", "挨")


def _has_active_deed(text: str) -> bool:
    """真·主动获益动作：命中主动动词，且该动词不是「被/遭/挨」引出的被动式。

    负例：`陈渡被门里的人支使，押金条被抽走` → 无主动动词 → False；
    `陈渡被人拦住` → 「拦住」前两字含「被」→ 判被动 → False；
    正例：`陈渡试出对方口音，拿到押金条` → True。
    """
    t = str(text or "")
    for m in _ACTIVE_DEED_RE.finditer(t):
        pre = t[max(0, m.start() - 2):m.start()]
        if any(p in pre for p in _PASSIVE_MARKERS):
            continue
        return True
    return False


def _chapter1_card_first_item(chapter_card_md: str) -> str:
    """取章纲卡「## 一、本章必发生的 3 件事」下的第 1 条（去编号）；阶段AI 极简卡「1 件事」同样可读。"""
    text = (chapter_card_md or "").replace("\r\n", "\n")
    m = re.search(r"^##\s*一、本章必发生的\s*[13]\s*件事\s*$", text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    end = re.search(r"^##\s+", rest, re.M)
    body = rest[:end.start()] if end else rest
    for line in body.splitlines():
        s = line.strip().lstrip("-*").strip()
        if not s:
            continue
        s = re.sub(r"^\d+\s*[.、)）]\s*", "", s).strip()
        if s:
            return s
    return ""


def _normalize_cast_names(chapter1_cast: Any) -> list[str]:
    """把 chapter1_cast（list[str] / list[dict{name}] / 出场表 md 文本）规整成去重人名列表。"""
    if chapter1_cast is None:
        return []
    names: list[str] = []
    if isinstance(chapter1_cast, str):
        for line in chapter1_cast.replace("\r\n", "\n").splitlines():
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
    items = chapter1_cast if isinstance(chapter1_cast, (list, tuple, set)) else []
    for item in items:
        if isinstance(item, dict):
            n = str(item.get("name") or "").strip()
        else:
            n = str(item or "").strip()
        n = re.sub(r"[`*]", "", n).strip()
        if n and n not in names and n not in ("角色", "人物", "姓名"):
            names.append(n)
    return names


def check_chapter1_design(
    *,
    volume_md: str = "",
    chapter_card_md: str = "",
    chapter1_cast: Any = None,
    known_names: list[str] | None = None,
) -> list[dict]:
    """阶段U：第1章设计机检（三条 P2 告警，不阻断）。

    1) 大兑现章不得纯被夺：卷纲标「大兑现」的章，其章位表条目里必须出现主角主动获益动作；
    2) 第1章缺主角做成：章位表第 1 章行或章纲卡「本章必发生的 3 件事」第 1 条要含主动动词；
    3) 第1章同场具名角色 < 2（只有显式给了 chapter1_cast 才查，没给不误报）。
       — 给了 known_names（角色表）时只数「角色表内」的人名：像「302顾客 / 四层门前的人」
         这种非人名标签不算具名角色（阶段R 的出场表就是这么写的）。
    """
    issues: list[dict] = []
    rows = _parse_chapter_table(volume_md or "")

    # 1) 大兑现章不得纯被夺
    payoff_rows = [r for r in rows if "大兑现" in (r["event"] + r["node"])]
    passive_payoffs = [r["num"] for r in payoff_rows if not _has_active_deed(r["event"])]
    if passive_payoffs:
        chs = "、".join(str(n) for n in passive_payoffs)
        issues.append(_issue(
            "payoff_no_protagonist_gain", P2,
            f"大兑现章没有主角获益：第{chs}章标了「大兑现」，但章位表里没有主角主动做成/拿到/"
            "得手/折现/赢的动作；大兑现只能标在主角主动获益的章（只挨打、只被夺不得标大兑现）",
            "volume",
            {"chapters": passive_payoffs,
             "events": {str(r["num"]): r["event"] for r in payoff_rows
                        if r["num"] in passive_payoffs}},
        ))

    # 2) 第1章缺主角做成
    ch1_row = next((r for r in rows if r["num"] == 1), None)
    card_first = _chapter1_card_first_item(chapter_card_md or "")
    candidates: list[tuple[str, str]] = []
    if ch1_row and ch1_row["event"].strip():
        candidates.append(("volume", ch1_row["event"].strip()))
    if card_first:
        candidates.append(("card", card_first))
    if candidates and not any(_has_active_deed(t) for _, t in candidates):
        issues.append(_issue(
            "chapter1_no_active_deed", P2,
            "第1章缺主角做成：章位表第1章行与章纲卡第1条都没有主角主动做成的动作"
            "（做成/拿到/识破/套出/逼住/拦住…）；第1条必须是「主角主动做成的动作 + 结果」",
            ",".join(src for src, _ in candidates),
            {"volume_row": (ch1_row["event"] if ch1_row else ""), "card_first_item": card_first},
        ))

    # 3) 第1章同行具名角色 < 2
    if chapter1_cast is not None:
        names = _normalize_cast_names(chapter1_cast)
        known = [str(n).strip() for n in (known_names or []) if str(n or "").strip()]
        if known:
            known_set = set(known)
            names = [n for n in names if n in known_set]
        if len(names) < 2:
            who = f"（{'、'.join(names)}）" if names else ""
            issues.append(_issue(
                "chapter1_cast_too_few", P2,
                f"第1章同行具名角色只有{len(names)}个{who}：第1章同场至少 2 个具名角色"
                "（角色表内）与主角有来有回≥3句对白，不许独角戏",
                "card", {"count": len(names), "names": names,
                         "filtered_by_known_names": bool(known)},
            ))
    return issues


# ---------------------------------------------------------------- 阶段V（V5）：章末钩子机检（P2 告警）
_CARD_HOOK_HEADINGS = ("## 三、章末钩子", "## 三、章末停点")
# 收束动作：退半步/关门/灯灭/把字念一遍 这类“收尾画面”不是钩子（要的是未解决的新问题/新信息/新威胁）
_CARD_HOOK_CLOSING_RE = re.compile(
    r"退[了后]?半步|退后半步|退了半步|关门|把门关|门合上|门板合|合拢|灯灭|灯灭了|拉灭|"
    r"念了一遍|念一遍|把.{0,6}念了一遍|转身离开|回屋|合上册子|合上本子|攥紧册子"
)


def _chapter_card_hook_segment(chapter_card_md: str) -> str:
    """取章纲卡第三节正文（新卡「三、章末钩子」，旧卡兼容「三、章末停点」）。"""
    text = (chapter_card_md or "").replace("\r\n", "\n")
    for h in _CARD_HOOK_HEADINGS:
        m = re.search(r"^##\s*" + re.escape(h[3:]) + r"\s*$", text, re.M)
        if m:
            rest = text[m.end():]
            end = re.search(r"^##\s+", rest, re.M)
            return (rest[:end.start()] if end else rest).strip()
    return ""


def check_card_hook(chapter_card_md: str) -> list[dict]:
    """V5：章纲卡第三节必须是「章末钩子」（未解决的新问题/新信息/新威胁），不得停在收束动作。

    - 第三节缺失（旧 12 节卡没有该节 → 不查，兼容）不报；有第三节但正文为空 → P2；
    - 正文命中收束动作（退半步/关门/灯灭/念了一遍…）→ P2 `card_hook_closing_action`；
    - ≤40 字只是写法提示，不设长度硬告警（避免误伤把新信息写顺的句子）。
    """
    issues: list[dict] = []
    text = (chapter_card_md or "").replace("\r\n", "\n")
    if not any(h in text for h in _CARD_HOOK_HEADINGS):
        return issues
    seg = _chapter_card_hook_segment(text)
    if not seg:
        issues.append(_issue(
            "card_hook_missing", P2,
            "章纲卡第三节（章末钩子）正文为空：必须写一句未解决的新问题 / 刚到手的新信息 / 刚冒出的威胁（≤40字）",
            "card", {"heading": "章末钩子"},
        ))
        return issues
    m = _CARD_HOOK_CLOSING_RE.search(seg)
    if m:
        issues.append(_issue(
            "card_hook_closing_action", P2,
            f"章末钩子停在收束动作（命中「{m.group(0)}」）：不接受退半步/关门/灯灭/把字念一遍这类收尾画面；"
            "要写未解决的新问题 / 刚到手的新信息 / 刚冒出的威胁（正例：「他听见下一遍报出来的名字，是自己的」）",
            "card", {"match": m.group(0), "excerpt": seg[:80]},
        ))
    return issues


def validate_book_consistency(
    *,
    core: dict,
    arc_md: str,
    outline_md: str,
    volume_md: str,
    chapter_count: int,
    story_md: str = "",
    chapter_card_md: str = "",
    chapter1_cast: Any = None,
    check_arc: bool = True,
) -> dict:
    """跑书级一致性机检 + 口气传导告警 + 第1章设计告警，返回 {ok, p1, p2, issues, stats}。"""
    n = max(1, int(chapter_count or 1))
    issues: list[dict] = []
    stats: dict[str, Any] = {"chapter_count": n}
    if check_arc:
        _check_arc_coverage(arc_md, n, issues, stats)
    _check_chapter_mentions(outline_md, volume_md, n, issues, stats)
    _check_volume_self_consistency(volume_md, n, issues, stats)
    _check_names(
        {"volume": volume_md, "outline": outline_md, "story": story_md},
        _known_character_names(core), issues, stats,
    )
    tone_issues = check_tone_leaks(volume_md=volume_md, chapter_card_md=chapter_card_md)
    issues.extend(tone_issues)
    stats["tone_leaks"] = [i["code"] for i in tone_issues]
    ch1_issues = check_chapter1_design(
        volume_md=volume_md, chapter_card_md=chapter_card_md, chapter1_cast=chapter1_cast,
        known_names=_known_character_names(core),
    )
    issues.extend(ch1_issues)
    stats["chapter1_design"] = [i["code"] for i in ch1_issues]
    hook_issues = check_card_hook(chapter_card_md)
    issues.extend(hook_issues)
    stats["card_hook"] = [i["code"] for i in hook_issues]
    p1 = [i for i in issues if i["level"] == P1]
    p2 = [i for i in issues if i["level"] == P2]
    return {
        "ok": not p1,
        "p1": p1,
        "p2": p2,
        "issues": issues,
        "stats": stats,
    }


def format_issues(issues: list[dict], limit: int = 5) -> str:
    """把机检问题压成一行错误信息（给失败错误与重试提示用）。"""
    parts = [f"[{i.get('level')}][{i.get('code')}] {i.get('message')}" for i in (issues or [])[:limit]]
    if len(issues or []) > limit:
        parts.append(f"…另 {len(issues) - limit} 条")
    return "；".join(parts)