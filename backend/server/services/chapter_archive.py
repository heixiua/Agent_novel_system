"""章节档案回写（2026-12-11，对标官方故事档案页 L82–95）。

官方"每写完一章，档案多出 5 类"：
  本章档案 / 角色当前状态 / 设定新变化 / 总账 / 时间线

四条硬规矩（L90–95）：
  1. 每条能在正文找到依据（不补不猜）
  2. 推不出的数不编 → 待确认
  3. 冲突列原句交人判，不擅自改正文
  4. 改过的章节标过期，按新正文重整

数据来源：scene_sim 的 run_memory（knows/did/said/promised/saw/heard/told_by/unresolved）
落点：canon/本章档案/第NN章.json（新）+ canon/数值总账.json + canon/时间线.json，不覆盖正式 chapters/。

2026-12-11 补 P0：总账 / 时间线随章回写。
  sync_ledger(root, chapter)   —— 把本章正文里的「数值变化」按章累计进 canon/数值总账.json
  sync_timeline(root, chapter) —— 把本章「书中日期」写进 canon/时间线.json，标明写明还是推算
  archive_build_service 只在开书/全量重建时整本重算；这两个函数是**逐章增量**回写，
  幂等（同章重跑先撤掉该章旧记录再重算），保留人审标记，落盘读回校验（T3）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


def build_chapter_archive(root: Path, chapter: int) -> dict[str, Any]:
    """从第 chapter 章的 scene events/memory 生成本章档案（不写盘）。"""
    evp = root / "drafts" / f"scene_第{chapter:02d}章_events.json"
    if not evp.is_file():
        return {"ok": False, "error": f"没有第{chapter}章事件日志"}
    try:
        ev = json.loads(evp.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"事件日志解析失败：{e}"}

    scenes = ev.get("scenes") or []
    mem = ev.get("run_memory") or {}
    pov = str(ev.get("pov") or "")

    # 本章档案：发生了什么（每场 goal/conflict/result）
    beats = []
    for i, sc in enumerate(scenes, 1):
        beats.append({
            "scene": i,
            "location": str(sc.get("location") or ""),
            "present": [str(x) for x in (sc.get("present") or [])],
            "goal": str(sc.get("goal") or ""),
            "conflict": str(sc.get("conflict") or ""),
            "turn": str(sc.get("turn") or ""),
            "result": str(sc.get("result") or ""),
            "event_count": len(sc.get("events") or []),
        })

    # 角色状态变化：从 run_memory 按角色聚合
    states: dict[str, dict[str, list[str]]] = {}
    def bump(name: str, key: str, val: Any) -> None:
        """把角色见闻或言行值去重后追加到状态记录。"""
        n = str(name or "").strip()
        if not n or not isinstance(val, (str, list)):
            return
        rec = states.setdefault(n, {k: [] for k in
                    ("knows", "did", "said", "promised", "saw", "heard", "told_by", "unresolved")})
        vals = [val] if isinstance(val, str) else val
        for v in vals:
            s = str(v or "").strip()
            if s and s not in rec.setdefault(key, []):
                rec[key].append(s[:120])

    # run_memory 结构：{chapter, pov, scenes:[{index, characters:{名字:{knows,did,...}}}]}
    scenes_mem = mem.get("scenes") if isinstance(mem.get("scenes"), list) else []
    for sm in scenes_mem:
        if not isinstance(sm, dict):
            continue
        pers = sm.get("characters") or {}
        if not isinstance(pers, dict):
            continue
        for name, rec in pers.items():
            if not isinstance(rec, dict):
                continue
            for key in ("knows", "did", "said", "promised", "saw", "heard", "told_by", "unresolved"):
                bump(name, key, rec.get(key) or [])

    # 冲突/待确认：不猜不编，只列原文
    unresolved = []
    for name, rec in states.items():
        for u in rec.get("unresolved") or []:
            unresolved.append({"character": name, "text": u})

    return {
        "ok": True,
        "chapter": chapter,
        "pov": pov,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "drafts/scene_events.json + run_memory（文件即真源，不靠模型回忆）",
        "beats": beats,
        "character_states": states,
        "unresolved": unresolved,
        "rules": "只记正文写过的事；推不出的数进待确认；冲突列原句交人判；改章后标过期重整",
    }


def save_chapter_archive(root: Path, chapter: int) -> dict[str, Any]:
    """写 canon/本章档案/第NN章.json，落盘读回校验（T3）。"""
    r = build_chapter_archive(root, chapter)
    if not r.get("ok"):
        return r
    d = root / "canon" / "本章档案"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"第{chapter:02d}章.json"
    payload = json.dumps(r, ensure_ascii=False, indent=2)
    if p.is_file():
        old = json.loads(p.read_text(encoding="utf-8"))
        # 幂等：同章重跑只更新时间与内容，不丢人审标记
        if old.get("human_reviewed"):
            r["human_reviewed"] = True
            r["human_note"] = old.get("human_note", "")
            payload = json.dumps(r, ensure_ascii=False, indent=2)
    p.write_text(payload, encoding="utf-8")
    if p.read_text(encoding="utf-8") != payload:
        return {"ok": False, "error": "本章档案读回不一致"}
    return {"ok": True, "saved_to": f"canon/本章档案/第{chapter:02d}章.json",
            "beats": len(r["beats"]), "characters": len(r["character_states"]),
            "unresolved": len(r["unresolved"])}


# ======================================================================
# 数值总账 / 时间线 随章回写（2026-12-11 P0）
# 官方硬规矩（故事档案页 L90–95）：
#   1. 每条能在正文找到依据（不补不猜）
#   2. 推不出的数不编 → 进「待确认」，不凑结余
#   3. 冲突列原句交人判，不擅自改正文
#   4. 改过的章节标过期，按新正文重整（→ 同章重跑先撤旧记录）
# ======================================================================

# 「二钱一分」「三斗」「八分」这类金额/数量表达式：数字片段 + 单位
_NUM_CHARS = r"[零一二三四五六七八九十百千万两半\d]{1,6}?"
_UNIT_CHARS = "两钱分文斗升石贯斤尺寸里亩个条张页日天年月人间房"
_AMOUNT_EXPR = re.compile(rf"(?:{_NUM_CHARS}[{_UNIT_CHARS}])+")
_AMOUNT_PART = re.compile(rf"({_NUM_CHARS})([{_UNIT_CHARS}])")

_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
# 单位 → (family, 换算到该 family 基准单位的倍数)
_UNIT_FACTOR = {
    "两": ("money", 100.0), "钱": ("money", 10.0), "分": ("money", 1.0),
    "文": ("cash", 1.0), "贯": ("cash", 1000.0),
    "石": ("grain", 100.0), "斗": ("grain", 10.0), "升": ("grain", 1.0),
    "斤": ("weight", 1.0), "尺": ("length", 1.0), "寸": ("length", 0.1),
    "里": ("length", 500.0), "亩": ("area", 1.0),
    "个": ("count", 1.0), "条": ("count", 1.0), "张": ("count", 1.0),
    "页": ("count", 1.0), "人": ("count", 1.0), "间": ("count", 1.0),
    "房": ("count", 1.0), "日": ("day", 1.0), "天": ("day", 1.0),
    "年": ("year", 1.0), "月": ("month", 1.0),
}
# 只认钱/粮两类单位（张、页、日、天这些不该进总账，进来了就是噪声）
_LEDGER_FAMILIES = ("money", "cash", "grain")
# 明确的花钱/收钱动作。双义动词（补、找、抵、折、摸、得、扣完）故意不收，宁可进待确认：
# 「得」多为 děi（得有个说法），「摸」多为摸过去，都会把静态陈述误当收付。
_VERB_DOWN = ("付", "花", "退", "扣", "赔", "垫", "支", "交", "缴", "罚", "贴", "还", "给",
              "掏", "递", "塞")
_VERB_UP = ("收", "领", "进账", "赚", "余", "剩")
# 推测/假设语气：说明这事还没发生，不能进结余
_HEDGE = "该应若要是本按理估将欲"
_NEAR = 10  # 动作与金额、科目与金额的邻近窗口（字）
_ITEM_NEAR = 14

_SENT_SPLIT = re.compile(r"[。！？；\n]")


def _cn_number(s: str) -> float | None:
    """中文/阿拉伯数字 → float。只认单一写法，混合或无法解析返回 None（不猜）。"""
    s = (s or "").strip()
    if not s:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    total = 0.0
    section = 0.0
    num = 0.0
    for ch in s:
        if ch in _CN_DIGIT:
            num = float(_CN_DIGIT[ch])
        elif ch == "半":
            num = 0.5
        elif ch == "十":
            section += (num or 1.0) * 10
            num = 0.0
        elif ch == "百":
            section += (num or 1.0) * 100
            num = 0.0
        elif ch == "千":
            section += (num or 1.0) * 1000
            num = 0.0
        elif ch == "万":
            total += (section + num) * 10000
            section, num = 0.0, 0.0
        else:
            return None
    return total + section + num


def _parse_amount(expr: str) -> tuple[str, float, str] | None:
    """「二钱一分」→ ("money", 21.0, "分")；混族（钱+斗）返回 None。"""
    parts = _AMOUNT_PART.findall(expr)
    if not parts:
        return None
    fams = {_UNIT_FACTOR[u][0] for _n, u in parts if u in _UNIT_FACTOR}
    if len(fams) != 1:
        return None
    fam = fams.pop()
    total = 0.0
    base_unit = ""
    for num_s, unit in parts:
        if unit not in _UNIT_FACTOR:
            return None
        v = _cn_number(num_s)
        if v is None:
            return None
        total += v * _UNIT_FACTOR[unit][1]
        # 显示单位取该族最小单位
        if not base_unit or _UNIT_FACTOR[unit][1] <= _UNIT_FACTOR[base_unit][1]:
            base_unit = unit
    return fam, round(total, 4), base_unit


def _family_of_value(val: str) -> str:
    """登记值（如「二钱一分」「三斗」）→ 单位族，用于判断金额归属是否对得上。"""
    for expr in _AMOUNT_EXPR.findall(str(val or "")):
        p = _parse_amount(expr)
        if p:
            return p[0]
    return ""


def _known_items(root: Path, existing: dict[str, dict]) -> list[tuple[str, str]]:
    """可对照的科目名（长名优先）：canon/numbers.json 的 key/alias + 总账里已有的 item。"""
    names: dict[str, str] = {}
    nj = root / "canon" / "numbers.json"
    if nj.is_file():
        try:
            doc = json.loads(nj.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            doc = {}
        for f in doc.get("facts") or []:
            if not isinstance(f, dict):
                continue
            key = str(f.get("key") or "").strip()
            if key:
                names.setdefault(key, _family_of_value(str(f.get("value") or "")))
            for a in f.get("aliases") or []:
                a = str(a or "").strip()
                if a:
                    names.setdefault(a, _family_of_value(str(f.get("value") or "")))
    for it in existing.values():
        key = str(it.get("item") or "").strip()
        if key:
            names.setdefault(key, "")
    return sorted(names.items(), key=lambda kv: len(kv[0]), reverse=True)


def _chapter_sentences(root: Path, chapter: int, text: str | None = None) -> list[str]:
    """本章可作依据的句子。

    优先用传入的成稿正文；没有就用 scene events 的 line/action 原文（composer 的种子，
    台词原样保留）。不读正式 chapters/ —— 那是人审稿，可能是旧人工版。
    """
    if text:
        return [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    evp = root / "drafts" / f"scene_第{chapter:02d}章_events.json"
    if not evp.is_file():
        return []
    try:
        ev = json.loads(evp.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out: list[str] = []
    for sc in ev.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        for e in sc.get("events") or []:
            if not isinstance(e, dict):
                continue
            for key in ("line", "action"):
                raw = str(e.get(key) or "")
                for s in _SENT_SPLIT.split(raw):
                    s = s.strip()
                    if s:
                        out.append(s)
    return out


def _near_verbs(sent: str, start: int, end: int) -> list[tuple[int, str, bool]]:
    """金额附近（±_NEAR 字）的动作 → [(方向, 动词, 是否被推测语气修饰)]。

    两种算数：① 动词后面带「了/过」（已发生）；② 动词紧贴金额（间隔 ≤2 字，
    如「掏出三分」「递了三文」）。「收清」「该领」「要我去收」这类意向句一律不算。
    """
    lo = max(0, start - _NEAR)
    window = sent[lo:min(len(sent), end + _NEAR)]
    out: list[tuple[int, str, bool]] = []
    for sign, verbs in ((-1, _VERB_DOWN), (1, _VERB_UP)):
        for v in verbs:
            i = window.find(v)
            while i >= 0:
                pos = lo + i
                done = window[i + 1:i + 2] in ("了", "过")
                gap = (start - (pos + 1)) if pos < start else (pos - end)
                if not done and gap > 2:
                    i = window.find(v, i + 1)
                    continue
                hedged = i > 0 and window[i - 1] in _HEDGE
                out.append((sign, v, hedged))
                i = window.find(v, i + 1)
    return out


def _nearest_item(sent: str, start: int, end: int, fam: str,
                  items: list[tuple[str, str]]) -> tuple[str, int] | None:
    """离金额最近、且单位族对得上的已登记科目；超 _ITEM_NEAR 字就不认（不猜）。"""
    best: tuple[str, int] | None = None
    for name, nfam in items:
        if not name:
            continue
        if nfam and fam and nfam != fam:
            continue
        idx = sent.find(name)
        dist: int | None = None
        while idx >= 0:
            d = max(0, min(abs(idx - start), abs(idx + len(name) - end)))
            if dist is None or d < dist:
                dist = d
            idx = sent.find(name, idx + 1)
        if dist is None or dist > _ITEM_NEAR:
            continue
        if best is None or dist < best[1] or (dist == best[1] and len(name) > len(best[0])):
            best = (name, dist)
    return best


def _extract_moves(sentences: list[str], items: list[tuple[str, str]]) -> tuple[list[dict], list[dict]]:
    """抽「变化句」→ (可确认的变化, 待确认)。

    三个条件同时满足才算可确认的变化：① 钱/粮单位 ② 附近有明确收支动作 ③ 科目能落到已登记名上。
    缺任何一个：不猜，进 pending（同句同因只留一条）。
    """
    moves: list[dict] = []
    pending: list[dict] = []
    seen_move: set[tuple[str, str]] = set()
    seen_pending: set[tuple[str, str]] = set()

    def pend(reason: str, quote: str, item: str = "") -> None:
        """登记一条待确认项（按原因与引文去重）。"""
        key = (reason, quote)
        if key in seen_pending:
            return
        seen_pending.add(key)
        rec = {"chapter": 0, "reason": reason, "quote": quote}
        if item:
            rec["item"] = item
        pending.append(rec)

    for sent in sentences:
        if not (6 <= len(sent) <= 160):
            continue
        for m in _AMOUNT_EXPR.finditer(sent):
            expr = m.group()
            parsed = _parse_amount(expr)
            if not parsed:
                continue
            fam, value, unit = parsed
            if fam not in _LEDGER_FAMILIES:
                continue
            hits = _near_verbs(sent, m.start(), m.end())
            if not hits:
                continue  # 附近没有收支动作 → 不是变化，只是陈述
            live = [h for h in hits if not h[2]]
            if not live:
                pend("推测语气（该/应/若），事尚未发生", sent[:100])
                continue
            signs = {h[0] for h in live}
            if len(signs) > 1:
                pend("增减方向不明（附近同时出现收与付）", sent[:100])
                continue
            hit = _nearest_item(sent, m.start(), m.end(), fam, items)
            if not hit:
                pend("看不出科目（未登记或离金额太远）", sent[:100])
                continue
            name = hit[0]
            key = (name, sent)
            if key in seen_move:
                continue
            seen_move.add(key)
            moves.append({"item": name, "family": fam, "unit": unit,
                          "delta": round(signs.pop() * value, 4), "raw": expr,
                          "quote": sent[:100]})
    return moves, pending


def sync_ledger(root: Path, chapter: int, text: str | None = None) -> dict[str, Any]:
    """把第 chapter 章的数值变化累进 canon/数值总账.json（幂等 + 读回校验）。

    - 变化 → 结余 逐章累计；同章重跑先撤掉该章旧记录，不重复累加。
    - 推不出的（看不出科目 / 方向不明 / 单位不符）进 pending，不凑结余。
    - 保留人审标记：doc.human_reviewed / item.human_reviewed / pending.human_dismissed。
    """
    p = root / "canon" / "数值总账.json"
    doc: dict[str, Any] = {}
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            doc = {}
    human_top = bool(doc.get("human_reviewed"))
    human_note = doc.get("human_note", "")

    # 旧 items 按 item 名索引，先撤掉本章的旧 move（幂等）
    old_items: dict[str, dict] = {}
    for it in doc.get("items") or []:
        if not isinstance(it, dict):
            continue
        name = str(it.get("item") or "").strip()
        if not name:
            continue
        rec = old_items.setdefault(name, {k: it.get(k) for k in
                                        ("item", "unit", "human_reviewed", "human_note")})
        rec.setdefault("moves", [])
        for mv in it.get("moves") or []:
            if not isinstance(mv, dict) or int(mv.get("chapter") or 0) == int(chapter):
                continue
            rec["moves"].append(mv)
        if it.get("human_reviewed"):
            rec["human_reviewed"] = True
            rec.setdefault("human_note", it.get("human_note", ""))

    sentences = _chapter_sentences(root, chapter, text)
    moves, pending = _extract_moves(sentences, _known_items(root, old_items))

    # 保留本章里人已处理过的待确认（驳回/确认过的不因重跑复活），其它章原样保留
    kept_pending: list[dict] = []
    for x in doc.get("pending") or []:
        if not isinstance(x, dict):
            continue
        try:
            x["chapter"] = int(x.get("chapter") or 0)
        except (TypeError, ValueError):
            continue
        if x["chapter"] == int(chapter) and not x.get("human_dismissed"):
            continue  # 本章重跑：旧的自动待确认作废，重新抽
        kept_pending.append(x)
    for x in pending:
        x["chapter"] = int(chapter)

    for mv in moves:
        name = mv["item"]
        rec = old_items.setdefault(name, {"item": name, "unit": mv["unit"], "moves": []})
        rec["unit"] = rec.get("unit") or mv["unit"]
        rec["moves"].append({"chapter": int(chapter), "delta": mv["delta"],
                             "unit": mv["unit"], "raw": mv["raw"],
                             "quote": mv["quote"]})

    items: list[dict] = []
    for name, rec in old_items.items():
        mvs = [m for m in rec.get("moves") or [] if isinstance(m, dict)]
        mvs.sort(key=lambda m: int(m.get("chapter") or 0))
        if not mvs and not rec.get("human_reviewed"):
            continue
        rec["moves"] = mvs
        rec["balance"] = round(sum(float(m.get("delta") or 0) for m in mvs), 4)
        items.append(rec)
    items.sort(key=lambda it: str(it.get("item") or ""))

    out = {
        "generated_by": "chapter_archive.sync_ledger",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "last_chapter": int(chapter),
        "items": items,
        "pending": kept_pending + pending,
        "note": "总数按「变化 → 结余」累计；抽不准的进 pending，不凑数。",
        "source": "drafts/scene_第NN章_events.json 的 line/action 原文（不补不猜）",
    }
    if human_top:
        out["human_reviewed"] = True
        out["human_note"] = human_note

    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(out, ensure_ascii=False, indent=2)
    p.write_text(payload, encoding="utf-8")
    back = p.read_text(encoding="utf-8")
    if back != payload:
        return {"ok": False, "error": "数值总账读回不一致"}
    try:
        reread = json.loads(back)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"数值总账读回解析失败：{e}"}
    if not isinstance(reread.get("items"), list):
        return {"ok": False, "error": "数值总账读回结构不对"}
    return {"ok": True, "saved_to": "canon/数值总账.json",
            "chapter": int(chapter), "moves": len(moves),
            "items": len(items), "pending": len(out["pending"]),
            "balance_sample": (items[0] if items else {})}


# ---------- 时间线 ----------
# 只认「X月X日/初X/廿X」和时辰。裸「三年」不算日期（那是叙述，不是日期锚）。
_DATE_RE = re.compile(
    r"(?:[正冬腊]|[一二三四五六七八九十]{1,3})月"
    r"(?:初[一二三四五六七八九十]|[廿卅][一二三四五六七八九十]?|[一二三四五六七八九十]{1,3})"
    r"(?:日|号)?"
)
_HOUR_RE = re.compile(r"(?:卯|辰|巳|午|未|申|酉|戌|亥|子|丑|寅)时(?:初|正|[一二三四]刻)?")
_REL_DATE = re.compile(
    r"次日|第二日|隔日|第二天|当夜|同日|"
    r"[一二三四五六七八九十两]{1,3}日(?:之)?后|"
    r"[一二三四五六七八九十两]{1,3}天(?:之)?后|"
    r"过了[一二三四五六七八九十两]{1,3}天|半月后|一个月后|下个月|月底"
)


def _date_key(mark: str) -> tuple[int, int] | None:
    """「九月十五」→ (9,15)，用于判断本章日期是否倒退（冲突交人判）。"""
    m = re.match(r"(?:([正冬腊])|([一二三四五六七八九十]{1,3}))月(.+)", str(mark or ""))
    if not m:
        return None
    month_txt = m.group(1) or m.group(2) or ""
    month = {"正": 1, "冬": 11, "腊": 12}.get(month_txt) or _cn_number(month_txt)
    day_txt = (m.group(3) or "").replace("日", "").replace("号", "")
    if not month:
        return None
    if day_txt.startswith("初"):
        day = _cn_number(day_txt[1:])
    elif day_txt.startswith("廿"):
        d = _cn_number(day_txt[1:]) if day_txt[1:] else 0
        day = 20 + (d or 0)
    elif day_txt.startswith("卅"):
        day = 30
    else:
        day = _cn_number(day_txt)
    if not day:
        return None
    return int(month), int(day)
_REL_DATE = re.compile(
    r"次日|第二日|隔日|第二天|当夜|同日|"
    r"[一二三四五六七八九十两]{1,3}日(?:之)?后|"
    r"[一二三四五六七八九十两]{1,3}天(?:之)?后|"
    r"过了[一二三四五六七八九十两]{1,3}天|半月后|一个月后|下个月|月底"
)


def _ch_int(v: Any) -> int:
    """章号兼容 int / 数字字符串 / 空值。"""
    try:
        return int(str(v).strip() or 0)
    except (TypeError, ValueError):
        return 0


def sync_foreshadow_state(root: Path, chapter: int) -> dict[str, Any]:
    """采纳/落盘后按已写章号推进五段式伏笔状态（唯一状态入口）。

    真源：`canon/伏笔.json`（五段式结构化，production_context 装配优先读取它）。
    `canon/foreshadow.json` 是 build_archive 生成的派生快照，只镜像 status，不改其他字段。
    状态机：待埋（chapter < planted）→ 待回收（planted ≤ chapter < recover）→ 已回收
    （recover ≤ chapter）。单调不回退；同章重跑幂等；只在状态变化时写盘并读回校验。
    """
    root = Path(root)
    canon = root / "canon"
    p = canon / "伏笔.json"
    if not p.is_file():
        return {"ok": True, "skipped": True, "reason": "canon/伏笔.json 不存在",
                "chapter": int(chapter), "changed": 0, "statuses": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"伏笔.json 读取失败：{e}", "chapter": int(chapter), "changed": 0}
    rows = data.get("foreshadows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return {"ok": False, "error": "伏笔.json 缺 foreshadows 列表", "chapter": int(chapter), "changed": 0}

    changes: list[dict[str, str]] = []
    statuses: dict[str, str] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        fid = str(r.get("id") or "").strip()
        pc = _ch_int(r.get("planted_chapter"))
        rc = _ch_int(r.get("planned_recover_chapter"))
        old = str(r.get("status") or "待埋")
        if rc and int(chapter) >= rc:
            new = "已回收"
        elif pc and int(chapter) >= pc:
            new = "待回收"
        else:
            new = "待埋"
        # 单调不回退：已回收不因重跑旧章退回；其余按当前章号推进。
        if old == "已回收":
            new = "已回收"
        if new != old:
            r["status"] = new
            changes.append({"id": fid, "from": old, "to": new})
        if fid:
            statuses[fid] = new

    if changes:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        p.write_text(payload, encoding="utf-8", newline="\n")
        if p.read_text(encoding="utf-8") != payload:
            return {"ok": False, "error": "伏笔.json 写入后读回不一致", "chapter": int(chapter), "changed": 0}
        back = json.loads(p.read_text(encoding="utf-8"))
        for c in changes:
            hit = next((x for x in (back.get("foreshadows") or [])
                        if isinstance(x, dict) and str(x.get("id") or "") == c["id"]), None)
            if not hit or str(hit.get("status") or "") != c["to"]:
                return {"ok": False, "error": f"伏笔.json 读回状态不一致：{c['id']}",
                        "chapter": int(chapter), "changed": 0}

    # 同步派生快照 status（只改 status，保留 build_archive 重建出的章号/来源/文本）。
    derived_synced = 0
    fp = canon / "foreshadow.json"
    if fp.is_file():
        try:
            fdoc = json.loads(fp.read_text(encoding="utf-8"))
            fitems = fdoc.get("items") if isinstance(fdoc, dict) else None
            if isinstance(fitems, list):
                dirty = False
                for it in fitems:
                    if not isinstance(it, dict):
                        continue
                    fid = str(it.get("id") or "").strip()
                    if not fid or fid not in statuses:
                        continue
                    if str(it.get("status") or "") != statuses[fid]:
                        it["status"] = statuses[fid]
                        dirty = True
                if dirty:
                    fpayload = json.dumps(fdoc, ensure_ascii=False, indent=2)
                    fp.write_text(fpayload, encoding="utf-8", newline="\n")
                    if fp.read_text(encoding="utf-8") != fpayload:
                        return {"ok": False, "error": "foreshadow.json 写入后读回不一致",
                                "chapter": int(chapter), "changed": len(changes)}
                    derived_synced = 1
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"foreshadow.json 同步失败：{e}",
                    "chapter": int(chapter), "changed": len(changes)}

    return {"ok": True, "source": "canon/伏笔.json", "chapter": int(chapter),
            "changed": len(changes), "changes": changes, "statuses": statuses,
            "derived_synced": bool(derived_synced)}


def sync_timeline(root: Path, chapter: int, text: str | None = None) -> dict[str, Any]:
    """把第 chapter 章的书中时间写进 canon/时间线.json（幂等 + 读回校验）。

    - 有具体日期/时辰 → 「正文写明」high；只有相对表述 → 「由相对表述推算」medium，
      并以上一章为 base；两者都没有 → 「正文未写时间」low。
    - 同章重跑替换该章一行，不重复追加；保留人审标记与其它章。
    """
    p = root / "canon" / "时间线.json"
    doc: dict[str, Any] = {}
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001
            doc = {}
    human_top = bool(doc.get("human_reviewed"))
    human_note = doc.get("human_note", "")

    rows: dict[int, dict] = {}
    for r in doc.get("chapters") or []:
        if not isinstance(r, dict):
            continue
        try:
            no = int(r.get("chapter") or 0)
        except (TypeError, ValueError):
            continue
        if no <= 0 or no == int(chapter):
            continue
        rows[no] = r

    sentences = _chapter_sentences(root, chapter, text)
    joined = "。".join(sentences)
    date_hits = [h for h in _DATE_RE.findall(joined) if h]
    hour_hits = [h for h in _HOUR_RE.findall(joined) if h]
    rel_hits = [h for h in _REL_DATE.findall(joined) if h]

    # 上一章只取「号更小的最近一章」；不能拿后面章当基准（倒序回填时会比错）
    prev_candidates = [k for k in rows if k < int(chapter)]
    prev_no = max(prev_candidates) if prev_candidates else 0
    prev_mark = str((rows.get(prev_no) or {}).get("mark") or "") if prev_no else ""

    def _rank(hits: list[str]) -> list[str]:
        """按出现次数排序，次数相同按首次出现顺序（章节主日期通常出现最多）。"""
        order: list[str] = []
        count: dict[str, int] = {}
        for h in hits:
            if h not in count:
                order.append(h)
            count[h] = count.get(h, 0) + 1
        return sorted(order, key=lambda h: -count[h])

    if date_hits:
        ranked = _rank(date_hits)
        mark = ranked[0]
        distinct = len(ranked)
        entry = {"chapter": int(chapter), "mark": mark,
                 "evidence": "正文写明" if distinct == 1
                 else f"正文写明（本章出现 {distinct} 个不同日期，取出现最多者，需人判）",
                 "certainty": "high" if distinct == 1 else "medium",
                 "others": ranked[1:7],
                 "hits": {h: date_hits.count(h) for h in ranked[:5]}}
    elif hour_hits:
        ranked = _rank(hour_hits)
        entry = {"chapter": int(chapter), "mark": ranked[0], "evidence": "正文写明（时辰）",
                 "certainty": "high", "others": ranked[1:7]}
    elif rel_hits:
        entry = {"chapter": int(chapter), "mark": rel_hits[0], "evidence": "由相对表述推算",
                 "certainty": "medium", "base": prev_mark, "others": rel_hits[1:7]}
    else:
        entry = {"chapter": int(chapter), "mark": "", "evidence": "正文未写时间",
                 "certainty": "low"}

    # 冲突检测（官方硬规矩 3）：本章日期早于上一章 → 列出来交人判，不擅自改。
    cur_key = _date_key(str(entry.get("mark") or ""))
    prev_key = _date_key(prev_mark)
    if cur_key and prev_key and cur_key < prev_key:
        entry["conflict"] = (f"本章 {entry['mark']} 早于第{prev_no}章 {prev_mark}"
                             f"（可能倒叙/引用，需人判）")
        entry["certainty"] = "medium"

    # 保留该章已有的人审标记
    old_same = next((r for r in (doc.get("chapters") or [])
                     if isinstance(r, dict) and int(r.get("chapter") or 0) == int(chapter)), None)
    if old_same and old_same.get("human_reviewed"):
        entry["human_reviewed"] = True
        entry["human_note"] = old_same.get("human_note", "")

    rows[int(chapter)] = entry
    out = {
        "generated_by": "chapter_archive.sync_timeline",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "last_chapter": int(chapter),
        "chapters": [rows[k] for k in sorted(rows)],
        "note": "记书中日期；evidence 标明是正文写明还是推算，推算的给 base（推算基准）。",
        "source": "drafts/scene_第NN章_events.json 的 line/action 原文",
    }
    if human_top:
        out["human_reviewed"] = True
        out["human_note"] = human_note

    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(out, ensure_ascii=False, indent=2)
    p.write_text(payload, encoding="utf-8")
    back = p.read_text(encoding="utf-8")
    if back != payload:
        return {"ok": False, "error": "时间线读回不一致"}
    try:
        reread = json.loads(back)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"时间线读回解析失败：{e}"}
    hit = next((r for r in reread.get("chapters") or []
                if int(r.get("chapter") or 0) == int(chapter)), None)
    if not isinstance(hit, dict):
        return {"ok": False, "error": "时间线读回缺少本章记录"}
    return {"ok": True, "saved_to": "canon/时间线.json", "chapter": int(chapter),
            "mark": hit.get("mark") or "", "evidence": hit.get("evidence") or "",
            "certainty": hit.get("certainty") or "", "chapters": len(out["chapters"])}
