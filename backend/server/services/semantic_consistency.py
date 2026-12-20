"""阶段Y3：三类跨段语义一致性机检（P2 告警级，不阻断）。

Gemini 盲评阶段W稿二抓出的三类硬伤，此前机检都没有：
1. 道具跨段状态矛盾：同一具名道具「塞进柜底木板下」后，隔两段又「仍被按在柜台上」；
2. 人物身份一致性：第三人称对白里冒出「姐名 / 你姐」这类只有主角视角才知道的亲属信息，全文无获知交代；
3. 纪年一致：书内纪年（canon 里的「宁和十一年」）与真实纪年词（「民国」）同章混用。

设计原则（宁可漏报，不可误报污染 gate）：
- 只用**确定性正则**，不做指代消解、不调模型；
- 道具只认**名词一致**（外加一张极小的别名表：字条↔纸条、借条↔借据/欠条、收据↔收条）；
- 纪年锚只从书内 canon / 口径表读，读不到就标 unavailable（不猜、不扫正文自证）；
- 所有问题一律 P2，只告警，不影响 P0/P1 阻断；回放验证不达标就不接 gate。

公开纯函数（入参 str，返回 issue dict 列表）：
- check_prop_state(text, window=6)
- check_character_identity(text)
- check_era_consistency(text, book_dir=None)

另提供 run_semantic_checks(text, book_dir=None) 给 gate_service.run_all 用。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

FROM = "semantic_consistency"

# 具名道具的极小别名表（只收同一物件的换序/近写，不做指代消解）
PROP_ALIASES: dict[str, tuple[str, ...]] = {
    "字条": ("纸条",),
    "纸条": ("字条",),
    "借条": ("借据", "欠条"),
    "借据": ("借条", "欠条"),
    "欠条": ("借条", "借据"),
    "收据": ("收条",),
    "收条": ("收据",),
    "字据": ("字据",),
    "当票": ("当票",),
    "信": (),
}

# 收纳/藏匿动词：物件被放进某处（"把X塞进…" / "塞进X，…"）
_HIDE_BEFORE_RE = re.compile(
    r"(?:把|将)(?:那|这)?(?:一)?(?:张|份|个|只|根)?([\u4e00-\u9fff]{2,3}?)"
    r"(?:给)?(?:塞|藏|收|掖|揣|压|锁|埋)(?:进|入|到|在)"
)
_HIDE_AFTER_RE = re.compile(
    r"(?:塞|藏|收|掖|揣|压|锁|埋)(?:进|入|到|在)(?:了)?([\u4e00-\u9fff]{2})"
    r"(?=[，。；！？”」…,\s]|$)"
)
# 方位/容器字：出现这些字的 2 字词多半是"放去哪"而不是"放了什么"
_CONTAINER_CHARS = set("里中内上下口边底袋兜袖柜箱屉盒怀层角落缝间侧旁前后外")
_BAD_OBJS = {"东西", "玩意", "一半", "半截", "身后", "跟前", "这里", "那里", "自己",
             "什么", "哪里", "这边", "那边", "手边", "手心", "掌心", "手里", "一块", "几块"}
# "仍/还/又 + 拿/按/抽…"：物件被藏起之后又被按/拿在手上
_HOLD_RE = re.compile(r"(?:仍|还|又|依旧|依然|照样|还是|照旧)[^。！？]{0,6}?(?:按|拿|捏|攥|握|压|抽|递|摊|举|抓|扯|夺|翻|抚|拍|提|亮)")
# 阶段Z2 扩召回：无「仍/还/又」时也认的持握动词（"一把按在那张折好的报价字条上"）
_HOLD_VERB = r"(?:按|捏|攥|握|压|抽|递|摊|举|抓|扯|夺|翻|抚|拍|提|亮)"
# 阶段Z2：藏句触发词（"塞进去/压平/塞好"这类无名词收尾也认得）
_HIDE_TRIGGER_RE = re.compile(r"(?:塞|藏|收|掖|揣|压|锁|埋)(?:进|入|到|在|好|起来|进去)")
# 阶段Z2：从「把/将 + 修饰 + 物件 + 动作」（如"把纸条对折又对折…塞进去"）补出具名道具
_BA_OBJ_RE = re.compile(
    r"(?:把|将)(?:那|这)?(?:一)?(?:块|张|份|个|只|根|封|叠|沓)?([\u4e00-\u9fff]{2,3}?)"
    r"(?=对折|折|叠|揉|团|卷|搓|捏|压|塞|藏|收|掖|揣|撕|摊|按|拍|递|放|推|翻|抚|抽|扯|攥|握|拿)"
)
# 中间有"取回"动作就不算矛盾（Z2 补：抽回/拆开/翻开/打开/起出）
_RETRIEVE_RE = re.compile(
    r"(取出|拿出|摸出|掏出|抽出|翻出|揭开|掀开|捡起|拿起|取回|拿回|找回|要回|夺回|"
    r"抽回|拆开|翻开|打开|起出|揭起|翻起)"
)


def _paras(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def _sents(para: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？!?])", para or "") if s.strip()]


def _excerpt(s: str, n: int = 42) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _aliases(prop: str) -> tuple[str, ...]:
    return (prop,) + tuple(PROP_ALIASES.get(prop, ()))


def _extract_hidden_objects(sentence: str) -> list[str]:
    """从含"收纳动词"的句子里抽被藏的物件名词（只认 2–3 字名词）。"""
    out: list[str] = []
    for m in _HIDE_BEFORE_RE.finditer(sentence):
        obj = m.group(1)
        if len(obj) < 2 or obj in _BAD_OBJS or any(c in _CONTAINER_CHARS for c in obj):
            continue
        out.append(obj)
    for m in _HIDE_AFTER_RE.finditer(sentence):
        obj = m.group(1)
        if obj in _BAD_OBJS or any(c in _CONTAINER_CHARS for c in obj):
            continue
        out.append(obj)
    return out


def _extract_ba_objects(sentence: str) -> list[str]:
    """Z2：从「把/将 + 修饰 + 物件 + 动作」里补出具名道具（只认 2–3 字名词，滤掉方位/容器/泛称）。"""
    out: list[str] = []
    for m in _BA_OBJ_RE.finditer(sentence or ""):
        obj = m.group(1)
        if len(obj) < 2 or obj in _BAD_OBJS or any(c in _CONTAINER_CHARS for c in obj):
            continue
        out.append(obj)
    return out


def _hold_hit(psent: str, names: tuple[str, ...]) -> str:
    """psent 里是否出现"物件被藏后又被拿在手上"的按句。

    - 旧口径：句中有「仍/还/又…+持握动词」且句中有道具名；
    - Z2 扩召回：句中有「持握动词 + ≤10 字 + 道具名」（如"一把按在那张折好的报价字条上"），
      或「道具名 + ≤6 字 + 持握动词」（动词后不跟 在/进/入/到/回/出/起，排除"压在柜底"这类放置句）。
    """
    h = _HOLD_RE.search(psent)
    if h:
        return h.group(0)
    for nm in names:
        m = re.search(_HOLD_VERB + r"[^。！？]{0,10}?" + re.escape(nm), psent)
        if m:
            return m.group(0)
        m = re.search(re.escape(nm) + r"[^。！？]{0,6}?" + _HOLD_VERB + r"(?![在进入到回出起])", psent)
        if m:
            return m.group(0)
    return ""


# ---------------------------------------------------------------- 1. 道具跨段状态

def check_prop_state(text: str, window: int = 6) -> list[dict[str, Any]]:
    """道具跨段状态矛盾：同一具名道具被"藏/塞/收进某处"后，window 段内又被"仍/还/又 + 按/拿/抽…"。

    保守口径：只认名词完全一致（含极小别名表）；不做主语判定与指代消解；中间有取回动作则不算矛盾。
    阶段Z2 扩召回（修 Y2 终稿漏报）：
    - 藏句没有紧邻物件名（如"…塞进去压平"）时，从本句前文 / 上一句 / 上一段末句的
      「把/将 + 物件 + 动作」补出具名道具；
    - 按句允许没有「仍/还/又」：同句出现「持握动词 + 道具名」即可（如"一把按在那张报价字条上"）；
    - 仍保守：按句本身或中间段出现取回动词（取出/拿出/摸出/掏出/抽回/掀开/拆开/翻开/打开…）就不报。
    """
    paras = _paras(text)
    issues: list[dict[str, Any]] = []
    emitted: set[tuple[str, int]] = set()
    for hi, para in enumerate(paras):
        hsents = _sents(para)
        for si, hsent in enumerate(hsents):
            objs = _extract_hidden_objects(hsent)
            if not objs and _HIDE_TRIGGER_RE.search(hsent):
                # Z2：无名词收尾（"塞进去/压平"）→ 从本句（含"把纸条对折…"式前文）/ 前 1–2 句 / 上一段末句补道具名
                cands = _extract_ba_objects(hsent)
                if not cands:
                    ctx_sents = list(reversed(hsents[:si]))[:2]
                    if hi > 0:
                        ctx_sents += list(reversed(_sents(paras[hi - 1])))[:1]
                    for cs in ctx_sents:
                        cands = _extract_ba_objects(cs)
                        if cands:
                            break
                if cands:
                    objs = cands[:1]
            for obj in objs:
                names = _aliases(obj)
                for pi in range(hi + 1, min(len(paras), hi + 1 + window)):
                    if (obj, pi) in emitted:
                        continue
                    for psent in _sents(paras[pi]):
                        if not any(nm in psent for nm in names):
                            continue
                        hit = _hold_hit(psent, names)
                        if not hit:
                            continue
                        # 按句本身带取回动作 → 物件已回到手上，不算矛盾
                        if _RETRIEVE_RE.search(psent):
                            continue
                        # 中间段有取回动作 → 不算矛盾
                        between = paras[hi + 1:pi]
                        if any(bn in s and _RETRIEVE_RE.search(s)
                               for b in between for s in _sents(b) for bn in names):
                            continue
                        emitted.add((obj, pi))
                        issues.append({
                            "level": "P2",
                            "kind": "语义·道具跨段状态矛盾",
                            "from": FROM,
                            "detail": (f"「{obj}」第{hi + 1}段已「{_excerpt(hsent)}」，"
                                       f"第{pi + 1}段又「{_excerpt(psent)}」——中间没有取回动作"),
                            "hint": "重写时交代道具何时回到手上，或删掉其中一处被藏/被按的写法",
                        })
                        break
    return issues


# ---------------------------------------------------------------- 2. 人物身份一致性

_KIN_WORDS = r"(?:姐|妹|娘|妈|爹|爸|儿子|闺女|女儿|媳妇|老婆|哥哥|弟弟)"
_KIN_ADDR_RE = re.compile(r"你(?:家)?(?:的)?" + _KIN_WORDS)
_KIN_NAME_RE = re.compile(r"(?:姐|妹|娘|妈|爹|爸|儿子|闺女|女儿)(?:的)?名(?!字)")
# 获知/交代动词：全文出现任意一个就视为"关系有来路"，不告警（保守，宁漏勿误）
_KNOWN_RE = re.compile(
    r"(告诉|说漏|说破|透露|提起过|提过|说起过|说过|认出你|认得你|认识你|知道你|"
    r"晓得|早晓|听说|听闻|传言|传闻|打听|查过|问过|见过你|听人)"
)
_DIALOG_RE = re.compile(r"“([^”]{2,240})”|「([^」]{2,240})」|\"([^\"]{2,240})\"")


def _dialogue_spans(para: str) -> list[str]:
    out: list[str] = []
    for m in _DIALOG_RE.finditer(para or ""):
        q = next((g for g in m.groups() if g), "")
        if q:
            out.append(q)
    return out


def check_character_identity(text: str) -> list[dict[str, Any]]:
    """人物身份一致性：对白里出现「你姐/你娘/…/姐名」这类亲属信息，但全文没有任何获知交代。

    保守口径：只看**引号内对白**；只认第二人称亲属称呼（你姐/你娘/你妈/你儿子…）与
    「X名」（姐名/娘名/闺女名…，如「钟敲姐名」）；"你妈的/他娘的"这类骂人口头语跳过；
    全文只要出现一个获知动词（告诉/说漏/知道/打听…）就不告警（宁漏勿误）。
    """
    if _KNOWN_RE.search(text or ""):
        return []
    issues: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for pi, para in enumerate(_paras(text)):
        for q in _dialogue_spans(para):
            for rx in (_KIN_ADDR_RE, _KIN_NAME_RE):
                m = rx.search(q)
                if not m:
                    continue
                tail = q[m.end(): m.end() + 3]
                # "你妈的/他娘的" 骂人口头语跳过；"你妈的名字" 仍算
                if tail.startswith("的") and not tail.startswith(("的名字", "的名")):
                    continue
                tok = m.group(0)
                if (pi, tok) in seen:
                    continue
                seen.add((pi, tok))
                issues.append({
                    "level": "P2",
                    "kind": "语义·人物身份凭空获知",
                    "from": FROM,
                    "detail": (f"第{pi + 1}段对白「{_excerpt(q)}」里提到「{tok}」，"
                               "全文没有告诉/说漏/知道/打听等获知交代"),
                    "hint": "在前文补一句这人怎么得知这层关系，或删掉这句；若前文已有交代可忽略",
                })
                break
    return issues


# ---------------------------------------------------------------- 3. 纪年一致

# 真实纪年词（含清末民国年号 / 公元纪年词）
REAL_ERAS: tuple[str, ...] = (
    "民国", "光绪", "宣统", "同治", "咸丰", "道光", "嘉庆", "乾隆", "雍正", "康熙",
    "顺治", "崇祯", "天启", "泰昌", "万历", "隆庆", "嘉靖", "正德", "弘治", "成化",
    "天顺", "景泰", "正统", "宣德", "洪熙", "永乐", "建文", "洪武",
    "公元", "西元", "西历",
)
_MODERN_YEAR_RE = re.compile(r"(?<!\d)(?:18|19|20)\d{2}\s*年")
_ERA_ANCHOR_FILES = (
    "canon/口径表.md",
    "canon/clock.md",
    "canon/世界观.md",
    "canon/世界观图谱.json",
    "canon/设定.md",
    "bible/风格范式.md",
    "outlines/01_大纲与规划/世界观设定.md",
)
_ERA_CUE_RE = re.compile(r"(纪年|年号|时间锚|朝代|架空|不写现代|古代|民国|背景)")
# 阶段AB：纪年数字写法 = 元年 / 一~四位数字+年（中文数字或阿拉伯数字）
_ERA_YEAR_NUM_RE = re.compile(r"(?:元|[一二三四五六七八九十零〇\d]{1,4}年)")
# 旧版 `_ERA_STOP_CHARS`（单字停用表：任一字符命中就丢）把 2 字虚构年号「东升」的 东/升 误杀；
# 阶段AB 改为「整词黑名单 `_COMMON_WORD_YEARS`」——只有整个 2 字词是普通词时才丢。
_ERA_LEAD_FUNC_CHARS = set("在于是为自至到从当于向由据按将经")
_ERA_NUM_CHARS = set("一二三四五六七八九十零〇百千万两半几数")
_ERA_PARTICLE_CHARS = set("了着过的地得")
_COMMON_WORD_YEARS: frozenset[str] = frozenset({
    # 时间/年龄/数量类整词
    "今年", "明年", "去年", "前年", "后年", "当年", "次年", "翌年", "成年", "少年", "中年", "老年",
    "童年", "幼年", "万年", "千年", "百年", "多年", "每年", "常年", "数年", "累年", "历年", "下年",
    "上年", "头年", "末年", "初年", "终年", "全年", "半年", "整年", "隔年", "连年", "逐年", "往年",
    "昔年", "来年", "开年", "此年", "该年", "本年", "同年", "各年", "世纪", "好几",
    # 线索词自身/元词贴在「N年」前（如「背景2024年」「现代2024年」）
    "背景", "纪年", "年号", "时间", "朝代", "架空", "现代", "古代",
    # 数量/序数短语 + N年：第一年 / 这三年 / 近十年 / 数十年 / 上千年 / 好几年 …
    *{p + n for p in ("这", "那", "每", "哪", "某", "头", "前", "后", "近", "约", "满", "整", "第",
                      "余", "好几", "数", "隔", "往", "连", "逐", "同", "另", "下", "上", "初", "末",
                      "成", "少", "中", "老", "童", "幼", "壮", "青", "好")
      for n in "一二三四五六七八九十零〇百千万两半几数"},
    # 动词/副词 + N年：过了三年 / 已有五年 / 大约十年 / 不到十年 …
    "已有", "只有", "仅有", "足有", "共有", "约有", "大概", "大约", "将近", "接近", "超过", "不到",
    "不足", "整整", "足足", "历经", "经过", "已经", "前后", "先后", "连续", "接连", "共计", "合计",
    "约为", "约莫", "至少", "最多", "长达", "累计",
})


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8-sig") if p.is_file() else ""
    except OSError:
        return ""


def _is_non_era_token(tok: str) -> bool:
    """2 字候选 token 是否「普通词而非年号」（整词黑名单 + 数词/助词收尾 + 虚词粘字）。"""
    if tok in _COMMON_WORD_YEARS:
        return True
    if tok[1] in _ERA_NUM_CHARS or tok[1] in _ERA_PARTICLE_CHARS:
        return True
    if tok[0] in _ERA_LEAD_FUNC_CHARS or tok[1] in _ERA_LEAD_FUNC_CHARS:
        return True
    return False


def _extract_anchor_eras(canon_text: str) -> set[str]:
    """从 canon 的纪年线索行抽"书内纪年"（排除真实年号与常用非年号词；整词黑名单，不再用单字停用表）。

    做法：逐行找「N年 / 元年」写法，从「年」前取紧邻的连续汉字（至少 2 字），再取紧邻年号的
    后 2 字为候选年号；前 1 字若为虚词/介词（在/于/是/为/自/至/到/从/当…）只认后 2 字、不把
    虚词粘进年号（如「在宁和九年」→「宁和」，「纪年是十年」这种虚词收尾直接不算）。
    """
    eras: set[str] = set()
    for line in (canon_text or "").splitlines():
        if not _ERA_CUE_RE.search(line):
            continue
        for m in _ERA_YEAR_NUM_RE.finditer(line):
            j = m.start()
            while j > 0 and "\u4e00" <= line[j - 1] <= "\u9fff":
                j -= 1
            run = line[j:m.start()]
            if len(run) < 2:
                continue
            if run[-1] in _ERA_LEAD_FUNC_CHARS:
                continue  # 紧邻年号的前 1 字是虚词/介词 → 不构成 2 字年号
            tok = run[-2:]
            if tok in REAL_ERAS or _is_non_era_token(tok):
                continue
            eras.add(tok)
    return eras


def era_anchor_eras(book_dir: Path | str | None) -> set[str]:
    """从书内 canon 抽取虚构纪年锚（年号）集合。"""
    if not book_dir:
        return set()
    root = Path(book_dir)
    chunks = [_read(root / rel) for rel in _ERA_ANCHOR_FILES]
    return _extract_anchor_eras("\n".join(c for c in chunks if c))


def _era_detail(text: str, book_dir: Path | str | None = None) -> dict[str, Any]:
    text = text or ""
    anchors = era_anchor_eras(book_dir)
    real = [e for e in REAL_ERAS if e in text]
    m = _MODERN_YEAR_RE.search(text)
    if m:
        real.append(m.group(0).strip())
    if not anchors:
        return {"available": False, "reason": "书内 canon 未标出书内纪年（架空纪年锚取不到），跳过",
                "anchors": [], "fictional_in_text": [], "real_in_text": real, "issues": []}
    fic = [a for a in sorted(anchors)
           if re.search(re.escape(a) + r"(?:元|[一二三四五六七八九十零〇\d]{1,4}年)", text)]
    issues: list[dict[str, Any]] = []
    if fic and real:
        issues.append({
            "level": "P2",
            "kind": "语义·纪年混用",
            "from": FROM,
            "detail": (f"正文同时出现书内架空纪年「{'、'.join(fic)}」与真实纪年词「{'、'.join(real)}」"
                       "——两套纪年同章混用"),
            "hint": "删掉真实纪年词（如把物件称呼里的「民国」改成中性说法），或统一到书内纪年",
        })
    return {"available": True, "reason": "", "anchors": sorted(anchors),
            "fictional_in_text": fic, "real_in_text": real, "issues": issues}


def check_era_consistency(text: str, book_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """纪年一致：书内纪年（canon 标注）与真实纪年词（民国/光绪/公元/19xx年…）同章混用 → P2。

    book_dir 取不到书内纪年锚时标 unavailable、返回空列表（不猜、不扫正文自证）。
    """
    return list(_era_detail(text, book_dir)["issues"])


# ---------------------------------------------------------------- gate 入口

def run_semantic_checks(text: str, book_dir: Path | str | None = None) -> dict[str, Any]:
    """跑三类语义一致性检查，返回 gate_service 认得的结构（result 列表 + ok/status）。"""
    prop = check_prop_state(text)
    ident = check_character_identity(text)
    era = _era_detail(text, book_dir)
    issues = prop + ident + list(era["issues"])
    sub: dict[str, str] = {
        "prop_state": "ok",
        "character_identity": "ok",
        "era_consistency": "ok" if era["available"] else "unavailable",
    }
    out: dict[str, Any] = {
        "ok": True,
        "status": "ok" if era["available"] else "partial",
        "result": issues,
        "p0": 0,
        "p1": 0,
        "p2": sum(1 for i in issues if i.get("level") == "P2"),
        "checks": sub,
        "counts": {"prop_state": len(prop), "character_identity": len(ident),
                   "era_consistency": len(era["issues"])},
        "era_anchors": era["anchors"],
    }
    if not era["available"]:
        out["note"] = era["reason"]
    return out