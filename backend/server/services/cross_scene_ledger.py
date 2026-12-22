# -*- coding: utf-8 -*-
"""阶段AO：跨场状态账本 + 两条假 C 真工程（代码级 P2 提示，不阻断采纳）。

定位：独立于 AK 四类（数字/钱流/专名/重复句）的跨场一致性账本，逐场抽取并做相邻比对：
1. 时间与环境：时辰 vs 光照方向物理冲突（上午却西窗斜光）；相邻场时辰跳跃但只交代了
   小半个时辰（时间硬跳）；同章天气自相矛盾（雨/雪/晴互斥）。
2. 角色当前状态：前文「暂押/收监」，后文直接「回家/回到书铺/走出县衙」但中间没有
   保释/改判/暂释交代；人物位置从 A 地跳到 B 地且中间无转移句。
3. 身份设定标签：正文过半后才首次出现「原身/穿越/夺舍/上辈子…」等穿越标签 → 硬贴。
4. 招牌动作计数：同一人物同一招牌动作（如压卷/压册）同章 ≥3 次 → 复读。

另含两条「假 C 真工程」的机器检查：
- 规则无代价：第 1 章章纲卡/章纲的规则段必须写清至少一个触发条件或代价/边界
  （触发/代价/边界/不能/耗/禁忌/限制/条件/后果…）；只写「会翻页能看到死期」不算。
- 结尾套话：正文结尾 200 字命中 ①对空气念对仗金句 ②明棋/暗棋/递刀/谁在背后等万能
  权谋套话 ③摘要式清单收尾（卷宗、户籍页、甲字第三帙）→ P2。

边界：全部 P2 提示级，不阻断；机器可查才报，查不准的标 unknown/跳过（宁漏勿误）。
"""
from __future__ import annotations

import re
from typing import Any

SOURCE = "cross_scene_ledger"

KIND_TIME = "时间与环境"
KIND_STATE = "角色状态"
KIND_IDENTITY = "身份标签"
KIND_ACTION = "招牌动作"
KIND_RULE_COST = "规则无代价"
KIND_ENDING = "结尾套话"

# ------------------------------------------------------------------ 公共小工具


def _clip(s: str, limit: int = 60) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s if len(s) <= limit else s[:limit] + "…"


def _han(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def _issue(
    kind: str, detail: str, quotes: list[str], hint: str, code: str,
    *, pos: int | None = None, para: int | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "level": "P2",
        "kind": kind,
        "code": code,
        "detail": detail,
        "quotes": [q for q in quotes if q],
        "hint": hint,
        "source": SOURCE,
    }
    # 阶段AU：带上正文位置，供 P2 旁注直接高亮（不给时由 quotes 兜底定位）
    if isinstance(pos, int) and not isinstance(pos, bool):
        out["pos"] = pos
        if isinstance(para, int) and not isinstance(para, bool):
            out["para"] = para
    return out


def _para_spans(text: str) -> list[tuple[int, int, int, str]]:
    """非空段落：[(段号1起, start, end, 段落文本)]。"""
    out: list[tuple[int, int, int, str]] = []
    idx = 0
    pos = 0
    for line in (text or "").splitlines(keepends=True):
        raw = line.rstrip("\r\n")
        if raw.strip():
            idx += 1
            start = pos + (len(raw) - len(raw.lstrip()))
            end = pos + len(raw.rstrip())
            out.append((idx, start, end, raw.strip()))
        pos += len(line)
    return out


def _para_of(spans: list[tuple[int, int, int, str]], pos: int) -> int:
    for idx, s, e, _ in spans:
        if s <= pos < e or (pos == e and idx):
            # 落在段尾/段间时归前一段
            return idx
    return spans[-1][0] if spans else 0


def _sentence_span(text: str, pos: int) -> tuple[int, int]:
    start = 0
    end = len(text)
    for m in re.finditer(r"[。！？!?…\n]", text or ""):
        if m.end() <= pos:
            start = m.end()
        elif m.start() >= pos:
            end = m.start()
            break
    return start, end


def _sentence_at(text: str, pos: int) -> str:
    s, e = _sentence_span(text, pos)
    return (text or "")[s:e].strip(' \t\r\n“”"「」')


# ------------------------------------------------------------------ 1. 时间与环境

_SHICHEN_START = {
    "子": 23, "丑": 1, "寅": 3, "卯": 5, "辰": 7, "巳": 9,
    "午": 11, "未": 13, "申": 15, "酉": 17, "戌": 19, "亥": 21,
}
_SHICHEN_OFFSET = {"初": 0, "一刻": 15, "二刻": 30, "三刻": 45, "四刻": 60, "正": 60,
                   "末": 90, "后": 30, "过后": 30}
_SHICHEN_RE = re.compile(r"([子丑寅卯辰巳午未申酉戌亥])时(初|正|一刻|二刻|三刻|四刻|末|过后|后)?")
_FUTURE_MARK_RE = re.compile(r"(明天|明日|明早|明晚|明儿|次日|翌日|后天|改日|来日|择日|下次)")
_DURATION_RE = re.compile(
    r"(小半个?时辰|半个?时辰|[一二两三四五六七八九十\d]+个?时辰|[一二两三四五六七八九十\d]+刻钟?)"
)
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}


def _parse_shichen(raw: str, suffix: str | None) -> int | None:
    """返回时辰对应的当日分钟数（子时跨日不处理，仅用于同日相邻比较）。"""
    m = _SHICHEN_RE.search(raw or "")
    if not m:
        return None
    ch = m.group(1)
    base_h = _SHICHEN_START.get(ch)
    if base_h is None:
        return None
    suf = suffix or ""
    off = _SHICHEN_OFFSET.get(suf, 30 if not suf else 0)
    return int(base_h * 60 + off)


def _extract_time_anchors(text: str, spans: list[tuple[int, int, int, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in _SHICHEN_RE.finditer(text or ""):
        before = (text or "")[max(0, m.start() - 6):m.start()]
        if _FUTURE_MARK_RE.search(before):
            continue  # 「明天未时」是约好的未来时辰，不是当前场景时间
        minutes = _parse_shichen(m.group(0), m.group(2))
        if minutes is None:
            continue
        out.append({
            "raw": m.group(0), "shichen": m.group(1),
            "minutes": minutes, "pos": m.start(),
            "para": _para_of(spans, m.start()),
            "sentence": _sentence_at(text, m.start()),
        })
    return out


_WEST_RE = re.compile(r"西(?:边|面|侧)?的?(?:高窗|窗子|窗户|窗)")
_EAST_RE = re.compile(r"东(?:边|面|侧)?的?(?:高窗|窗子|窗户|窗)")
_LIGHT_CTX_RE = re.compile(r"天光|日光|阳光|日头|斜光|光线|光|斜劈|斜照|斜入|斜射|照进|透进|射进|打进|映进")
_MORNING_HINT_RE = re.compile(r"清晨|早晨|一早|上午|天亮")
_EVENING_HINT_RE = re.compile(r"傍晚|黄昏|入夜|晚上|天黑")
_MORNING_SC = set("卯辰巳")
_EVENING_SC = set("酉戌")


def _extract_light_hints(text: str, spans: list[tuple[int, int, int, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, s, e, p in spans:
        for m in re.finditer(r"[^。！？!?…\n]+[。！？!?…]?", p):
            sent = m.group(0)
            if not _LIGHT_CTX_RE.search(sent):
                continue
            wm = _WEST_RE.search(sent)
            em = _EAST_RE.search(sent)
            if not wm and not em:
                continue
            direction = "west" if wm else "east"
            hit = wm or em
            out.append({
                "direction": direction, "raw": hit.group(0),
                "pos": s + m.start() + hit.start(),
                "para": idx, "sentence": sent.strip(),
            })
    return out


def _extract_weather(text: str, spans: list[tuple[int, int, int, str]]) -> list[dict[str, Any]]:
    pats = (
        ("snow", re.compile(r"大雪|小雪|细雪|落雪|下雪|化雪|积雪|雪片|雪花|鹅毛雪")),
        ("rain", re.compile(r"大雨|小雨|细雨|暴雨|阵雨|雨点|雨丝|雨水|落雨|下雨|一场雨")),
        ("clear", re.compile(r"放晴|晴朗|晴天|大太阳|日头毒|烈日")),
    )
    out: list[dict[str, Any]] = []
    for kind, rx in pats:
        for m in rx.finditer(text or ""):
            out.append({
                "kind": kind, "raw": m.group(0), "pos": m.start(),
                "para": _para_of(spans, m.start()),
                "sentence": _sentence_at(text, m.start()),
            })
    out.sort(key=lambda x: x["pos"])
    return out


def _parse_duration_minutes(token: str) -> float:
    if token.startswith("小半个"):
        return 30.0  # 小半个时辰 ≈ 半小时（比半个时辰还短）
    if token.startswith("半个"):
        return 60.0
    m = re.match(r"^([一二两三四五六七八九十\d]+)个?(时辰|刻钟?)", token)
    if not m:
        return 0.0
    raw, unit = m.group(1), m.group(2)
    if raw.isdigit():
        n = float(raw)
    elif raw == "十":
        n = 10.0
    else:
        n = float(_CN_NUM.get(raw, 1))
    return n * 120.0 if unit == "时辰" else n * 15.0


def _check_time_env(text: str, ledger: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    anchors: list[dict[str, Any]] = ledger["time_anchors"]
    lights: list[dict[str, Any]] = ledger["light_hints"]

    # 1) 时辰 vs 光照方向物理冲突
    for lh in lights:
        prev = [a for a in anchors if a["pos"] <= lh["pos"]]
        anchor = prev[-1] if prev else None
        sc = anchor["shichen"] if anchor else ""
        morning = bool(sc in _MORNING_SC) or bool(_MORNING_HINT_RE.search(lh["sentence"]))
        evening = bool(sc in _EVENING_SC) or bool(_EVENING_HINT_RE.search(lh["sentence"]))
        conflict = (lh["direction"] == "west" and morning) or (lh["direction"] == "east" and evening)
        if not conflict:
            continue
        time_raw = anchor["raw"] if anchor else ("清晨/上午" if morning else "傍晚")
        if lh["direction"] == "west":
            reason = f"{time_raw}是上午，太阳在东/东南，不可能写成「{lh['raw']}」斜照进来"
        else:
            reason = f"{time_raw}是傍晚，太阳在西边，不可能写成「{lh['raw']}」斜照进来"
        issues.append(_issue(
            KIND_TIME, f"时辰与光照方向物理冲突：{reason}",
            [anchor["sentence"] if anchor else "", lh["sentence"]],
            "按当时时辰重写光源方向：上午写东窗/东南天光，下午再写西窗；别让太阳逆着时辰走。",
            "time_light_conflict",
            pos=int(lh.get("pos", 0)),
            para=lh.get("para"),
        ))

    # 2) 相邻时辰跳跃无过渡（小半个时辰却跨两时辰）
    for a, b in zip(anchors, anchors[1:]):
        gap = b["minutes"] - a["minutes"]
        if gap <= 0:
            continue
        a_end = a["pos"] + len(a["raw"])
        between = text[a_end:b["pos"]]
        if re.search(r"次日|翌日|第二天|隔天|数日后|几日后|多日后|到了下午|到了傍晚|午后|傍晚|入夜|天黑", between):
            continue
        durs = list(_DURATION_RE.finditer(between))
        stated = sum(_parse_duration_minutes(m.group(0)) for m in durs)
        if durs:
            unexplained = gap - stated
            flagged = gap >= 150 and unexplained >= 120
        else:
            flagged = gap > 240
        if not flagged:
            continue
        dur_quote = ""
        if durs:
            dm = durs[0]
            dur_quote = _sentence_at(text, a_end + dm.start())
        detail = (
            f"时间跳跃无交代：从「{a['raw']}」到「{b['raw']}」跨约 {gap / 60:.2f} 小时"
            f"（≈{gap / 120:.2f} 个时辰）"
        )
        if durs:
            detail += (
                f"，中间交代的过渡只有「{durs[0].group(0)}」≈{stated / 60:.2f} 小时，"
                f"少了约 {(gap - stated) / 60:.2f} 小时（跳过午时/饭时无交代）"
            )
        else:
            detail += "，中间没有可追溯的时间过渡（半晌/次日/到了下午等）"
        issues.append(_issue(
            KIND_TIME, detail,
            [a["sentence"], dur_quote, b["sentence"]],
            "要么把过渡写足（候了一两个时辰/过了午时/未时才放签），要么把时辰锚改到对得上。",
            "time_jump",
            pos=int(b.get("pos", 0)),
            para=b.get("para"),
        ))

    # 3) 天气自相矛盾
    weather: list[dict[str, Any]] = ledger["weather"]
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for w in weather:
        by_kind.setdefault(w["kind"], []).append(w)
    pair: tuple[str, str] | None = None
    if "rain" in by_kind and "snow" in by_kind:
        pair = ("rain", "snow")
    elif "clear" in by_kind and ("rain" in by_kind or "snow" in by_kind):
        other = "rain" if "rain" in by_kind else "snow"
        pair = ("clear", other)
    if pair:
        a, b = by_kind[pair[0]][0], by_kind[pair[1]][0]
        label = {"rain": "下雨", "snow": "下雪", "clear": "放晴"}
        issues.append(_issue(
            KIND_TIME,
            f"同章天气自相矛盾：一处写「{a['raw']}」（{label[pair[0]]}），"
            f"另一处写「{b['raw']}」（{label[pair[1]]}）",
            [a["sentence"], b["sentence"]],
            "同一章同一时段只留一种天气；要变天必须写出变的过程。",
            "weather_conflict",
            pos=int(b.get("pos", 0)),
            para=b.get("para"),
        ))
    return issues


# ------------------------------------------------------------------ 2. 角色当前状态

_CUSTODY_RE = re.compile(r"暂押|收监|收押|关押|押入大牢|押进大牢|下狱|在押|拘押|羁押")
_RELEASE_RE = re.compile(r"保释|取保|交保|具保|改判|暂释|开释|释放|放人|放回|准予|无罪|撤案|销案|当堂放")
_RETURN_RE = re.compile(
    r"回家|回到[^。！？\n]{0,10}(?:家|书铺|铺子|住处|宅|院子|屋里|房中)|走出县衙|出了县衙|离开县衙|回府|回屋|回房|返家"
)

_LOCATIONS = (
    "县衙大堂", "县衙", "大堂", "公堂", "廊下", "书铺", "籍库", "后堂", "值房",
    "牢房", "大牢", "家中", "家里", "院子", "门口", "街口", "城外", "驿站",
    "酒楼", "茶楼", "住处",
)
_AMBIGUOUS_LOC = {"籍库", "家中", "家里", "院子", "门口", "街口", "城外", "驿站", "酒楼", "茶楼", "住处"}
_INHERENT_LOC = {"廊下", "门口", "街口", "城外", "家中", "家里"}
_LOC_SUFFIX_RE = re.compile(r"^(?:里|中|内|外|上|下|前|后|旁|边|东侧|西侧|门口)")
_LOCATION_RE = re.compile("|".join(re.escape(x) for x in sorted(_LOCATIONS, key=len, reverse=True)))
_LOC_PRE_RE = re.compile(r"(在|到|回|进|出|往|去|来|至|抵达|离开|押|带|候在|坐在|站在|跪在)[^。！？\n]{0,6}$")
_LOC_MOVE_RE = re.compile(
    r"回到|来到|带到|带回|走到|走出|走进|出了|进了|押往|押到|送往|移至|前往|赶往|返回|离开|退出|退到|转到|穿过|赶到|带到|领到|跟到"
)


def _extract_state(text: str, spans: list[tuple[int, int, int, str]]) -> dict[str, list[dict[str, Any]]]:
    def grab(rx: re.Pattern[str]) -> list[dict[str, Any]]:
        out = []
        for m in rx.finditer(text or ""):
            out.append({
                "raw": m.group(0), "pos": m.start(),
                "para": _para_of(spans, m.start()),
                "sentence": _sentence_at(text, m.start()),
            })
        return out

    locations: list[dict[str, Any]] = []
    for m in _LOCATION_RE.finditer(text or ""):
        raw = m.group(0)
        before = (text or "")[max(0, m.start() - 10):m.start()]
        sent = _sentence_at(text, m.start())
        if _FUTURE_MARK_RE.search(sent):
            continue
        after = (text or "")[m.end():m.end() + 4]
        marked = bool(_LOC_PRE_RE.search(before))
        if raw not in _INHERENT_LOC and not marked and not _LOC_SUFFIX_RE.search(after):
            # 裸词当机构/身份用（如「书铺东家」「籍库令史」「与籍库核验相关」）不算场景位置
            continue
        if raw in _AMBIGUOUS_LOC and raw not in _INHERENT_LOC and not marked:
            continue
        locations.append({
            "raw": raw, "pos": m.start(), "para": _para_of(spans, m.start()), "sentence": sent,
        })
    return {
        "custody": grab(_CUSTODY_RE),
        "releases": grab(_RELEASE_RE),
        "returns": grab(_RETURN_RE),
        "locations": locations,
    }


def _check_character_state(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    custody = ledger["custody"]
    releases = ledger["releases"]
    returns = ledger["returns"]
    seen: set[tuple[int, int]] = set()
    for ret in returns:
        prev = [c for c in custody if c["pos"] < ret["pos"]]
        if not prev:
            continue
        cust = prev[-1]
        if any(cust["pos"] < r["pos"] < ret["pos"] for r in releases):
            continue
        key = (cust["pos"], ret["pos"])
        if key in seen:
            continue
        seen.add(key)
        issues.append(_issue(
            KIND_STATE,
            f"「暂押/收监」落空：前文写「{cust['raw']}」，后文直接「{ret['raw']}」（回家/回铺），"
            "中间没有保释/取保/改判/暂释的交代",
            [cust["sentence"], ret["sentence"]],
            "二选一：补一句放人手续（候签=暂释/具保/改判），或把后场改成仍在押/押解途中。",
            "custody_missing_release",
            pos=int(ret.get("pos", 0)),
            para=ret.get("para"),
        ))

    locs = ledger["locations"]
    for a, b in zip(locs, locs[1:]):
        if a["raw"] == b["raw"]:
            continue
        between = (a.get("_text") or "")[a["pos"]:b["pos"]] if a.get("_text") else None
        if between is None:
            # run 阶段会把原文挂在 _text；单独调用时由 run 补齐
            between = ""
        if _LOC_MOVE_RE.search(between):
            continue
        issues.append(_issue(
            KIND_STATE,
            f"人物位置瞬移：前文在「{a['raw']}」，后文直接出现在「{b['raw']}」，中间没有转移动作/转场句",
            [a["sentence"], b["sentence"]],
            "补一句带人的动作（带到/押往/回到/走出）或时间地点转场；别让角色自己从 A 地跳到 B 地。",
            "location_teleport",
            pos=int(b.get("pos", 0)),
            para=b.get("para"),
        ))
    return issues


# ------------------------------------------------------------------ 3. 身份设定标签

_IDENTITY_RE = re.compile(r"原身|原主|穿越|穿来|穿到|魂穿|夺舍|上辈子|前世|异世")


def _extract_identity(text: str, spans: list[tuple[int, int, int, str]]) -> list[dict[str, Any]]:
    out = []
    for m in _IDENTITY_RE.finditer(text or ""):
        out.append({
            "raw": m.group(0), "pos": m.start(),
            "para": _para_of(spans, m.start()),
            "sentence": _sentence_at(text, m.start()),
        })
    return out


def _check_identity(text: str, ledger: dict[str, Any]) -> list[dict[str, Any]]:
    tags = ledger["identity_tags"]
    if not tags:
        return []
    first = tags[0]
    compact = re.sub(r"\s+", "", text or "")
    prefix = re.sub(r"\s+", "", (text or "")[:first["pos"]])
    ratio = len(prefix) / max(1, len(compact))
    prefix_han = _han(prefix)
    if ratio < 0.45 or prefix_han < 500:
        return []
    return [_issue(
        KIND_IDENTITY,
        f"身份标签硬贴：正文已过约 {ratio * 100:.0f}%（前 {prefix_han} 字没有任何原身/穿越/上辈子类铺垫），"
        f"才首次冒出「{first['raw']}」——前半段像本土老油条，后半段突然贴穿越标签",
        [first["sentence"]],
        "身份设定要么开篇就交代（穿来半年/脑子里多出一部书），要么先写足异样再点名；不要中后段补一句「原身」。",
        "identity_label_late",
        pos=int(first.get("pos", 0)),
        para=first.get("para"),
    )]


# ------------------------------------------------------------------ 4. 招牌动作计数

_SURNAMES = (
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘干解应宗丁宣邓郁单杭洪包诸左石崔吉龚程邢裴陆荣翁荀羊惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公"
)
_NAMES_STOP = {
    "时候", "时候", "于是", "非常", "东西", "明白", "高兴", "方向", "马上", "黄昏", "上面", "下面",
    "前面", "后面", "里头", "外头", "先生", "老爷", "大人", "公子", "掌柜", "东家", "抄手",
    "令史", "衙役", "自己", "什么", "怎么", "这里", "那里", "一个", "这个", "那个", "我们",
    "他们", "她们", "时候", "半晌", "白日", "平时", "方才", "正好", "刚才", "院子", "屋子",
    "店里", "铺里", "堂上", "堂下", "廊下", "门上", "心中", "手里", "脸上", "眼里", "口中",
}

_ACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("压卷册", re.compile(r"压(?:在|着|住|了)?(?:卷|册)(?:边|面|上|角|子)?")),
    ("磕头", re.compile(r"磕(?:了)?(?:第?[一二两三四五]?个?)?头")),
    ("抬手", re.compile(r"抬(?:起|了)?手")),
    ("垂眼", re.compile(r"垂(?:下|着|了)?眼(?:睛|帘|皮)?")),
    ("点头", re.compile(r"点(?:了)?(?:点)?头")),
    ("叹气", re.compile(r"叹(?:了)?(?:口)?气")),
    ("搁笔", re.compile(r"搁(?:下|了)?笔")),
    ("转身", re.compile(r"转(?:过|了)?身")),
    ("拱手", re.compile(r"拱(?:了)?(?:拱)?手")),
    ("皱眉", re.compile(r"皱(?:了)?(?:皱)?眉")),
    ("顿笔", re.compile(r"顿(?:了)?笔")),
)


def _auto_characters(text: str) -> list[str]:
    """从正文自动抽高频人名（姓+1 字，≥2 次，去掉常用词）。"""
    counts: dict[str, int] = {}
    for m in re.finditer(r"([" + _SURNAMES + r"])[\u4e00-\u9fff]", text or ""):
        w = m.group(0)
        if w in _NAMES_STOP:
            continue
        if w[1] in "的了是在和与就都也很不我你他她它们吗呢吧啊着过上下里中":
            continue
        counts[w] = counts.get(w, 0) + 1
    names = [w for w, c in counts.items() if c >= 2]
    names.sort(key=lambda w: (-counts[w], w))
    return names[:8]


def _extract_actions(
    text: str, spans: list[tuple[int, int, int, str]], characters: list[str]
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for label, rx in _ACTION_PATTERNS:
        per_hits: list[dict[str, Any]] = []
        for m in rx.finditer(text or ""):
            s0, e0 = _sentence_span(text, m.start())
            sent = (text or "")[s0:e0].strip()
            explicit = ""
            in_sent = [(nm, (text or "").find(nm, s0, e0)) for nm in characters]
            in_sent = [(nm, p) for nm, p in in_sent if p >= 0]
            if in_sent:
                before = [(nm, p) for nm, p in in_sent if p <= m.start()]
                if before:
                    explicit = max(before, key=lambda x: x[1])[0]
                else:
                    explicit = min(in_sent, key=lambda x: x[1])[0]
            per_hits.append({
                "label": label, "actor": explicit, "explicit": bool(explicit),
                "pos": m.start(), "para": _para_of(spans, m.start()),
                "sentence": sent, "raw": m.group(0),
            })
        if not per_hits:
            continue
        actors = {h["actor"] for h in per_hits if h["explicit"]}
        if len(actors) == 1:
            only = next(iter(actors))
            for h in per_hits:
                if not h["explicit"]:
                    h["actor"] = only
        hits.extend(per_hits)
    return hits


def _check_signature_actions(ledger: dict[str, Any], min_count: int = 3) -> list[dict[str, Any]]:
    counts: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for h in ledger["action_hits"]:
        if not h.get("actor"):
            continue
        counts.setdefault((h["actor"], h["label"]), []).append(h)
    issues: list[dict[str, Any]] = []
    for (actor, label), items in sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(items) < min_count:
            continue
        issues.append(_issue(
            KIND_ACTION,
            f"招牌动作复读：「{actor}」的「{label}」在本章出现 {len(items)} 次（同章上限 2 次）",
            [_clip(x["sentence"], 60) for x in items[:3]],
            "留前两次最有用的，第 3 次换成别的动作或直接删；别让同一招牌动作用来凑动作描写。",
            "signature_action_repeat",
            pos=items[0].get("pos"),
            para=items[0].get("para"),
        ))
    return issues


# ------------------------------------------------------------------ 场景账本

def _build_scenes(
    text: str,
    spans: list[tuple[int, int, int, str]],
    ledger: dict[str, Any],
) -> list[dict[str, Any]]:
    if not spans:
        return []
    para_bounds = [s for _, s, _e, _ in spans] + [len(text or "")]
    time_paras = {a["para"] for a in ledger["time_anchors"]}
    loc_by_para: dict[int, list[str]] = {}
    for loc in ledger["locations"]:
        loc_by_para.setdefault(loc["para"], []).append(loc["raw"])

    boundaries = [0]
    prev_loc = ""
    for i, (pidx, s, e, p) in enumerate(spans):
        if i == 0:
            if loc_by_para.get(pidx):
                prev_loc = loc_by_para[pidx][0]
            continue
        new_scene = False
        if pidx in time_paras:
            new_scene = True
        locs_here = loc_by_para.get(pidx, [])
        if locs_here and _LOC_MOVE_RE.search(p) and locs_here[0] != prev_loc:
            new_scene = True
        if new_scene:
            boundaries.append(i)
        if locs_here:
            prev_loc = locs_here[-1]
    boundaries.append(len(spans))

    def in_scene(item_pos: int, i0: int, i1: int) -> bool:
        s = spans[i0][1]
        e = spans[i1 - 1][2]
        return s <= item_pos < e

    scenes: list[dict[str, Any]] = []
    for si in range(len(boundaries) - 1):
        i0, i1 = boundaries[si], boundaries[si + 1]
        if i0 >= i1:
            continue
        s0, e0 = spans[i0][1], spans[i1 - 1][2]
        times = [f"{a['raw']}（{a['sentence']}）" for a in ledger["time_anchors"] if in_scene(a["pos"], i0, i1)]
        lights = [f"{h['raw']}（{h['sentence']}）" for h in ledger["light_hints"] if in_scene(h["pos"], i0, i1)]
        weather = [w["raw"] for w in ledger["weather"] if in_scene(w["pos"], i0, i1)]
        locs = [l["raw"] for l in ledger["locations"] if in_scene(l["pos"], i0, i1)]
        custody = [c["raw"] for c in ledger["custody"] if in_scene(c["pos"], i0, i1)]
        ident = [t["raw"] for t in ledger["identity_tags"] if in_scene(t["pos"], i0, i1)]
        acts: dict[str, int] = {}
        for h in ledger["action_hits"]:
            if h.get("actor") and in_scene(h["pos"], i0, i1):
                acts[f"{h['actor']}·{h['label']}"] = acts.get(f"{h['actor']}·{h['label']}", 0) + 1
        scenes.append({
            "scene": si + 1,
            "para_range": [spans[i0][0], spans[i1 - 1][0]],
            "text_range": [s0, e0],
            "time_anchors": times,
            "light": lights,
            "weather": weather,
            "locations": locs,
            "custody": custody,
            "identity_tags": ident,
            "actions": acts,
            "unknown": [
                k for k, v in (
                    ("weather", weather), ("time_anchors", times),
                ) if not v
            ],
        })
    return scenes


def build_cross_scene_ledger(text: str, characters: list[str] | None = None) -> dict[str, Any]:
    """抽一张跨场状态账本（四类原始抽取结果 + 分场记录）。"""
    text = text or ""
    spans = _para_spans(text)
    names = list(characters) if characters else _auto_characters(text)
    time_anchors = _extract_time_anchors(text, spans)
    light_hints = _extract_light_hints(text, spans)
    weather = _extract_weather(text, spans)
    state = _extract_state(text, spans)
    identity_tags = _extract_identity(text, spans)
    action_hits = _extract_actions(text, spans, names)
    for loc in state["locations"]:
        loc["_text"] = text
    ledger: dict[str, Any] = {
        "chars": len(text),
        "han": _han(text),
        "characters": names,
        "time_anchors": time_anchors,
        "light_hints": light_hints,
        "weather": weather,
        **state,
        "identity_tags": identity_tags,
        "action_hits": action_hits,
    }
    ledger["scenes"] = _build_scenes(text, spans, ledger)
    return ledger


def check_cross_scene_ledger(text: str, characters: list[str] | None = None) -> list[dict[str, Any]]:
    """跨场状态账本四类检查（时间与环境 / 角色状态 / 身份标签 / 招牌动作）。全 P2 提示。"""
    ledger = build_cross_scene_ledger(text, characters)
    issues: list[dict[str, Any]] = []
    issues.extend(_check_time_env(text or "", ledger))
    issues.extend(_check_character_state(ledger))
    issues.extend(_check_identity(text or "", ledger))
    issues.extend(_check_signature_actions(ledger))
    return issues


# ------------------------------------------------------------------ 两条假 C 真工程

_RULE_LINE_RE = re.compile(r"规则|规矩|能力|金手指|翻页|书页|死期|禁忌|代价|边界|触发")
_RULE_COST_RE = re.compile(
    r"触发|代价|边界|耗|消耗|禁忌|限制|条件|后果|换来|换取|"
    r"只有[^。；\n]{0,20}才|"
    r"不能(?!说|提|出|泄|写|让|被|把)|"
    r"不许(?!说|提|出|泄|写)"
)


def check_card_rule_cost(card_text: str, chapter_number: int = 1) -> list[dict[str, Any]]:
    """第 1 章章纲卡/章纲的规则段必须写清触发条件或代价/边界，缺失 → P2「规则无代价」。"""
    try:
        ch = int(chapter_number)
    except Exception:  # noqa: BLE001
        ch = 1
    if ch != 1:
        return []
    text = card_text or ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    rule_lines = [ln for ln in lines if "规则" in ln or "规矩" in ln]
    if not rule_lines:
        rule_lines = [ln for ln in lines if _RULE_LINE_RE.search(ln)]
    if not rule_lines:
        # 没有规则段 → 机器查不准，不硬报（unknown）
        return []
    if any(_RULE_COST_RE.search(ln) for ln in rule_lines):
        return []
    first = rule_lines[0]
    return [_issue(
        KIND_RULE_COST,
        "第 1 章章纲卡写到了金手指/规则，但没有写清至少一个触发条件或代价/边界"
        "（会耗什么、什么不能查、查错会怎样）；只写「会翻页能看到死期」不算立住规则",
        [_clip(first, 120)],
        "在规则段补一句硬边界：触发条件 / 代价 / 不能做什么 / 耗什么 / 查错后果。",
        "card_rule_no_cost",
    )]


_ENDING_WINDOW = 200
_ENDING_APHORISM_RES = (
    re.compile(r"值不值[^。！？]{0,16}(?:才知道|才晓得|自见分晓)"),
    re.compile(r"(?:是福是祸|是生是死|是输是赢|成不成|赢不赢|行不行)[^。！？]{0,16}(?:才知道|才晓得|自见分晓|尚未可知)"),
    re.compile(r"(?:明天|明日|往后|日后)[^。！？]{0,10}才知道"),
)
_ENDING_POWER_RE = re.compile(r"明棋|暗棋|递刀|谁在背后|背后递刀|棋手|棋子|局中人|棋盘|落子|执棋")
_ENDING_LIST_RE = re.compile(r"(?:[\u4e00-\u9fff]{2,10}、){2,}[\u4e00-\u9fff]{2,10}")


def check_ending_cliche(text: str, window: int = _ENDING_WINDOW) -> list[dict[str, Any]]:
    """结尾 window 字内命中反套话禁区（对仗金句 / 权谋套话 / 摘要清单）→ P2「结尾套话」。"""
    compact = re.sub(r"\s+", "", text or "")
    tail = compact[-max(1, int(window)):]
    if not tail:
        return []
    issues: list[dict[str, Any]] = []
    categories: list[tuple[str, str, str | None]] = []
    for rx in _ENDING_APHORISM_RES:
        m = rx.search(tail)
        if m:
            categories.append(("①对空气念对仗金句", "结尾对空气念对仗金句",
                              _clip(tail[max(0, m.start() - 12):m.end() + 6], 60)))
            break
    m = _ENDING_POWER_RE.search(tail)
    if m:
        categories.append(("②万能权谋套话（明棋/暗棋/递刀/谁在背后）", "结尾万能权谋套话",
                          _clip(tail[max(0, m.start() - 14):m.end() + 16], 60)))
    m = _ENDING_LIST_RE.search(tail)
    if m:
        categories.append(("③摘要式清单收尾（甲、乙、丙）", "结尾摘要式清单",
                          _clip(tail[max(0, m.start() - 6):m.end() + 4], 60)))
    for detail, short, quote in categories:
        issues.append(_issue(
            KIND_ENDING, f"{detail}：收尾落在套话/清单上，不是具体动作或具体物象",
            [quote or ""],
            "收尾停在具体动作或具体物象上；删掉对空气念的金句、明棋暗棋/递刀类套话、名词清单式总结。",
            "ending_cliche",
            pos=len(text.rstrip()) - 1,
        ))
    return issues


# ------------------------------------------------------------------ 汇总入口

def run_cross_scene_ledger(
    text: str,
    *,
    card_text: str = "",
    chapter_number: int = 1,
    characters: list[str] | None = None,
    ending_window: int = _ENDING_WINDOW,
) -> dict[str, Any]:
    """跑跨场状态账本（四类）+ 结尾套话；（给了 card_text 时）规则无代价。全 P2 不阻断。"""
    text = text or ""
    ledger = build_cross_scene_ledger(text, characters)
    checks: dict[str, str] = {}
    counts: dict[str, int] = {}
    issues: list[dict[str, Any]] = []
    # 四类账本类分组统计：时间与环境 / 角色状态 / 身份标签 / 招牌动作
    runners: list[tuple[str, Any]] = [
        ("time_environment", lambda: _check_time_env(text, ledger)),
        ("character_state", lambda: _check_character_state(ledger)),
        ("identity_tags", lambda: _check_identity(text, ledger)),
        ("signature_actions", lambda: _check_signature_actions(ledger)),
        ("ending_cliche", lambda: check_ending_cliche(text, window=ending_window)),
    ]
    if card_text:
        runners.append(("card_rule_cost", lambda: check_card_rule_cost(card_text, chapter_number)))
    for key, fn in runners:
        try:
            found = list(fn() or [])
            checks[key] = "ok"
        except Exception as e:  # noqa: BLE001
            found = []
            checks[key] = f"failed: {e}"
        counts[key] = len(found)
        issues.extend(found)
    if not card_text:
        checks["card_rule_cost"] = "unknown"
        counts["card_rule_cost"] = 0
    for it in issues:
        it["level"] = "P2"
        it["source"] = SOURCE
    return {
        "ok": all(v == "ok" or v == "unknown" for v in checks.values()),
        "available": bool(text.strip()),
        "status": "ok" if all(v == "ok" or v == "unknown" for v in checks.values()) else "partial",
        "issues": issues,
        "result": issues,
        "p0": 0,
        "p1": 0,
        "p2": len(issues),
        "checks": checks,
        "counts": counts,
        "ledger": ledger,
        "chars": len(text),
        "han": _han(text),
        "note": "跨场状态账本只是 P2 提示（不阻断采纳）：时间光照 / 角色状态 / 身份标签 / 招牌动作 / 规则代价 / 结尾套话，机器查不准的标 unknown 不硬报。",
    }