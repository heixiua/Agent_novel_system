# -*- coding: utf-8 -*-
"""阶段AW：硬事实卡 confirmed_facts（C3 人机协同）。

从磁盘可追溯来源抽取 5–10 条极简硬事实候选，供采纳草稿时人工勾选确认：
- chapter_continuity.json：时间锚点 / 地点 / 出场名单 / 章末 ending
- character_state.json：角色身份与本章处境变化
- cross_scene_ledger：custody / releases / returns / time_anchors / identity_tags
- canon/角色.md：角色卡身份简述（只取原文）
- canon/数值总账.json：本章数字条目（有就带上）

硬约束：宁少勿多；每条必须带 source；抽不到就跳过，绝不编造。
阶段BC 扩两类口径（仍确定性、不调模型）：
- deal：金额交易事实（成交金额 + 对象 + 事由；保留原文数字与单位）；
- event：已发生的关键场景事件（某人在某地做了动作并离开/完成，供下一章防重复出入）。
阶段BE 扩两处确定性口径（仍不调模型）：
- deal 识别扩展到实际交易/结算动作（吐回/抽成/分成/退/返/抹/让/收了/拿回/付/给了/抵/算/净落）；
- 新增 load_cumulative_facts：读 canon/confirmed_facts.json 中 <= 当前章的累积已确认条目。
人工确认后的条目落 `canon/confirmed_facts.json`：
  {"chapters": {"2": {"items": [{"key","text","source"}], "confirmed_at": "..."}}}
onebrain 注入累积已确认条目（见 onebrain_service.inputs_from_context）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from server.services.cross_scene_ledger import build_cross_scene_ledger

VALID_KEYS = ("time", "cast", "place", "prop", "number", "deal", "event", "hook")
MAX_ITEMS = 10
# 超额截断优先级：time/cast/hook 先保，再补 deal/event；其余靠后
KEY_PRIORITY = {
    "time": 0, "hook": 1, "cast": 2, "event": 3, "deal": 4,
    "prop": 5, "place": 6, "number": 7,
}
CONFIRMED_FACTS_REL = "canon/confirmed_facts.json"

# 阶段BC：金额交易 / 场景事件确定性词表（单一来源；宁漏勿滥）
_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
_NUM_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+")
_NON_PRICE_SUFFIX = set("点天日号年月岁个条家口层次张只件箱袋瓶斤折成哥叔爷婆姐弟妹")
_DEAL_CUE_RE = re.compile(r"成交|欠款|欠账|兑店款|兑店费")
# 阶段BE：实际交易/结算动作（抽成/吐回/抹零/算价等）+ 金额/比例
_NUM_PAT = _NUM_TOKEN_RE.pattern
_DEAL_ACTION_RE = re.compile(
    r"吐回|吐(?:一半|出来|出)|抽成|抽(?:了)?(?:" + _NUM_PAT + r"|半)?\s*成"
    r"|分成|退(?:了|回)?|返|抹|让|收了|收钱|收下|拿回|付(?:了)?|给了|抵"
    r"|算你|算作|算(?=\s*(?:你|他|她|我)?\s*(?:" + _NUM_PAT + r"))|净落"
)
_DEAL_AMOUNT_RE = re.compile(
    r"(?:" + _NUM_PAT + r")\s*块(?:\s*(?:" + _NUM_PAT + r")\s*毛(?:\s*(?:" + _NUM_PAT + r"))?)?"
    r"|(?:" + _NUM_PAT + r")\s*(?:块钱|元|毛|角|分(?!钟))"
    r"|(?:" + _NUM_PAT + r"|半)\s*成"
    r"|(?:" + _NUM_PAT + r")(?=\s*(?:一条|一单|一笔|抽))"
)
_MAX_ACTION_DEALS = 4
_DEAL_REASON_CUES = (
    ("消息费", "消息费"),
    ("合同底子", "查合同底子"),
    ("查查老骆", "查老骆合同底子"),
    ("打听", "打听消息"),
    ("货款", "货款"),
    ("货账", "货账"),
    ("喝酒", "请酒"),
)
_PLACE_TOKEN_PATTERN = (
    r"(?:(?:片区|巷口|巷尾|街口|街上|楼里|楼下|楼上|店里|小区|隔壁)?"
    r"(?:办公室|洗衣店|麻将馆|小卖部|铺子|店面|房间|大厅|走廊|楼道|院子))"
)
_PLACE_RE = re.compile(_PLACE_TOKEN_PATTERN)
_DEPART_FROM_RE = re.compile(
    r"从(?P<place>" + _PLACE_TOKEN_PATTERN + r")(?:里|里头|里面)?(?:出来|走出|离开)"
)
_DEPART_OBJ_RE = re.compile(
    r"(?:走出|出了|离开)(?P<place>" + _PLACE_TOKEN_PATTERN + r")"
)
_DEPART_TURN_RE = re.compile(r"(?:转身往外走|往外走|转身离开|转身走了|走了出去)")
_SENT_SPLIT_RE = re.compile(r"[。！？!?\n]+")


def parse_amount_token(token: Any) -> float | None:
    """把「四十五 / 三百八 / 45 / 7.5」这类金额字面解析为数值；解析不了返回 None。

    只用于金额对照，不做汇率/单位换算；保留“三万八=38000、一百五=150”的口语尾数写法。
    """
    s = re.sub(r"\s+", "", str(token or ""))
    s = re.sub(r"(?:块钱|块|元|钱|毛|角|分)$", "", s)
    if not s:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        try:
            return float(s)
        except ValueError:
            return None
    if not all((c in _CN_DIGITS or c in _CN_UNITS) for c in s):
        return None
    # 逐位数字（如 五零四 / 二〇二六）：按位拼接，避免被当成 4
    if len(s) >= 2 and all(c in _CN_DIGITS for c in s) and ("零" in s or "〇" in s):
        return float("".join(str(_CN_DIGITS[c]) for c in s))
    total = 0
    section = 0
    number = 0
    last_unit = 1
    for ch in s:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
            continue
        unit = _CN_UNITS[ch]
        if unit == 10000:
            section = (section + number) * unit
            total += section
            section = 0
            number = 0
            last_unit = unit
        else:
            if number == 0:
                number = 1
            section += number * unit
            number = 0
            last_unit = unit
    if number:
        if last_unit == 10000:
            section += number * 1000  # 三万八 → 38000
        elif last_unit == 1000:
            section += number * 100  # 一千五 → 1500
        elif last_unit == 100:
            section += number * 10  # 一百五 → 150
        else:
            section += number
    return float(total + section)


def extract_amount_values(text: Any) -> set[float]:
    """从一段文本抽所有金额候选的数值（用于“基数是否已登记”的对照，不追求语义完整）。"""
    out: set[float] = set()
    s = str(text or "")
    for m in _NUM_TOKEN_RE.finditer(s):
        token = m.group(0)
        after = s[m.end(): m.end() + 3]
        before = s[max(0, m.start() - 2): m.start()]
        if "第" in before:
            continue
        if after[:1] in _NON_PRICE_SUFFIX and after[:1] not in ("块", "元"):
            # 排除 六哥 / 七点 / 三天 / 三成 等非金额
            continue
        if after[:2] == "分钟":
            continue
        val = parse_amount_token(token)
        if val is not None:
            out.add(round(val, 4))
    return out


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else ""


def _read_json(p: Path) -> Any:
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return {}


def _clip(s: Any, limit: int = 90) -> str:
    text = re.sub(r"\s+", " ", str(s or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _md_sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    cur = ""
    buf: list[str] = []
    for line in (text or "").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = m.group(1).strip()
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return {k: v for k, v in out.items() if k}


def _role_cards(root: Path) -> dict[str, str]:
    return _md_sections(_read(root / "canon" / "角色.md"))


def _role_brief(cards: dict[str, str], name: str, limit: int = 55) -> str:
    body = cards.get(name) or ""
    if not body:
        return ""
    alias = ""
    paras: list[str] = []
    for raw in body.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("-"):
            m = re.match(r"^-\s*别名[：:]\s*(.+?)\s*$", s)
            if m:
                alias = m.group(1)
            continue
        m = re.match(r"^别名[：:]\s*(.+?)\s*$", s)
        if m:
            alias = m.group(1)
            continue
        if re.match(r"^(?:外貌|背景|表面追求|深层渴望|弱点|第一卷弧线|声纹|口气样本|禁|深层想要|错误相信|弱点诱饵|关系张力)[：:]", s):
            continue
        paras.append(s)
    brief = _clip(paras[0] if paras else "", limit)
    if alias and brief:
        return f"{brief}（别名：{alias}）"
    return brief or (f"别名：{alias}" if alias else "")


def _chapter_state_entries(state_doc: Any) -> dict[str, dict[str, Any]]:
    """把 character_state.json 规整为 {角色: 本章条目}。"""
    out: dict[str, dict[str, Any]] = {}
    chars = state_doc.get("characters") if isinstance(state_doc, dict) else None
    if not isinstance(chars, dict):
        return out
    return {str(k): v for k, v in chars.items() if isinstance(v, dict)}


def _entry_for_chapter(entries: Any, chapter: int) -> dict[str, Any] | None:
    if not isinstance(entries, list):
        return None
    for item in entries:
        if isinstance(item, dict) and int(item.get("chapter") or 0) == int(chapter):
            return item
    return None


def _chapter_path(root: Path, chapter: int) -> Path:
    for rel in (f"chapters/第{chapter:02d}章.md", f"chapters/第{chapter}章.md"):
        p = root / rel
        if p.is_file():
            return p
    return root / "chapters" / f"第{chapter:02d}章.md"


def _resolve_chapter_text(root: Path, chapter: int, draft_name: str = "") -> tuple[str, str]:
    """读本章正文：优先指定草稿；否则正式章；都没有时取本章最新草稿。返回 (text, source_rel)。"""
    name = Path(draft_name or "").name
    if name and name.endswith(".json"):
        dpath = root / "drafts" / name
        if dpath.is_file():
            data = _read_json(dpath)
            if isinstance(data, dict):
                return str(data.get("text") or ""), f"drafts/{name}"
    cpath = _chapter_path(root, chapter)
    if cpath.is_file():
        text = _read(cpath)
        if text.strip():
            return text, cpath.relative_to(root).as_posix()
    drafts = sorted(
        (root / "drafts").glob(f"ch{int(chapter):02d}_*.json") if (root / "drafts").is_dir() else [],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for dpath in drafts:
        data = _read_json(dpath)
        if isinstance(data, dict) and int(data.get("chapter") or 0) == int(chapter) and str(data.get("text") or "").strip():
            return str(data.get("text") or ""), f"drafts/{dpath.name}"
    return "", ""


def _number_items(root: Path, chapter: int) -> list[dict[str, Any]]:
    doc = _read_json(root / "canon" / "数值总账.json")
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            ch = int(it.get("chapter") or 0)
        except (TypeError, ValueError):
            ch = 0
        if ch == int(chapter):
            out.append(it)
    return out


def _last_price_before(context: str) -> str:
    """在“成交”前的议价上下文里找最后一个像价格的数字（跳过称谓/时辰/数量）。"""
    best = ""
    for m in _NUM_TOKEN_RE.finditer(context):
        token = m.group(0)
        before = context[max(0, m.start() - 1): m.start()]
        after = context[m.end(): m.end() + 3]
        if before and re.match(r"[\u4e00-\u9fff]", before):
            continue  # 嵌在名字/词里的数字（如“麻六”的六）不算报价
        if after[:1] in _NON_PRICE_SUFFIX:
            continue
        if after[:2] == "分钟":
            continue
        if parse_amount_token(token) is None:
            continue
        best = token
    return best


def _deal_reason(context: str) -> str:
    for cue, label in _DEAL_REASON_CUES:
        if cue in context:
            return label
    return "交易"


def _deal_parties(context: str, cast_names: list[str]) -> str:
    # 优先取“名字 + 说话/动作提示词”的在场双方，排除“贺九万那边”“仇弟回去”这类被提及的人
    single_cues = "说问答笑拨道喊掏擦拿推站坐转点抬：:"
    qualified: list[tuple[int, str]] = []
    fallback: list[tuple[int, str]] = []
    for name in cast_names:
        start = 0
        best_pos = -1
        while True:
            pos = context.find(name, start)
            if pos < 0:
                break
            best_pos = pos
            after = context[pos + len(name): pos + len(name) + 6]
            is_cue = (
                (after[:1] and after[0] in single_cues)
                or after.startswith(("回：", "回:", "回得", "回道", "回答"))
                or any(ch in after for ch in "说笑拨道喊")
            )
            if is_cue:
                qualified.append((pos, name))
                break
            start = pos + len(name)
        if best_pos >= 0:
            fallback.append((best_pos, name))
    hits = qualified if len({n for _, n in qualified}) >= 2 else fallback
    hits.sort()
    names: list[str] = []
    for _, name in hits:
        if name not in names:
            names.append(name)
    if not names:
        return "交易双方"
    if len(names) == 1:
        return names[0] + "、对方"
    # 取最早与最晚出现的两个合格人物；通常是最先开口者与最后应价者
    return f"{names[0]}、{names[-1]}"


def _action_deal_label(cue: str, amount_raw: str) -> str:
    if "吐" in cue:
        return "吐回"
    if "抽" in cue or "成" in amount_raw:
        return "抽成"
    if "抹" in cue:
        return "抹零"
    if "算" in cue:
        return "算价"
    if "收" in cue:
        return "收款"
    if "拿回" in cue:
        return "拿回"
    if "付" in cue or "给了" in cue:
        return "支付"
    if "抵" in cue:
        return "抵账"
    if "退" in cue or "返" in cue:
        return "退款"
    return _clip(cue, 8)


def _extract_deals(text: str, cast_names: list[str], text_rel: str) -> list[tuple[str, str]]:
    """阶段BC+BE：抽金额交易事实（成交/欠款/抽成/吐回/抹零/算价等），宁少勿多。"""
    body = str(text or "")
    out: list[tuple[str, str]] = []
    seen_amounts: set[float] = set()
    seen_sent: set[str] = set()

    # 1) “成交”议价链：取成交前 220 字内最后一个报价数字 + 最近事由 + 在场双方
    for m in re.finditer("成交", body):
        before2 = body[max(0, m.start() - 2): m.start()]
        if any(ch in before2 for ch in ("未", "没", "不")):
            continue
        context = body[max(0, m.start() - 320): m.start()]
        raw = _last_price_before(context)
        if not raw:
            continue
        val = parse_amount_token(raw)
        if val is None or val in seen_amounts:
            continue
        seen_amounts.add(val)
        parties = _deal_parties(context[-200:], cast_names)
        reason = _deal_reason(context)
        unit = "元" if not re.search(r"(?:块|元)", raw) else ""
        out.append((
            f"金额交易：{raw}{unit}成交（原文「{raw}」）；对象：{parties}；事由：{reason}",
            f"{text_rel}#deal@成交",
        ))

    # 2) 欠款 / 兑店款：只取“欠(你/我/他) + 金额 / 金额 + 金额”这类明确写法，避开“限三日内”
    for m in re.finditer(
        r"(?:欠(?:你|我|他|她)?|欠款|兑店款|兑店费|金额)\s*[：:]?\s*(" + _NUM_TOKEN_RE.pattern + r")\s*(?:块|元)?",
        body,
    ):
        raw = m.group(1)
        val = parse_amount_token(raw)
        if val is None or val in seen_amounts:
            continue
        seen_amounts.add(val)
        sent_start = max(body.rfind("\n", 0, m.start()), body.rfind("。", 0, m.start())) + 1
        sent_end = min([x for x in (body.find("。", m.end()), body.find("\n", m.end())) if x >= 0] or [len(body)])
        sent = body[sent_start:sent_end]
        seen_sent.add(re.sub(r"\s+", "", sent))
        parties = _deal_parties(body[max(0, sent_start - 80):sent_end], cast_names)
        unit = "元" if not re.search(r"(?:块|元)", raw) else ""
        out.append((
            f"金额交易：欠款{raw}{unit}（原文「{raw}」）；对象：{parties}；事由：欠款/兑店款",
            f"{text_rel}#deal@欠款",
        ))

    # 3) 阶段BE：结算动作 + 金额/比例（如「四十九抽三成…十四块七」「吐一半抽成…七块三毛五」「抹六块，算你一百五」）
    candidates: list[dict[str, Any]] = []
    for order, sm in enumerate(re.finditer(r"[^。！？!?\n]+[。！？!?]?", body)):
        sent = sm.group(0).strip()
        norm_sent = re.sub(r"\s+", "", sent)
        if len(sent) < 4 or norm_sent in seen_sent:
            continue
        if "成交" in sent:
            continue  # 已由“成交”链处理，避免重复
        amounts = [m.group(0) for m in _DEAL_AMOUNT_RE.finditer(sent)]
        if not amounts:
            continue
        cue_match = None
        for cm in _DEAL_ACTION_RE.finditer(sent):
            # 排除「抹布」这类同形词
            if cm.group(0) == "抹" and sent[cm.start(): cm.start() + 2] == "抹布":
                continue
            cue_match = cm
            break
        if cue_match is None:
            continue
        before_cue = sent[max(0, cue_match.start() - 2): cue_match.start()]
        if any(ch in before_cue for ch in ("没", "未", "不")):
            continue
        has_money = any(re.search(r"块|元|毛|角|分(?!钟)", a) for a in amounts)
        has_strong = bool(re.search(r"吐|抹|退|返|付|给了|收了|拿回|抵|算你|算作|净落", sent))
        score = 3 if has_money else 1
        if has_strong:
            score += 2
        if "抽" in cue_match.group(0):
            score += 1
        sig = tuple(sorted({re.sub(r"\s+", "", a) for a in amounts}))
        candidates.append({
            "score": score,
            "order": order,
            "sig": sig,
            "sent": sent,
            "sm": sm,
            "amount": amounts[0],
            "cue": cue_match.group(0),
        })

    selected: list[dict[str, Any]] = []
    seen_sig: set[tuple[str, ...]] = set()
    for cand in sorted(candidates, key=lambda c: (-c["score"], c["order"])):
        if cand["sig"] in seen_sig:
            continue
        seen_sig.add(cand["sig"])
        selected.append(cand)
        if len(selected) >= _MAX_ACTION_DEALS:
            break
    for cand in sorted(selected, key=lambda c: c["order"]):
        sent = cand["sent"]
        sm = cand["sm"]
        amount_raw = _clip(cand["amount"], 24)
        label = _action_deal_label(cand["cue"], cand["amount"])
        reason = _deal_reason(sent)
        if reason == "交易":
            reason = "抽成" if label == "抽成" else ("结算" if label in ("算价", "抹零") else label)
        # 阶段BE：结算动作句的对象只在当前段落内找，避免跨段带入「贺九万那边」这类被提及者
        cut = body.rfind("\n\n", 0, sm.start())
        para_start = cut + 2 if cut >= 0 else max(0, sm.start() - 200)
        cut_end = body.find("\n\n", sm.end())
        para_end = cut_end if cut_end >= 0 else min(len(body), sm.end() + 90)
        party_ctx = body[para_start:para_end]
        parties = _deal_parties(party_ctx, cast_names)
        out.append((
            f"金额交易：{amount_raw}（{label}）；原文「{_clip(sent, 120)}」；对象：{parties}；事由：{reason}",
            f"{text_rel}#deal@{label}",
        ))
        seen_sent.add(re.sub(r"\s+", "", sent))
    return out


def _scene_event_actor(sentence: str, cast_names: list[str]) -> str:
    hits: list[tuple[int, str]] = []
    for name in cast_names:
        pos = sentence.find(name)
        if pos >= 0:
            hits.append((pos, name))
    if hits:
        hits.sort()
        return hits[0][1]
    return ""


def _place_key(place: str) -> str:
    for tail in ("办公室", "洗衣店", "麻将馆", "小卖部", "铺子", "店面", "房间", "大厅", "走廊", "楼道", "院子"):
        if place.endswith(tail):
            return tail
    return place


def _extract_scene_events(text: str, cast_names: list[str], text_rel: str) -> list[tuple[str, str]]:
    """阶段BC：抽已发生的关键离场事件（某人/某地/已离开），供下一章防重复出入。"""
    body = str(text or "")
    found: dict[tuple[str, str], tuple[str, str]] = {}
    patterns = (
        (_DEPART_FROM_RE, ""),
        (_DEPART_OBJ_RE, ""),
        (_DEPART_TURN_RE, ""),
    )
    for regex, _ in patterns:
        for m in regex.finditer(body):
            place = (m.groupdict().get("place") or "").strip()
            # 句界
            s_start = max(body.rfind("\n", 0, m.start()), body.rfind("。", 0, m.start()), body.rfind("！", 0, m.start())) + 1
            ends = [x for x in (body.find("。", m.end()), body.find("\n", m.end()), body.find("！", m.end())) if x >= 0]
            s_end = min(ends) if ends else len(body)
            sentence = body[s_start:s_end].strip()
            actor = _scene_event_actor(sentence, cast_names)
            if not actor:
                # 句子里没有名字时，往前 80 字找最近的出场人物
                window = body[max(0, m.start() - 80): m.start()]
                best = (-1, "")
                for name in cast_names:
                    pos = window.rfind(name)
                    if pos > best[0]:
                        best = (pos, name)
                actor = best[1]
            if not actor:
                continue
            if not place:
                prev = body[max(0, m.start() - 300): m.start()]
                pms = list(_PLACE_RE.finditer(prev))
                if not pms:
                    continue
                place = pms[-1].group(0)
            place = place.strip()
            if not place:
                continue
            snippet = _clip(sentence or body[max(0, m.start() - 12): m.end() + 12], 70)
            event_text = (
                f"已发生场景事件：{actor}在{place}办完并离开（已离开{place}；原文：{snippet}）"
            )
            key = (actor, _place_key(place))
            found[key] = (event_text, f"{text_rel}#scene_event")
    return list(found.values())


def build_proposal(root: Path, chapter: int, *, text: str = "", draft_name: str = "") -> dict[str, Any]:
    """确定性抽取硬事实候选（5–10 条，不调模型，不写盘）。"""
    root = Path(root)
    n = int(chapter)
    if not text:
        text, text_rel = _resolve_chapter_text(root, n, draft_name)
    else:
        text_rel = f"chapters/第{n:02d}章.md"
    if not text.strip():
        return {"ok": True, "chapter": n, "available": False, "items": [],
                "count": 0, "reason": "本章还没有正文（正式章/草稿都没有），无法抽取硬事实候选"}

    cont_doc = _read_json(root / "canon" / "chapter_continuity.json")
    cont_ch = ((cont_doc.get("chapters") or {}) if isinstance(cont_doc, dict) else {}).get(str(n)) or {}
    if not isinstance(cont_ch, dict):
        cont_ch = {}
    state_doc = _read_json(root / "canon" / "character_state.json")
    state_map = _chapter_state_entries(state_doc)
    cards = _role_cards(root)

    # 章末 ending：优先 continuity 新字段，旧档案缺字段时从正文现算
    from server.services.archive_build_service import _chapter_ending, _times

    ending = str(cont_ch.get("ending") or "").strip() or _chapter_ending(text)

    items: list[dict[str, Any]] = []

    def add(key: str, text_value: str, source: str) -> None:
        if key not in VALID_KEYS:
            key = "event"
        tv = _clip(text_value, 180)
        if not tv:
            return
        norm = re.sub(r"\s+", "", tv)
        if any(re.sub(r"\s+", "", x["text"]) == norm for x in items):
            return
        items.append({"key": key, "text": tv, "source": source})

    # 1) 时间锚点
    start = str(cont_ch.get("start") or "").strip()
    end = str(cont_ch.get("end") or "").strip()
    if not start and not end:
        start, end = _times(text)
    if start or end:
        add("time", f"时间锚点：{start or '?'} → {end or '?'}",
            "canon/chapter_continuity.json#chapters.%s.start/end" % n)

    # 2) 出场人物（身份/处境）
    cast = [str(x).strip() for x in (cont_ch.get("cast") or []) if str(x).strip()]
    if not cast:
        cast = [name for name in cards if name and name in text]
    cast_names: list[str] = []
    for name in cast:
        if name not in cast_names and name in text:
            cast_names.append(name)
    for name in cast_names[:5]:
        entry = _entry_for_chapter(state_map.get(name), n)
        st = entry.get("state") if isinstance(entry, dict) else {}
        condition = str((st or {}).get("condition") or "").strip() if isinstance(st, dict) else ""
        brief = _role_brief(cards, name)
        if not brief:
            brief = "（角色卡未登记）"
        text_value = f"{name}：{brief}"
        if condition and "本章仅出场" not in condition:
            text_value += f"；本章处境：{_clip(condition, 40)}"
        # 称呼以本章原文为准（如原文称“周老板”，就不让下一章改喊“海老板”）
        if len(name) >= 2:
            vocative = name[0] + "老板"
            if vocative in text:
                text_value += f"；本章称呼：{vocative}（原文）"
        source = f"canon/角色.md#{name}; {text_rel}"
        if entry is not None:
            source += f"; canon/character_state.json#characters.{name}[chapter={n}]"
        add("cast", text_value, source)

    # 3) 地点（只取 chapter_continuity 已登记的；主场景/地点空就留空，不造）
    if cont_ch.get("main_place"):
        add("place", f"主场景：{cont_ch['main_place']}", "canon/chapter_continuity.json#chapters.%s.main_place" % n)
    places = [str(x).strip() for x in (cont_ch.get("places") or []) if str(x).strip()]
    if places:
        add("place", "涉及地点：" + "、".join(places), "canon/chapter_continuity.json#chapters.%s.places" % n)

    # 4) cross_scene_ledger：时间锚点（无 continuity 时兜底）、custody/releases/returns、identity_tags
    ledger: dict[str, Any] = {}
    try:
        ledger = build_cross_scene_ledger(text, characters=cast_names)
    except Exception:  # noqa: BLE001
        ledger = {}

    if not (start or end):
        anchors = [a for a in (ledger.get("time_anchors") or []) if isinstance(a, dict)]
        if anchors:
            last = anchors[-1]
            add("time", f"章末时辰：{last.get('raw') or ''}（{_clip(last.get('sentence'), 60)}）",
                f"cross_scene_ledger.time_anchors; {text_rel}")

    for field_name, label in (("custody", "执物"), ("releases", "放行/释放"), ("returns", "回到")):
        hits = [h for h in (ledger.get(field_name) or []) if isinstance(h, dict)]
        for hit in hits[-2:]:
            raw = str(hit.get("raw") or "").strip()
            sent = _clip(hit.get("sentence"), 60)
            if raw or sent:
                add("prop", f"{label}：{raw}——{sent}" if raw and sent else (raw or sent),
                    f"cross_scene_ledger.{field_name}; {text_rel}")

    tags = [t for t in (ledger.get("identity_tags") or []) if isinstance(t, dict)]
    for tag in tags[:1]:
        add("event", f"身份标签：{tag.get('raw') or ''}（{_clip(tag.get('sentence'), 60)}）",
            f"cross_scene_ledger.identity_tags; {text_rel}")

    # 5) 本章人物处境变化（character_state.changes 第一条）
    for name in cast_names:
        entry = _entry_for_chapter(state_map.get(name), n)
        st = entry.get("state") if isinstance(entry, dict) else {}
        changes = (st or {}).get("changes") if isinstance(st, dict) else None
        if isinstance(changes, list) and changes:
            add("event", f"本章变化（{name}）：{_clip(changes[0], 100)}",
                f"canon/character_state.json#characters.{name}[chapter={n}].changes")
            break

    # 6) 数值总账（本章条目；有就带 1–2 条）
    for it in _number_items(root, n)[:2]:
        txt = str(it.get("text") or it.get("summary") or "").strip()
        if not txt:
            label = str(it.get("label") or it.get("name") or it.get("key") or "").strip()
            val = it.get("value") if it.get("value") is not None else it.get("after")
            if label and val is not None:
                txt = f"{label}：{val}"
        if txt:
            add("number", f"数字：{_clip(txt, 90)}", "canon/数值总账.json#items[chapter=%s]" % n)

    # 7) 章末落点（last complete sentence of ending）
    if ending:
        last_sent = next((s.strip() for s in reversed(re.split(r"(?<=[。！？!?…])\s*", ending)) if s.strip()), "")
        if last_sent:
            add("hook", f"章末停点：{_clip(last_sent, 100)}",
                f"{text_rel}#ending" + ("; canon/chapter_continuity.json" if cont_ch.get("ending") else ""))

    # 8) 阶段BC：金额交易（成交金额 + 对象 + 事由；原文数字，不做算术推演）
    for deal_text, deal_src in _extract_deals(text, cast_names, text_rel):
        add("deal", deal_text, deal_src)

    # 9) 阶段BC：已发生的关键离场事件（供下一章防重复出入）
    for ev_text, ev_src in _extract_scene_events(text, cast_names, text_rel):
        add("event", ev_text, ev_src)

    total_before_truncate = len(items)
    indexed = list(enumerate(items))
    indexed.sort(key=lambda pair: (KEY_PRIORITY.get(pair[1]["key"], 99), pair[0]))
    items = [it for _, it in indexed][:MAX_ITEMS]
    truncated_count = max(0, total_before_truncate - len(items))
    return {
        "ok": True,
        "chapter": n,
        "available": True,
        "items": items,
        "count": len(items),
        "truncated_count": truncated_count,
        "source": text_rel,
        "ending": ending,
        "note": ("候选只从磁盘可追溯来源抽取（continuity/character_state/cross_scene_ledger/角色卡/数值总账/"
                 "成交议价链/离场句），宁少勿多；人工勾选确认后才落盘。"),
    }


def proposal_for_root(root: Path, chapter: int, *, draft_name: str = "") -> dict[str, Any]:
    return build_proposal(root, chapter, draft_name=draft_name)


def _normalize_items(items: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in (items or []):
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "event").strip() or "event"
        if key not in VALID_KEYS:
            key = "event"
        text = _clip(raw.get("text"), 240)
        if not text:
            continue
        source = _clip(raw.get("source"), 200)
        norm = re.sub(r"\s+", "", text)
        if norm in seen:
            continue
        seen.add(norm)
        out.append({"key": key, "text": text, "source": source})
    return out[:MAX_ITEMS]


def confirmed_facts_path(root: Path) -> Path:
    return Path(root) / CONFIRMED_FACTS_REL


def load_confirmed_facts(root: Path, chapter: int) -> list[dict[str, str]]:
    """读某章已确认硬事实；文件/章不存在返回空列表。"""
    doc = _read_json(confirmed_facts_path(root))
    chapters = doc.get("chapters") if isinstance(doc, dict) else None
    if not isinstance(chapters, dict):
        return []
    entry = chapters.get(str(int(chapter)))
    if not isinstance(entry, dict):
        return []
    items = entry.get("items")
    return _normalize_items(items) if isinstance(items, list) else []


# 阶段BE：累积集截断时，保留最新章 + 旧章按此优先级补位（避免旧 hook/time 占满名额）
_CUMULATIVE_FILL_PRIORITY = {
    "time": 0, "hook": 1, "event": 2, "deal": 3,
    "prop": 4, "cast": 5, "place": 6, "number": 7,
}


def _cumulative_collapse_key(item: dict[str, Any]) -> tuple[str, str]:
    key = str(item.get("key") or "event")
    text = str(item.get("text") or "")
    if key in ("hook", "time"):
        # 旧 hook/time 只留最新一条，避免累积集被过期停点/时辰吃满
        return ("latest", key)
    if key == "cast":
        # 同一人物只留最新章版本
        name = re.split(r"[：:]", text, maxsplit=1)[0].strip()
        return ("cast", name)
    return ("item", text)


def load_cumulative_facts_meta(
    book_root: Path | str, upto_chapter: int, *, max_items: int = MAX_ITEMS,
) -> dict[str, Any]:
    """阶段BE：读 canon/confirmed_facts.json 中章节号 <= upto_chapter 的累积已确认条目。

    - 按章号升序读；每条保留原 source，新增 confirmed_chapter（int）；
    - 先按 (key, 归一化 text) 去重；总量未超 max_items 时原样保留；
    - 超限时先折叠过期项（hook/time 留最新、cast 按人物留最新），最新章条目优先，
      旧章按 _CUMULATIVE_FILL_PRIORITY 补位；截断数量记在 truncated_count；输出按章号升序。
    """
    root = Path(book_root)
    try:
        upto = int(upto_chapter)
    except (TypeError, ValueError):
        upto = 0
    if upto < 1:
        return {"items": [], "count": 0, "total": 0, "truncated_count": 0, "upto_chapter": upto}
    doc = _read_json(confirmed_facts_path(root))
    chapters = doc.get("chapters") if isinstance(doc, dict) else None
    if not isinstance(chapters, dict):
        return {"items": [], "count": 0, "total": 0, "truncated_count": 0, "upto_chapter": upto}

    numbered: list[tuple[int, Any]] = []
    for raw_ch, entry in chapters.items():
        try:
            ch = int(raw_ch)
        except (TypeError, ValueError):
            continue
        if 1 <= ch <= upto and isinstance(entry, dict):
            numbered.append((ch, entry))
    numbered.sort(key=lambda pair: pair[0])

    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for ch, entry in numbered:
        items = entry.get("items")
        if not isinstance(items, list):
            continue
        for raw_item in items:
            if not isinstance(raw_item, dict):
                continue
            clean = _normalize_items([raw_item])
            if not clean:
                continue
            it = clean[0]
            sig = (it["key"], re.sub(r"\s+", "", it["text"]))
            if sig in seen:
                continue
            seen.add(sig)
            unique.append({
                "key": it["key"],
                "text": it["text"],
                "source": it["source"],
                "confirmed_chapter": ch,
                "_order": len(unique),
            })

    total = len(unique)
    if total <= max_items:
        selected = unique
    else:
        collapsed: dict[tuple[str, str], dict[str, Any]] = {}
        for it in unique:
            collapsed[_cumulative_collapse_key(it)] = it
        pool = list(collapsed.values())
        latest_ch = max(it["confirmed_chapter"] for it in pool)
        latest_items = sorted(
            [it for it in pool if it["confirmed_chapter"] == latest_ch],
            key=lambda it: (KEY_PRIORITY.get(it["key"], 99), it["_order"]),
        )
        selected = latest_items[:max_items]
        if len(selected) < max_items:
            older = [it for it in pool if it["confirmed_chapter"] < latest_ch]
            older.sort(key=lambda it: (
                _CUMULATIVE_FILL_PRIORITY.get(it["key"], 99),
                -it["confirmed_chapter"],
                it["_order"],
            ))
            selected.extend(older[: max_items - len(selected)])
        selected.sort(key=lambda it: (it["confirmed_chapter"], it["_order"]))

    clean_items = [
        {k: v for k, v in it.items() if k != "_order"}
        for it in selected
    ]
    return {
        "items": clean_items,
        "count": len(clean_items),
        "total": total,
        "truncated_count": max(0, total - len(clean_items)),
        "upto_chapter": upto,
    }


def load_cumulative_facts(book_root: Path | str, upto_chapter: int) -> list[dict[str, Any]]:
    """阶段BE：返回 <= upto_chapter 的累积已确认硬事实（<=10 条，含 confirmed_chapter）。"""
    return list(load_cumulative_facts_meta(book_root, upto_chapter)["items"])


def save_confirmed_facts(root: Path, chapter: int, items: Any) -> dict[str, Any]:
    """人工确认后落 canon/confirmed_facts.json（按章 append/覆盖），写后读回校验（T3）。"""
    root = Path(root)
    n = int(chapter)
    clean = _normalize_items(items)
    path = confirmed_facts_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = _read_json(path)
    if not isinstance(doc, dict):
        doc = {}
    chapters = doc.get("chapters")
    if not isinstance(chapters, dict):
        chapters = {}
    record = {
        "items": clean,
        "confirmed_at": datetime.now().isoformat(timespec="seconds"),
    }
    chapters[str(n)] = record
    doc["chapters"] = chapters
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    back_text = path.read_text(encoding="utf-8")
    if back_text != text:
        raise RuntimeError("confirmed_facts.json 写入后读回不一致")
    back = json.loads(back_text)
    if ((back.get("chapters") or {}).get(str(n))) != record:
        raise RuntimeError("confirmed_facts.json 读回内容与写入不一致")
    return {
        "ok": True,
        "chapter": n,
        "items": clean,
        "count": len(clean),
        "confirmed_at": record["confirmed_at"],
        "path": CONFIRMED_FACTS_REL,
    }


def format_confirmed_facts(items: Any) -> str:
    """编号列表：用于 onebrain prompt【上一章已确认硬事实】。"""
    clean = _normalize_items(items)
    return "\n".join(f"{i}. {it['text']}" for i, it in enumerate(clean, 1))