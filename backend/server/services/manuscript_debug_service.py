"""一致性捉虫服务（阶段AK · C3 人机协同写作工具）。

定位：**编辑时给人看的 P2 提示**，不是生成时的阻断门禁。
来源：C1 盲评（Gemini）点名的四类硬伤——数字前后打架、谁收钱/谁担人情对调、
同一个专名串到两件道具上、整句原样复制。

四个独立纯函数（都能单独单测、离线回放）：
- check_number_self_consistency：同主题金额前后对不上 / 数量级差一档 / 显式算式算错
- check_transaction_roles：同一笔钱的收付方（我退你/你收/我收/退我…）在正文里对调
- check_proper_noun_ownership：同一专名（2–4 字引号词）同时贴在两件不同载体上
- check_duplicate_sentences：归一后 ≥12 字的整句/分句在正文原样出现 ≥2 次

阶段AQ 新增两类复读拦截（同样 P2 不阻断）：
- check_mental_template_repeat：同类心理模板框架（咽话/算盘/心口一紧）同章每类 >2 次
- check_amount_motif_repeat：同一「核心数字+量词」组合（含中文数字归一、五十文=五十来文=50文）
  同章出现 >2 次（首次交代 + 一次回收为上限）

统一返回 issue：{level:"P2", kind, detail, quotes:[...], hint, source:"editor_debug"}。
level 永远 P2——不阻断、不影响采纳闸口（C3 定位是「提示人改」不是「卡住流程」）。
"""

from __future__ import annotations

import re
from typing import Any

SOURCE = "editor_debug"

KIND_NUMBER = "数字自洽"
KIND_ROLES = "钱流/权责对齐"
KIND_PROP = "专名归属"
KIND_DUP = "整句重复"
KIND_MENTAL = "心理模板复读"
KIND_AMOUNT = "账目复读"

_CN_DIGITS = {
    "零": 0, "〇": 0, "○": 0,
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}
_NUM_CHARS = "零〇○一二两三四五六七八九十百千万"


def _cn_to_int(s: str) -> int | None:
    """中文数字/阿拉伯数字转整数；无法解析返回 None。"""
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    # 逐位数字（如「五零四」「二〇二六」）
    if all(ch in _CN_DIGITS for ch in s):
        return int("".join(str(_CN_DIGITS[ch]) for ch in s))
    total = 0
    section = 0
    num = 0
    seen = False
    for ch in s:
        if ch in _CN_DIGITS:
            num = _CN_DIGITS[ch]
            seen = True
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if num == 0:
                num = 1
            section += num * unit
            num = 0
            seen = True
        elif ch == "万":
            if num:
                section += num
                num = 0
            if section == 0:
                section = 1
            total += section * 10000
            section = 0
            seen = True
        else:
            return None
    if not seen:
        return None
    res = total + section + num
    # 口语省略：「一百二」=120、「一千五」=1500（不是 102 / 1005）
    if len(s) >= 2 and s[-1] in _CN_DIGITS and s[-2] in _CN_UNITS and _CN_DIGITS[s[-1]] != 0:
        unit = _CN_UNITS[s[-2]]
        d = _CN_DIGITS[s[-1]]
        res = res - d + d * (unit // 10)
    return res


def _paras(text: str) -> list[str]:
    return [p.strip() for p in (text or "").split("\n") if p.strip()]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[。！？!?…\n]+", text or "") if s.strip()]


def _clip(s: str, limit: int = 46) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s if len(s) <= limit else s[:limit] + "…"


def _sent_at(para: str, pos: int) -> str:
    """取 pos 所在的句子（按句末标点切）。"""
    start = 0
    for m in re.finditer(r"[。！？!?…]", para):
        if m.end() <= pos:
            start = m.end()
        elif m.start() > pos:
            return para[start:m.start()].strip() or para
    return para[start:].strip() or para


def _issue(kind: str, detail: str, quotes: list[str], hint: str) -> dict[str, Any]:
    return {
        "level": "P2",
        "kind": kind,
        "detail": detail,
        "quotes": [q for q in quotes if q],
        "hint": hint,
        "source": SOURCE,
    }


# ---------------------------------------------------------------- 1. 数字自洽

_CURRENCY_RE = re.compile(r"([零〇○一二两三四五六七八九十百千万\d]+)\s*(块钱|块|元)")
# 「块」也是量词（一块抹布/一块硬纸板）：只有后接这些字/标点才当钱
_BLOCK_OK_AFTER = set("钱里头左右整的也都不没多少来上下把和跟就才还又再")
_MONEY_TOPIC_RE = re.compile(r"价|费|钱|账|收|退|付|赔|垫|买|卖|报价|收费|定金|流水|款|数目|工钱|工资")
_MAG_TEN_RE = re.compile(r"[几数上]十(?:块|元)")
_MAG_HUNDRED_RE = re.compile(r"[几数上]百(?:块|元)")
_MAG_ANCHORS = ("一天", "每天", "一晚上", "一晚", "一个月", "一月", "一炉", "一周", "一趟", "流水", "日入", "月入")
_ARITH_RE = re.compile(
    r"([零〇○一二两三四五六七八九十百千万\d]+)\s*(?:枚|个|桶|炉|次|件|斤|张|条|人)?\s*[×xX*乘]\s*"
    r"([零〇○一二两三四五六七八九十百千万\d]+)\s*(?:枚|个|桶|炉|次|件|斤|张|条|人)?\s*"
    r"(?:=|等于|得|共|合计|总共)\s*([零〇○一二两三四五六七八九十百千万\d]+)"
)


def _amounts_in_paras(paras: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for pi, p in enumerate(paras):
        for m in _CURRENCY_RE.finditer(p):
            raw, unit = m.group(1), m.group(2)
            val = _cn_to_int(raw)
            if val is None or val <= 0:
                continue
            if unit == "块":
                nxt = p[m.end():m.end() + 1]
                if nxt and re.match(r"[\u4e00-\u9fff]", nxt) and nxt not in _BLOCK_OK_AFTER:
                    continue  # 一块抹布 ≠ 一块钱
            out.append({
                "value": val,
                "raw": m.group(0),
                "para": pi,
                "pos": m.start(),
                "sent": _sent_at(p, m.start()),
            })
    return out


def check_number_self_consistency(text: str) -> list[dict[str, Any]]:
    """同一主题的金额前后自相矛盾（如报价「四十九块」下一行变「四十块」）。"""
    paras = _paras(text)
    mentions = _amounts_in_paras(paras)
    issues: list[dict[str, Any]] = []
    emitted: set[tuple[int, int]] = set()

    # 1) 邻近段落里的同主题金额：数值接近但不相等（≥10，比值 ≤1.5）
    for i, a in enumerate(mentions):
        for b in mentions[i + 1:]:
            if b["para"] - a["para"] > 2:
                break
            if a["value"] == b["value"]:
                continue
            lo, hi = sorted((a["value"], b["value"]))
            if lo < 10 or hi / lo > 1.5:
                continue
            pa, pb = paras[a["para"]], paras[b["para"]]
            if not (_MONEY_TOPIC_RE.search(pa) and _MONEY_TOPIC_RE.search(pb)):
                continue
            key = (lo, hi)
            if key in emitted:
                continue
            emitted.add(key)
            issues.append(_issue(
                KIND_NUMBER,
                f"同一笔钱的数前后对不上：一处写「{a['raw']}」，紧接着又写「{b['raw']}」"
                f"（{a['value']} ≠ {b['value']}）",
                [_clip(a["sent"]), _clip(b["sent"])],
                "把报价 / 收费统一成一个数：同一个数字全文只写一种。",
            ))

    # 2) 同主题数量级打架：「一天几十块」vs「一天几百块」
    mag10 = [m for p in paras for m in _MAG_TEN_RE.finditer(p)]
    mag100 = [m for p in paras for m in _MAG_HUNDRED_RE.finditer(p)]
    for m10 in mag10:
        p10 = next(i for i, p in enumerate(paras) if m10.start() <= len(p) and m10.group(0) in p)
        for m100 in mag100:
            p100 = next(
                (i for i, p in enumerate(paras) if m100.group(0) in p and abs(i - p10) <= 3), None
            )
            if p100 is None:
                continue
            shared = [w for w in _MAG_ANCHORS if w in paras[p10] and w in paras[p100]]
            if not shared:
                continue
            issues.append(_issue(
                KIND_NUMBER,
                f"同一件事的金额差了一个数量级：一处「{m10.group(0)}」，另一处「{m100.group(0)}」"
                f"（围绕「{shared[0]}」）",
                [_clip(_sent_at(paras[p10], m10.start())), _clip(_sent_at(paras[p100], m100.start()))],
                "算清一天/一炉到底多少钱，两处口径统一。",
            ))
            break

    # 3) 显式算式写错（「A×B=结果」）
    for m in _ARITH_RE.finditer(text or ""):
        a, b, c = (_cn_to_int(m.group(k)) for k in (1, 2, 3))
        if a is None or b is None or c is None:
            continue
        if a <= 0 or b <= 0:
            continue
        wrong = abs(a * b - c) > max(1, int(a * b * 0.1))
        if wrong:
            issues.append(_issue(
                KIND_NUMBER,
                f"算式对不上：{a}×{b} 应为 {a * b}，正文写的是 {c}",
                [_clip(m.group(0))],
                "先验算再写进对话，别让角色当面算错账。",
            ))
    return issues


# ---------------------------------------------------------------- 2. 钱流/权责对齐

_BARE_NUM_RE = re.compile(r"[零〇○一二两三四五六七八九十百千万\d]{2,}")
# 说话人（我）付钱 / 对方收钱
_PAY_RE = re.compile(
    r"(?:我|咱|俺)(?:先|来|去|自|替你|替人)?(?:退|赔|给|付|还|垫|补|借)你"
    r"|(?:^|[，。！？；：“”\"\s])(?:退|赔|给|付|还)你"
    r"|你(?:先|就|只管|再|先)?收"
    r"|我(?:替你|替人|先|来|去)?垫"
)
# 说话人（我）收钱 / 对方付钱
_RECEIVE_RE = re.compile(
    r"你(?:先|得|该|要|再|快)?(?:退|赔|给|付|还|补)我"
    r"|你(?:数|拿|递|交|塞)给我"
    r"|我(?:先|来|去|敢|只管|替他|替人)?收"
    r"|(?:退|赔|给|付|还)我"
)
_BEAR_SPEAKER_RE = re.compile(r"人情我担|我[^。！？]{0,10}担[^。！？]{0,6}人情")
_BEAR_OTHER_RE = re.compile(r"你[^。！？]{0,12}(?:替人|替这户)?担[^。！？]{0,6}人情")


def _sentence_amounts(sent: str) -> list[tuple[int, str]]:
    """抽句子里的金额锚点（≥10），返回 [(value, 原始写法)]（去重）。"""
    out: dict[int, str] = {}
    for m in _CURRENCY_RE.finditer(sent):
        v = _cn_to_int(m.group(1))
        if v is not None and v >= 10:
            out.setdefault(v, m.group(0))
    for m in _BARE_NUM_RE.finditer(sent):
        tok = m.group(0)
        v = _cn_to_int(tok)
        if v is not None and v >= 10:
            out.setdefault(v, tok)
    return [(v, raw) for v, raw in out.items()]


def _sentence_dirs(sent: str) -> set[str]:
    dirs: set[str] = set()
    if _PAY_RE.search(sent):
        dirs.add("pay")
    if _RECEIVE_RE.search(sent):
        dirs.add("recv")
    return dirs


def check_transaction_roles(text: str) -> list[dict[str, Any]]:
    """同一笔钱的收付方在正文里对调（「我退你」vs「退我的」/「你数给我」vs「你收」）。

    保守口径：只认带明确金额锚点（≥10）或「人情」的句子；不猜说话人，只查同一锚点是否
    同时出现「说话人付」与「说话人收」两种方向。宁漏勿误。
    """
    issues: list[dict[str, Any]] = []
    by_anchor: dict[Any, dict[str, list[str]]] = {}
    label: dict[Any, str] = {}
    for sent in _sentences(text):
        dirs = _sentence_dirs(sent)
        if dirs:
            for v, raw in _sentence_amounts(sent):
                label.setdefault(v, raw)
                slot = by_anchor.setdefault(v, {"pay": [], "recv": []})
                for d in dirs:
                    slot[d].append(_clip(sent))
        if "人情" in sent:
            if _BEAR_SPEAKER_RE.search(sent):
                slot = by_anchor.setdefault("人情", {"pay": [], "recv": []})
                slot["recv"].append(_clip(sent))  # 复用两个槽：recv=我担，pay=你担
                label["人情"] = "人情"
            if _BEAR_OTHER_RE.search(sent):
                slot = by_anchor.setdefault("人情", {"pay": [], "recv": []})
                slot["pay"].append(_clip(sent))
                label["人情"] = "人情"

    for anchor, slot in by_anchor.items():
        pay, recv = slot["pay"], slot["recv"]
        if not pay or not recv:
            continue
        if anchor == "人情":
            issues.append(_issue(
                KIND_ROLES,
                "「担人情」这份责任前后换了人担：一处说「我担」，另一处说「你担」",
                [pay[0], recv[0]],
                "把谁担人情写死：要么他担、要么你担，别在对话里来回推。",
            ))
            continue
        issues.append(_issue(
            KIND_ROLES,
            f"「{label[anchor]}」这笔钱前后收付方对调：一处是说话人付，另一处变成说话人收",
            [pay[0], recv[0]],
            "同一笔钱只认一个方向：谁收、谁退/赔，全文统一。",
        ))
    return issues


# ---------------------------------------------------------------- 3. 专名归属

_QUOTED_NAME_RE = re.compile(r"[“\"「]([\u4e00-\u9fff]{2,4})[”\"」]")
_CARRIER_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("催缴单", ("催缴单", "缴款单", "催款单")),
    ("账本", ("账本", "账簿", "账册")),
    ("封皮", ("封皮", "封面")),
    ("封条", ("封条",)),
    ("合同", ("合同", "契约", "协议")),
    ("标签", ("标签", "标牌")),
    ("信封", ("信封",)),
    ("簿子", ("失物簿", "簿子", "登记簿")),
    ("字条", ("字条", "纸条")),
    ("收据", ("收据",)),
    ("欠条", ("欠条", "借条")),
    ("清单", ("清单", "流水", "账单", "发票", "票据")),
    ("名册", ("名册", "花名册")),
    ("工牌", ("工牌", "铭牌", "招牌")),
    ("照片", ("照片",)),
    ("证件", ("证件", "执照", "身份证")),
)


def _carrier_hits(para: str) -> list[tuple[str, str]]:
    """段落里命中的载体组（按首次出现位置），返回 [(规范载体名, 命中词)]。"""
    hits: list[tuple[int, str, str]] = []
    for name, aliases in _CARRIER_GROUPS:
        pos = -1
        word = ""
        for a in aliases:
            p = para.find(a)
            if p >= 0 and (pos < 0 or p < pos):
                pos, word = p, a
        if pos >= 0:
            hits.append((pos, name, word))
    hits.sort()
    return [(name, word) for _, name, word in hits]


def check_proper_noun_ownership(text: str) -> list[dict[str, Any]]:
    """同一专名（2–4 字引号词）同时贴在两件不同载体上（如催缴单与账本封皮都印「贺九万」）。"""
    paras = _paras(text)
    found: dict[str, dict[str, list[str]]] = {}
    for p in paras:
        carriers = _carrier_hits(p)
        if not carriers:
            continue
        for m in _QUOTED_NAME_RE.finditer(p):
            token = m.group(1)
            for name, _word in carriers:
                found.setdefault(token, {}).setdefault(name, []).append(_clip(_sent_at(p, m.start())))
    issues: list[dict[str, Any]] = []
    for token, by_carrier in found.items():
        if len(by_carrier) < 2:
            continue
        names = list(by_carrier.keys())
        quotes = [by_carrier[n][0] for n in names[:2]]
        issues.append(_issue(
            KIND_PROP,
            f"专名「{token}」同时出现在两件不同东西上：{'、'.join(names[:3])}——像是串台",
            quotes,
            "确认这个名字到底属于哪件东西；两件道具印同一个名字，读者会当穿帮。",
        ))
    return issues


# ---------------------------------------------------------------- 4. 整句重复

_DUP_MIN_CHARS = 12


def _norm_sentence(s: str) -> str:
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", s or "")


def _clauses(text: str) -> list[tuple[str, int]]:
    """按句末标点 + 逗号/分号/冒号切成子句（保留原句，便于给原文引句）。"""
    out: list[tuple[str, int]] = []
    for pi, p in enumerate(_paras(text)):
        for sent in re.split(r"[。！？!?…]+", p):
            for part in re.split(r"[，,；;：:]+", sent):
                part = part.strip().strip("“”\"「」")
                if part:
                    out.append((part, pi))
    return out


def check_duplicate_sentences(text: str) -> list[dict[str, Any]]:
    """归一后 ≥12 字的整句/分句在正文原样出现 ≥2 次（Gemini 点名的一字不差复制）。"""
    groups: dict[str, list[tuple[str, int]]] = {}
    order: list[str] = []
    for part, pi in _clauses(text):
        key = _norm_sentence(part)
        if len(key) < _DUP_MIN_CHARS:
            continue
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append((part, pi))
    issues: list[dict[str, Any]] = []
    for key in order:
        occ = groups[key]
        if len(occ) < 2:
            continue
        first, second = occ[0], occ[1]
        issues.append(_issue(
            KIND_DUP,
            f"同一句 {len(key)} 个字原样出现 {len(occ)} 次（第 {first[1] + 1} 段 / 第 {second[1] + 1} 段）",
            [_clip(first[0], 60), _clip(second[0], 60)],
            "留一处最有力的，其余删掉或换成推进剧情的动作。",
        ))
    return issues


# ---------------------------------------------------------------- 5. 心理模板复读

# 可配置词表：同组任一框架命中都算这一类；同章每类 >2 次才报（保留首次+一次回收）。
MENTAL_TEMPLATE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("咽话吞话", (
        "咽回", "咽下", "咽了回", "把话吞回", "把话咽", "吞了回去", "话到嘴边又",
    )),
    ("算盘算账", (
        "算盘", "算了一笔账", "算一笔账", "心里的账", "心里那本账", "小算盘",
    )),
    ("心口一紧", (
        "心里一沉", "心头一凉", "心头一沉", "心里咯噔", "心往下一沉",
        "心口一紧", "心口发紧", "胸口一紧", "背脊一凉", "心里发紧",
    )),
)
MENTAL_MAX_PER_GROUP = 2


def check_mental_template_repeat(
    text: str,
    groups: tuple[tuple[str, tuple[str, ...]], ...] | None = None,
    limit: int = MENTAL_MAX_PER_GROUP,
) -> list[dict[str, Any]]:
    """同类高频心理模板框架同章 >limit 次 → P2 心理模板复读（列位置与引句）。"""
    groups = MENTAL_TEMPLATE_GROUPS if groups is None else groups
    paras = _paras(text)
    issues: list[dict[str, Any]] = []
    for name, patterns in groups:
        pats = sorted({p for p in patterns if p}, key=len, reverse=True)
        if not pats:
            continue
        rx = re.compile("|".join(re.escape(p) for p in pats))
        hits: list[dict[str, Any]] = []
        for pi, para in enumerate(paras):
            for m in rx.finditer(para):
                hits.append({
                    "raw": m.group(0),
                    "para": pi,
                    "pos": m.start(),
                    "sent": _sent_at(para, m.start()),
                })
        if len(hits) <= limit:
            continue
        where = "、".join(f"第{h['para'] + 1}段「{h['raw']}」" for h in hits[:4])
        issues.append(_issue(
            KIND_MENTAL,
            f"心理模板「{name}」同章出现 {len(hits)} 次（上限 {limit} 次，超出 {len(hits) - limit} 次）：{where}",
            [_clip(h["sent"]) for h in hits[:4]],
            f"同类心理动作只留最有力的一两处，其余换成推进剧情的动作/对白；别压下一个又冒另一个。",
        ))
    return issues


# ---------------------------------------------------------------- 6. 账目数字组合计频

# 只统计账目/比例相关量词；中文数字（八十）与阿拉伯数字（80）、带「来/多/余/把/出头」
# 的约数写法都归并为同一 (数值, 量词) 主题。
_AMOUNT_UNIT_RE = re.compile(
    r"([零〇○一二两三四五六七八九十百千万\d]+)"
    r"(?:来|多|余|把|出头)?\s*(文|两|贯|吊|串|钱|块|元|成|折)"
)
AMOUNT_MOTIF_MAX = 2
_AMOUNT_UNIT_NORM = {"元": "元", "块": "元"}


def check_amount_motif_repeat(text: str, limit: int = AMOUNT_MOTIF_MAX) -> list[dict[str, Any]]:
    """同一「核心数字+量词」组合同章 >limit 次 → P2 账目复读（中文数字归一）。"""
    paras = _paras(text)
    groups: dict[tuple[int, str], list[dict[str, Any]]] = {}
    order: list[tuple[int, str]] = []
    for pi, para in enumerate(paras):
        for m in _AMOUNT_UNIT_RE.finditer(para):
            val = _cn_to_int(m.group(1))
            unit = _AMOUNT_UNIT_NORM.get(m.group(2), m.group(2))
            if val is None or val <= 0:
                continue
            if m.group(2) == "块":
                nxt = para[m.end():m.end() + 1]
                if nxt and re.match(r"[\u4e00-\u9fff]", nxt) and nxt not in _BLOCK_OK_AFTER:
                    continue  # 一块抹布 ≠ 一块钱
            key = (val, unit)
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append({
                "raw": m.group(0).strip(),
                "para": pi,
                "pos": m.start(),
                "sent": _sent_at(para, m.start()),
            })
    issues: list[dict[str, Any]] = []
    for key in order:
        hits = groups[key]
        if len(hits) <= limit:
            continue
        val, unit = key
        raws = "、".join(dict.fromkeys(h["raw"] for h in hits))
        where = "、".join(f"第{h['para'] + 1}段「{h['raw']}」" for h in hits[:4])
        issues.append(_issue(
            KIND_AMOUNT,
            f"账目数字主题「{val}{unit}」同章出现 {len(hits)} 次（上限 {limit} 次，超出 {len(hits) - limit} 次；写法：{raws}）：{where}",
            [_clip(h["sent"]) for h in hits[:4]],
            "同一笔数目只保留首次交代 + 一次关键回收（最多 2 次）；其余改用代词/前后文承接，不要反复报数。",
        ))
    return issues


# ---------------------------------------------------------------- 汇总入口

CHECKS = (
    ("number_self_consistency", check_number_self_consistency),
    ("transaction_roles", check_transaction_roles),
    ("proper_noun_ownership", check_proper_noun_ownership),
    ("duplicate_sentences", check_duplicate_sentences),
    ("mental_template_repeat", check_mental_template_repeat),
    ("amount_motif_repeat", check_amount_motif_repeat),
)


def run_manuscript_debug(text: str) -> dict[str, Any]:
    """跑四类一致性捉虫。返回 gate_service / 前端都能直接用的结构。

    - 全部 issue 固定 level=P2、source=editor_debug（不阻断、不影响采纳）
    - checks / counts 标明每类是否跑通、各报几条（审计用）
    """
    text = text or ""
    issues: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    checks: dict[str, str] = {}
    errors: list[str] = []
    for key, fn in CHECKS:
        try:
            found = fn(text)
            checks[key] = "ok"
        except Exception as e:  # noqa: BLE001 —— 单类失败不拖累其他类，但如实标 failed
            found = []
            checks[key] = f"failed: {e}"
            errors.append(f"{key}: {e}")
        counts[key] = len(found)
        issues.extend(found)
    for it in issues:
        it["level"] = "P2"
        it["source"] = SOURCE
    return {
        "ok": not errors,
        "available": bool(text.strip()),
        "status": "ok" if not errors else "partial",
        "result": issues,
        "issues": issues,
        "p0": 0,
        "p1": 0,
        "p2": len(issues),
        "checks": checks,
        "counts": counts,
        "chars": len(re.findall(r"[\u4e00-\u9fff]", text)),
        "note": "一致性捉虫只是提示（全 P2，不阻断采纳）：数字 / 钱流 / 专名 / 重复句由人确认后再改。",
    }