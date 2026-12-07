# -*- coding: utf-8 -*-
"""
物逻辑配平检查（只读）

起因：物逻辑错已连续 3 次靠人眼抓，4 个工具全漏。
  - 第4章返修：「把笔搁」写两次（打磨发现）
  - 第4章方案甲：「笔」搁 4 次只提 1 次 + 「王劭」位置两次跳变（质检人眼发现）

本工具不判断写得好不好，只判断**物理上成不成立**。

做两件事：
  1. 道具配平：找可数状态物的「离手 / 回手 / 使用」动词，检查
     离手次数 > 回手次数 + 容差 → P1
  2. 人物位置：找「在X / 从X过来 / 往X去」的句，检查相邻两次位置之间
     是否有过渡动作，跳变 → P1

用法：
  python 物逻辑配平.py --book <书名> --chapter 4
  python 物逻辑配平.py --file <路径>
  python 物逻辑配平.py --book <书名> --chapter 4 --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402

import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[2]))
from chapter_locator import locate as _locate  # 取稿唯一入口（C37，2026-11-26）

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
LIB = PATHS.library

# ---------------------------------------------------------------
# 道具词表：可数状态物。只放真的会「离手/回手」的实体道具。
# 场景固定物（案/门/墙/窗）不算，它们不移动。
# ---------------------------------------------------------------
PROPS = {
    # handheld=True：手持类，做状态机（能抓"重复搁下/离手使用"）
    # handheld=False：状态类，只做计数（灯会自己灭，布包一开始就在地上，不该套手持逻辑）
    "笔": {
        "handheld": True,
        "away": ["笔搁下", "把笔搁", "搁下笔", "笔放下", "笔一搁", "搁了笔", "笔撂", "手上的笔搁"],
        "back": ["提笔", "提起笔", "把笔提", "拿起笔", "重新提起", "执笔", "笔在手", "拈笔",
                 "握笔", "把笔重新提", "笔重新提", "把笔在", "把笔往", "握着墨锭", "握墨锭"],
        "use": ["蘸墨", "刮了刮", "落笔", "抄", "写"],
        "strong_use": ["蘸墨", "落笔", "润笔"],
    },
    "茶盏": {
        "handheld": True,
        "away": ["搁在案角", "搁下", "放在案", "放下"],
        "back": ["端起来", "拿起", "接过", "捧起", "端起", "换了个手"],
        "use": ["喝", "抿", "啜", "饮"],
        "strong_use": ["抿了一口", "喝了一口", "啜了一口"],
    },
    "卷子": {
        "handheld": True,
        "away": ["合上", "卷起", "包了", "收起来", "放下卷"],
        "back": ["摊开", "翻开", "展开", "打开", "铺在案"],
        "use": ["看", "读", "翻"],
    },
    "灯": {
        "handheld": False,
        "away": ["灯灭了", "吹灭", "熄"],
        "back": ["点上", "点着", "挑了一下", "换了芯", "拨亮"],
        "use": ["照亮", "照着", "灯下", "凑近灯"],
    },
    "布包": {
        "handheld": False,
        "away": ["放下", "搁下", "解开"],
        "back": ["抱起", "抱在", "拿起来", "系好"],
        "use": ["贴", "抱", "按"],
    },
}

# ---------------------------------------------------------------
# 人物位置：粗粒度地点词（与 locations.json 的中文名对齐）
# ---------------------------------------------------------------
PLACES = ["里间", "外厅", "书斋", "案边", "案前", "门口", "门房", "廊下",
          "堂上", "堂下", "院中", "巷口", "阶下", "柜台", "后间", "铺面"]

MOVE_IN = ["从{n}过来", "从{n}走出", "从{n}进来", "进了{n}", "走到{n}", "回到{n}",
           "走向{n}", "来到{n}", "到了{n}", "走回{n}", "退回{n}", "转身回{n}",
           "回{n}去", "回{n}了", "踱回{n}", "返{n}", "折回{n}",
           # 通用位移：只要有"走/迈/踏/移/挪"+"到/进/上/下/过"，就算交代
           "往{n}走", "往里走", "走到", "走向", "走上", "走下", "走进",
           "迈过", "踏进", "踏上", "移步", "挪到", "跟到", "行到"]

# 通用位移词：不含具体地名，但表示"人动了"
GENERIC_MOVE = ["往里走", "走过去", "走过去", "走近", "走远", "转身", "迈步",
                "起身", "站起", "坐下", "退后", "上前", "迎上去", "跟上去"]

# 比喻/虚写标记：出现这些词的句子，地点词多半不是真位置，跳过
FIGURATIVE = ["像在", "像是", "仿佛", "如同", "好似", "犹如", "好比",
              "像他", "像她", "像那", "像一", "像被", "像怕",
              "在心里", "心里像", "听着像", "看着像", "说得像"]

# 2026-11-25 沙盘坑12修复：视线动作 / 提及 / 对比里的地点词不是人物实际位置。
# 例：L63「先扫了一眼巷口」是目光所向，L67「和门房那股炭烟是两个天地」是对比描写，
# 都不是人在该地。若当成位置事件，会和真实的「被让进外厅」比出假跳变。
NON_POSITION = ["扫了一眼", "扫过", "看了一眼", "看了一眼", "望向", "望了",
                "那股", "两个天地", "提及", "说起", "想起到", "所向", "落在.{0,4}砖上",
                "眼里", "目光", "视线"]
MOVE_AT = ["在{n}", "站在{n}", "{n}那头", "{n}里", "{n}内"]

CN = re.compile("[\u4e00-\u9fff]")


@dataclass
class Issue:
    level: str          # P1 / P2
    kind: str           # 道具配平 / 人物位置 / 过渡缺失
    subject: str        # 笔 / 茶盏 / 王劭
    problem: str
    lines: list = field(default_factory=list)
    hint: str = ""


def read_lines(p: Path) -> list:
    return p.read_text(encoding="utf-8").split("\n")


def resolve(book: str | None, chapter: int | None, file: str | None) -> Path:
    if file:
        p = Path(file)
        return p if p.is_absolute() else (ROOT / p)
    if not book or chapter is None:
        raise SystemExit("需要 --book + --chapter，或 --file")
    # 2026-11-26 C37：取稿走统一入口（原来自己拼 顶层/归档/旧后缀 三处）
    _p = _locate(book, chapter)
    if _p is not None:
        return _p
    base = LIB / book / "chapters"
    top = base / ("第%02d章.md" % chapter)
    arch = base / "定稿归档" / ("第%02d章.md" % chapter)
    arch_old = base / "定稿归档" / ("第%02d章_最终定稿.md" % chapter)
    if top.exists():
        return top
    if arch.exists():
        return arch
    if arch_old.exists():
        return arch_old
    raise SystemExit("找不到第%d章文件（%s）" % (chapter, base))


def check_prop(name: str, conf: dict, lines: list) -> tuple:
    """道具状态机：追踪「手持 / 离手」，抓重复搁下、离手使用

    为什么不用计数：计数会把「搁 4 次提 4 次」判为 OK，
    但实际可能是「连搁两次（第二次笔本来就不在手）」＋「连提两次」。
    状态机才能抓到「笔不在手却把笔搁下」这种物理错误。
    """
    NEG = ("没有", "没", "未", "不曾", "尚未", "并不", "没人", "无人", "未有人", "不曾有人", "没有人")

    def is_dialogue(s: str) -> bool:
        """对白/回忆里的动作不算当前动作（如「他教小人握笔」是引述）"""
        st = s.strip()
        if st[:1] in ('"', chr(0x201C), chr(0x300C)):
            return True
        if chr(0x201D) in st or '"' in st:
            return True
        return False

    def negated(s: str, kw: str) -> bool:
        idx = s.find(kw)
        if idx < 0:
            return False
        if is_dialogue(s):
            return True
        pre = s[max(0, idx - 8):idx]
        return any(n in pre for n in NEG)

    # 事件抽取
    ev = []
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s or name not in s:
            continue
        kind = None
        kw_hit = None
        for kw in conf["away"]:
            if kw in s and not negated(s, kw):
                kind, kw_hit = "away", kw
                break
        if kind is None:
            for kw in conf["back"]:
                if kw in s and not negated(s, kw):
                    kind, kw_hit = "back", kw
                    break
        if kind is None:
            for kw in conf["use"]:
                if kw in s and not negated(s, kw):
                    kind, kw_hit = "use", kw
                    break
        if kind:
            ev.append((i, kind, kw_hit, s))

    # 补扫：强使用动词（必须手持才能做）即使该行没写道具名，也要记一笔。
    # 例：「他低头蘸墨」——没写"笔"，但蘸墨必须手持笔。
    STRONG = conf.get("strong_use", [])
    if STRONG:
        have = {e[0] for e in ev}
        for i, ln in enumerate(lines, 1):
            if i in have:
                continue
            s = ln.strip()
            if not s:
                continue
            for kw in STRONG:
                if kw in s and not negated(s, kw):
                    ev.append((i, "use", kw, s))
                    break
        ev.sort(key=lambda x: x[0])

    n_away = sum(1 for e in ev if e[1] == "away")
    n_back = sum(1 for e in ev if e[1] == "back")

    issues = []

    dup_away, dup_back, use_when_away = [], [], []

    if conf.get("handheld", True):
        # 状态机。初始 UNKNOWN：第一次出现方向性动作时才确立，不判重复。
        state = "UNKNOWN"
        for ln, kind, kw, s in ev:
            if kind == "away":
                if state == "AWAY":
                    dup_away.append((ln, kw, s))
                state = "AWAY"
            elif kind == "back":
                if state == "HAND":
                    dup_back.append((ln, kw, s))
                state = "HAND"
            elif kind == "use":
                if state == "AWAY":
                    use_when_away.append((ln, kw, s))

    if dup_away:
        issues.append(Issue(
            level="P1", kind="道具配平", subject=name,
            problem="「%s」重复搁下 %d 次（搁的时候它本来就不在手上）" % (name, len(dup_away)),
            lines=[x[0] for x in dup_away],
            hint="同一件东西不能连搁两次。每次「搁下」前它必须在手上。",
        ))
    if dup_back:
        issues.append(Issue(
            level="P1", kind="道具配平", subject=name,
            problem="「%s」重复提起 %d 次（提的时候它已经在手上）" % (name, len(dup_back)),
            lines=[x[0] for x in dup_back],
            hint="每次「提起」前它必须已经离手。",
        ))
    if use_when_away:
        issues.append(Issue(
            level="P1", kind="道具配平", subject=name,
            problem="「%s」在离手状态下被使用 %d 次" % (name, len(use_when_away)),
            lines=[x[0] for x in use_when_away],
            hint="例如笔搁在案上却「蘸墨」——物理上不成立。",
        ))

    # 计数配平（兜底：离手远多于回手，且状态机没抓到具体行）
    if not issues and n_away > n_back + 1:
        issues.append(Issue(
            level="P1", kind="道具配平", subject=name,
            problem="「%s」离手 %d 次、回手 %d 次，差 %d 次" % (name, n_away, n_back, n_away - n_back - 1),
            lines=[e[0] for e in ev],
            hint="检查每次离手后是否都有回手。",
        ))

    return issues, ev, (n_away, n_back)


def place_hint(s: str) -> bool:
    """句子是否只是"某地氛围"而非某人位置"""
    return any(p in s for p in PLACES)


def person_positions(name: str, lines: list) -> list:
    """提取某人物的位置事件：[(lineno, kind, place, text)]

    匹配放宽：只要句子里出现人物名 + 地点词 + 位置/移动动词之一，就记一笔。
    宁可多报让人看，不要少报漏掉。
    """
    ev = []
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s or name not in s:
            continue
        # 比喻句里的地点不是真位置（如「像在柜台前结账」），跳过
        if any(f in s for f in FIGURATIVE):
            continue
        # 2026-11-25 沙盘坑12：视线/提及/对比里的地点词不是人物实际位置，跳过
        if any(re.search(p, s) for p in NON_POSITION):
            continue
        # 氛围句：「堂上静了一瞬」——"堂上"是空间氛围不是某人位置，跳过
        if any(v in s for v in ("静了", "安静", "嘈杂", "鸦雀无声", "一片寂静")) and place_hint(s):
            continue
        for place in PLACES:
            if place not in s:
                continue
            kind = None
            for pat in MOVE_IN:
                if pat.format(n=place) in s:
                    kind = "move_in"
                    break
            if kind is None:
                for pat in MOVE_AT:
                    if pat.format(n=place) in s:
                        kind = "at"
                        break
            # 兜底：地名出现了，同时有"站/在/从/到/走/回"之一
            if kind is None and any(v in s for v in ("站", "在", "从", "到", "走", "回", "进", "出")):
                kind = "at"
            if kind:
                ev.append((i, kind, place, s))
                break
    # 一行多地点处理：「从X过来，站在Y」——X 是出发地，Y 才是当前位置。
    ARRIVE = ("站在", "走到", "停在", "立在", "靠在", "坐")
    by_line = {}
    for e in ev:
        by_line.setdefault(e[0], []).append(e)
    fixed = []
    for ln_no, group in by_line.items():
        s = group[0][3]
        arrive_places = []
        for place in PLACES:
            if place not in s:
                continue
            for v in ARRIVE:
                if v in s and s.find(v) < s.find(place):
                    arrive_places.append(place)
                    break
        if arrive_places:
            fixed.append((ln_no, "at", arrive_places[0], s))
        else:
            fixed.extend(group)
    fixed.sort(key=lambda x: x[0])

    dedup, seen_ln = [], set()
    for e in fixed:
        if e[0] in seen_ln:
            continue
        seen_ln.add(e[0])
        dedup.append(e)
    return dedup


def check_person_location(name: str, lines: list, transition_window: int = 6) -> list:
    """人物位置跳变：连续两个不同的 place，中间无 move_in 过渡"""
    ev = person_positions(name, lines)
    if len(ev) < 2:
        return [], ev

    issues = []
    for k in range(1, len(ev)):
        prev_ln, prev_kind, prev_place, prev_txt = ev[k - 1]
        cur_ln, cur_kind, cur_place, cur_txt = ev[k]
        if prev_place == cur_place:
            continue
        # 中间（严格排除两端行）是否有一句真正的移动动作
        # BUG 修复：原来 gap 用 lines[prev_ln-1 : cur_ln] 把当前行也包进去了，
        # 于是永远能搜到 cur_place 这个地名 → 永不报错。改成 [prev_ln : cur_ln-1]。
        gap = lines[prev_ln: cur_ln - 1]
        has_transition = False
        for g in gap:
            if not g.strip():
                continue
            # a) 明确走到 cur_place
            for place in PLACES:
                for pat in MOVE_IN:
                    if pat.format(n=place) in g and place == cur_place:
                        has_transition = True
                        break
                if has_transition:
                    break
            if has_transition:
                break
            # b) 通用位移动作（"往里走/走过去"）也算人动了
            if any(v in g for v in GENERIC_MOVE):
                has_transition = True
                break
            # c) 出现另一个地名 + 位移动词，也算移动途中
            if any(v in g for v in ("走", "进", "出", "迈", "踏", "到", "回")) and any(pl in g for pl in PLACES):
                has_transition = True
                break
        # 2026-11-25 沙盘坑12补充：转场动作常写在「当前行」里（如 L105「出王宅…
        # 顺着巷子往外走，走到巷口」），而 gap=[prev_ln:cur_ln-1] 排除了当前行，
        # 导致看不到转场。若当前行在到达 cur_place 之前已有出/走/往等位移词，算有过渡。
        if not has_transition:
            head = cur_txt.split(cur_place)[0] if cur_place in cur_txt else cur_txt
            if any(v in head for v in GENERIC_MOVE) or \
               any(v in head for v in ("出", "走", "往", "来到", "退", "离")):
                has_transition = True
        if not has_transition and cur_ln - prev_ln > 0:
            issues.append(Issue(
                level="P1", kind="人物位置", subject=name,
                problem="位置从「%s」（L%d）跳到「%s」（L%d），中间无移动动作" % (prev_place, prev_ln, cur_place, cur_ln),
                lines=[prev_ln, cur_ln],
                hint="空间移动缺动因——第3章「出宅又回宅」同类。补一句走回去，或让位置不变。",
            ))
    return issues, ev


def main() -> int:
    ap = argparse.ArgumentParser(prog="物逻辑配平.py", description="物逻辑配平检查（只读）")
    ap.add_argument("--book")
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--file")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cast", help="额外指定人物名，逗号分隔（默认从 characters.json 取）")
    args = ap.parse_args()

    p = resolve(args.book, args.chapter, args.file)
    lines = read_lines(p)

    issues: list[Issue] = []
    prop_report = []
    # 2026-11-24 修（审核 B-09）：PROPS 原硬编码书1 五件道具，书2 契/印/册完全不认
    # → 书2 每章报 OK 是假绿。现在支持书内 canon/props_state.json 覆盖/追加。
    props = dict(PROPS)
    st_props: list[str] = []
    if args.book:
        pj = LIB / args.book / "canon" / "props_state.json"
        if pj.is_file():
            try:
                extra = (json.loads(pj.read_text(encoding="utf-8")) or {}).get("props") or {}
                if isinstance(extra, dict):
                    props.update(extra)
                    st_props = [k for k, v in extra.items() if isinstance(v, dict)]
            except Exception as e:
                issues.append(Issue("P2", "道具配平", "props_state.json", f"读失败：{e}"))
    for name, conf in props.items():
        if not isinstance(conf, dict):
            continue
        iss, ev, (na, nb) = check_prop(name, conf, lines)
        issues.extend(iss)
        if ev:
            prop_report.append((name, na, nb, len(ev), ev))
    # 书内声明的道具「正文有出现但零动作命中」= 词表没校准，别当 OK
    if st_props:
        raw_text = "\n".join(lines)
        hit = {r[0] for r in prop_report}
        dead = [n for n in st_props if raw_text.count(n) >= 1 and n not in hit]
        if dead:
            issues.append(Issue(
                "P2", "道具配平", "、".join(dead),
                f"正文出现但未命中任何离手/回手/使用动词，词表待校准（items=0 不代表没问题）"))
    # 零命中不是「没问题」，是「这条线没跑」——但只对声明了本书词表的书报
    # （书1 沿用内置表且从无 props_state.json，不打扰其既有 P2 基线）
    if args.book and st_props and not prop_report:
        issues.append(Issue(
            "P2", "道具配平", "全书",
            f"道具表（{len(props)} 件：{'、'.join(list(props)[:6])}…）与本章正文零命中，物逻辑未实际生效"
            f"；请补 02_书库/{args.book}/canon/props_state.json 声明的真实道具词表"))

    # 人物：优先 --cast，否则读 characters.json
    cast = []
    if args.cast:
        cast = [x.strip() for x in args.cast.split(",") if x.strip()]
    elif args.book:
        cj = LIB / args.book / "canon" / "characters.json"
        if not cj.exists():   # 2026-11-24：书根为过期镜像，只作回落
            cj = LIB / args.book / "characters.json"
        if cj.exists():
            try:
                d = json.loads(cj.read_text(encoding="utf-8"))
                items = d if isinstance(d, list) else d.get("characters", [])
                cast = [c.get("name") for c in items if isinstance(c, dict) and c.get("name")]
            except Exception:
                pass

    # 只查本章出场的人物
    text = "\n".join(lines)
    cast = [c for c in cast if c and text.count(c) >= 2]
    if not cast:
        # 兜底：characters.json 不可用或本章人物少，从正文里找高频人名
        cands = re.findall(r"[\u4e00-\u9fff]{2,3}(?=说|把|的|站|走|从)", text)
        from collections import Counter
        cast = [n for n, c in Counter(cands).most_common(6) if c >= 3]

    person_report = []
    for name in cast:
        iss, ev = check_person_location(name, lines)
        issues.extend(iss)
        if ev:
            person_report.append((name, ev))

    if args.json:
        print(json.dumps({
            "file": str(p),
            "issues": [asdict(i) for i in issues],
            "props": [{"name": n, "away": a, "back": b} for n, a, b, _, _ in prop_report],
            "cast": cast,
        }, ensure_ascii=False, indent=2))
        return 1 if issues else 0

    print("=" * 76)
    print("物逻辑配平 · %s" % p.name)
    print("=" * 76)

    if prop_report:
        print("\n【道具配平】")
        print("%-8s %8s %8s %10s" % ("道具", "离手", "回手", "配平"))
        print("-" * 76)
        for name, na, nb, nev, ev in prop_report:
            ok = "OK" if na <= nb + 1 else "★不平"
            print("%-8s %8d %8d %10s" % (name, na, nb, ok))

    if person_report:
        print("\n【人物位置轨迹】")
        for name, ev in person_report:
            print("\n  %s：" % name)
            for ln, kind, place, txt in ev:
                mark = "→" if kind == "move_in" else "·"
                print("    L%-4d %s %-6s %s" % (ln, mark, place, txt[:52]))

    if issues:
        print("\n" + "=" * 76)
        print("【问题】%d 处" % len(issues))
        print("=" * 76)
        for i, iss in enumerate(issues, 1):
            print("\n  %d. [%s] %s · %s" % (i, iss.level, iss.kind, iss.subject))
            print("     %s" % iss.problem)
            print("     行: %s" % iss.lines)
            if iss.hint:
                print("     → %s" % iss.hint)
    else:
        print("\n" + "=" * 76)
        print("未发现物逻辑问题。")
        print("=" * 76)

    p1 = sum(1 for i in issues if i.level == "P1")
    p2 = sum(1 for i in issues if i.level == "P2")
    print("\nP1: %d  P2: %d  结论: %s" % (
        p1, p2, "物理上不成立，须修" if p1 else "物理上成立"))
    return 1 if p1 else 0


if __name__ == "__main__":
    sys.exit(main())
