# -*- coding: utf-8 -*-
"""character_voice_check.py — 角色声纹辨识度检查（只读不修）

来源：借鉴豆包《除名碑》同名工具（把遮名测试从主观印象变成可复现数字），
按本书适配：
  1. 角色名字段 = characters.json 的 characters[].id（本书用 id，不是 name）
  2. 声纹基准 = characters[].voice（v2 语法级硬约束，2026-11-16 写入）
  3. 句长上限写法兼容"≤8字""话≤8字""不超过8个字"
  4. 文白词表按本书三轨制（文书轨文言/口语轨南梁白话/内心轨今人白话）

四项判据（两两比对，台词≥3句才参与）：
  1. 句长中位数差 < 2 字      —— 节奏分不开
  2. 称呼/人称词集合 Jaccard > 70% —— 开口方式分不开
  3. 文白比例差 < 5 个百分点   —— 语体质感分不开
  4. 口头禅/标志词互串        —— A 的标志词出现在 B 嘴里
综合重合率 >60%（≥3项）报 P1「声纹不可分」。

用法：
  python character_voice_check.py --book 我在南梁写死法 [--chapter N] [--json]
退出码：0=无P1；1=有P1；2=参数错
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path
from statistics import median

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))

ROOT = Path(__file__).resolve().parents[3]
from paths import PATHS  # noqa: E402
LIB = PATHS.library
LQ, RQ = chr(0x201C), chr(0x201D)
QUOTE_RE = re.compile(LQ + r"([^" + RQ + r"]{1,200})" + RQ)

ADDRESS_WORDS = ["我","你","您","他","她","咱","小人","小的","属下","在下","本号","本官",
                 "本座","老夫","某","佐郎","明府","大人","老爷","郎君","娘子","掌柜",
                 "东家","师父","客官","官人","小哥","兄弟","先生","施主"]

# 2026-11-27 修（假红根因）：上面这些词里，**通用人称代词**不能用来区分"开口方式"。
# 「我/你/他/她/您/咱」是任何角色都要用的语法词——只要两个角色都说过"我"和"他"，
# 称呼集合必然高度重合，Jaccard 恒 > 0.7，于是"声纹不可分"这条几乎必报。
# 实测（第3章）：王劭集合={他,你,我}、沈砚集合={他,佐郎,小人,我}，
#   真实交集只有通用代词 {他,我}，jaccard=0.40 —— 但按原实现（把通用代词算进去）
#   却被算成 80% 并据此判 P1。这是把"都用了中文"当成"声纹分不开"。
# 判据的正确含义应该是：**自称/敬称/职业称谓**这类有身份选择性的词是否撞车。
GENERIC_PRONOUNS = {"我", "你", "您", "他", "她", "咱", "它", "我们", "你们", "他们"}
ADDRESS_WORDS_MARKED = [w for w in ADDRESS_WORDS if w not in GENERIC_PRONOUNS]
CLASSICAL_WORDS = ["之","其","乃","故","遂","焉","矣","无","莫","岂","此","者","也",
                   "若","弗","勿","何以","是以","而已","乎","哉","耶"]
PUNCT = "，。、；：！？—“”‘’（）《》…·"


def _read(p):
    try: return p.read_text(encoding="utf-8")
    except Exception: return ""


def book_dir(book):
    return LIB / book


def load_baseline(bd):
    """返回 (人名表(含别名), 声纹 dict(按主名), flags dict(按名), 别名→主名, 分级 dict)。

    2026-11-23：书2 档案里 CH-016 的 name 是「碑亭执事」，正文只叫「执事」，
    aliases 字段从来没人读 —— 第1/4章归属台词几乎为 0（18%），
    声纹与语域判据对书2 一直空跑。别名现在是 first-class：
    参与归属匹配，统计时并回主名，避免同一人报两条。
    """
    _cf = bd / "canon" / "characters.json"  # 2026-11-23 统一真源在 canon/，根为兼容回落
    if not _cf.exists():
        _cf = bd / "characters.json"
    cdoc = json.loads(_read(_cf) or "{}")
    entries = cdoc.get("characters", [])
    names, base, a2m = [], {}, {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        # 书2 的 id 是 CH-001 这类编号，正文里从不出现，所以优先取 name。
        main = (e.get("name") or e.get("id") or "").strip()
        if not main:
            continue
        if main not in a2m:
            names.append(main)
            a2m[main] = main
        al = e.get("aliases") or []
        if isinstance(al, str):
            al = [al]
        for x in al:
            x = (x or "").strip()
            if x and x not in a2m:
                names.append(x)
                a2m[x] = main
        if (e.get("voice") or "").strip():
            base[main] = e["voice"].strip()
    flags = {n: parse_voice_flags(base.get(a2m.get(n, n), "")) for n in names}
    # 角色人名不该被当成自己的「标志词」：王劭 voice 里「直呼'沈砚'不带敬语」
    # 是行为规定，进了 marks 就成了"叫一声对方名字即算用上语域"的后门。
    for n in names:
        fl = flags[n]
        fl["marks"] = [m for m in fl.get("marks", []) if m not in a2m]
    # 2026-11-23：配角分级。取 characters[].tier（A/B/C），无字段时按 voice 长度推定：
    # ≥35 字按 B、>0 字但 <20 字按 C、无 voice 按 C。判据见
    # 07_资料\风格范式\配角分级与出场预算.md —— 长尾普查显示神作 95% 配角说话 ≤9 次，
    # 对这些人跑「每场至少一个标志词」在数学上就不可能通过，是纯假红。
    tiers = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        main = (e.get("name") or e.get("id") or "").strip()
        if not main:
            continue
        t = (e.get("tier") or "").strip().upper()
        if t not in ("A", "B", "C"):
            vl = len((e.get("voice") or "").strip())
            t = "C" if vl < 20 else ("A" if vl >= 60 else "B")
        tiers[main] = t
        for x in (e.get("aliases") or []):
            if isinstance(x, str) and x.strip():
                tiers.setdefault(x.strip(), t)
    return names, base, flags, a2m, tiers


def parse_voice_flags(voice):
    """从 v2 声纹描述抽：标志词、禁词、句长上限。"""
    if not voice:
        return {"marks": [], "banned": [], "max_len": None}
    # 引号包裹的词（单引号/直引号/弯引号）
    # 2026-11-23 修正：原上限 {1,14} 太短，`官腔词'上头/照例/按规矩/压/呈/公事'` 整串 19 字
    # 匹配不到，王劭的官腔词因此从没进过 marks，工具从未检查他是否用官腔 —— 假绿。
    # 2026-11-23 第二轮：原实现用 re.findall 丢了位置信息，分不清引号是「标志词」还是「例证」。
    # 顾阿绫 voice 是「句末高频用'的'收尾，如'我抄过那些收据的'」——「如」后面那句是举例，
    # 被当成必用标志词，18 字整句台词进了 marks；结果第2章报「命中2种」、第6章报「0种」，
    # 两条互相矛盾的 P1 全建立在这上面。改为带位置抽取，按前文判断引号性质。
    cited = [(m.group(1), m.start()) for m in
             re.finditer(r"['\u2018\u201c\u300c\u300e]([^'\u2019\u201d\u300d\u300f]{1,40})['\u2019\u201d\u300d\u300f]", voice)]
    # 2026-11-23 修正：原正则 `(?:禁|不用|不说|从不|...)` 在「从不用'道理'」里
    # 先匹配到「从不」，只吃到后面的「用」，banned 变成 ['用']；
    # 而「道理」「规矩」反被抽进 marks 当**必用**标志词 —— 禁词与标志词彻底互换，
    # 书2 沈七因此被误报 3 条 P1。改为：禁止词优先，然后按「引用串」连续抽取，
    # 抽到第一个非引号字符即停（`从不问'为什么'，只问'多少'` 只会抽到「为什么」）。
    banned = []
    _QO, _QC = "'\u2018\u201c\u300c\u300e", "'\u2019\u201d\u300d\u300f"
    for _m in re.finditer(r"(?:从不用|不用|不说|从不|不喊|不叫|禁)", voice):
        _tail = voice[_m.end():_m.end() + 40]
        _k = 0
        while _k < len(_tail) and _k < 2 and _tail[_k] not in _QO:
            _k += 1
        _i = _k
        while _i < len(_tail):
            ch = _tail[_i]
            if ch in _QO:
                _q = re.match(r"[" + _QO + r"]([^" + _QC + r"]{1,12})[" + _QC + r"]", _tail[_i:])
                if not _q:
                    break
                _w = _q.group(1).strip()
                if _w and _w not in banned:
                    banned.append(_w)
                _i += _q.end()
            elif ch in "/｜|、，, ":
                # 并列分隔继续抽：「不用'我'/'小人'」两个都该进禁止词，
                # 原实现遇到「/」就停，只抽到「我」，「小人」反被抽进必用标志词。
                _i += 1
            else:
                break
    # 2026-11-17 修正：只保留「专属」标志词，剔除通用虚词/人称/过长解析噪声。
    # 起因：作家实测第6章 P1 降不下来——「我」「的」被当专属 mark，但所有人都合法用，
    # 必然互串；王劭 mark 里还有"每场至少一个；直呼"这种解析噪声。工具缺陷，非文本缺陷。
    GENERIC = {"我", "你", "他", "她", "的", "了", "是", "不", "说", "在", "有", "这", "那",
               "一个", "什么", "什么X", "什么叫X", "不是", "就是", "自己", "我们", "你们"}
    marks, weak = [], []
    for q, pos in cited:
        lead = voice[max(0, pos - 8):pos]
        # 「如/例如/比如/像」后面引的是例证，不是标志词
        if re.search(r"(?:如|例如|比如|譬如|像)\s*$", lead):
            continue
        # 引号内可能是 `甲/乙/丙` 这种斜杠分组，必须先拆再逐条判长度。
        # 原实现整串当一条，超 8 字即丢，导致成组的官腔词/账房词全部丢失。
        for w in re.split(r"[/｜|]", q):
            w = w.strip()
            # 2026-12-08：口头禅常带句末标点（「依据何在？」）。
            # 原来「含句读=整句示范」直接丢弃，导致带问号的招牌台词永远成不了标志词，
            # 串味判据（甲的口头禅由乙说）根本没有数据可判。
            w = w.rstrip("。，！？；：")
            if not w or w.isdigit() or w in banned or w in GENERIC:
                continue
            # 含句中标点 = 整句示范（「我不去。我不去。」），不是词
            if any(ch in w for ch in "。，！？；;、"):
                continue
            # 过长（>8字）= 解析切错
            if len(w) > 8:
                continue
            if w in ("每场至少一个", "至少一个", "每场"):
                continue
            # 「你说，什么叫X」这类是句式模板不是词，永远不可能字面命中，留着只会造成假红
            if "X" in w:
                continue
            # 单字词（钱/账/两）命中率接近 100%，当「必用标志」必然假红；
            # 单独收进 weak，只做密度参考，不参与 self_check 判错。
            if len(w) == 1:
                if w not in weak:
                    weak.append(w)
                continue
            if w not in marks:
                marks.append(w)
    # 句长上限/下限：兼容 ≤8字 / 话≤8字 / 不超过8个字 / 中位8 /
    # 句长中位4–9字 / 句长中位≥20字。2026-12-09 加区间与下限：
    # 只写“短句”无法机检，必须把声纹写成数字区间。
    min_len = None
    cap = None
    rng = re.search(r"句长中位\s*(\d+)\s*[–—\-~至]\s*(\d+)\s*字", voice)
    if rng:
        min_len, cap = int(rng.group(1)), int(rng.group(2))
    else:
        for pat in (r"[≤<=]+\s*(\d+)\s*字", r"不超过\s*(\d+)\s*个字",
                    r"话\s*≤\s*(\d+)\s*字", r"中位\s*(\d+)(?!\s*[–—\-~至])"):
            m = re.search(pat, voice)
            if m:
                cap = int(m.group(1)); break
        m = re.search(r"句长中位\s*[≥>=]+\s*(\d+)\s*字", voice)
        if m:
            min_len = int(m.group(1))
    return {"marks": marks[:8], "weak": weak, "banned": banned, "max_len": cap, "min_len": min_len,
            # voice 里明写「每场至少一个」才算强制指标；没写的是场合性用词
            # （沈砚的「小人」只在对上/公事场合用，对顾阿绫的章不出现是正常的），
            # 拿它当每章必用会全员误报。
            "must_each": bool(re.search(r"每场至少|每章至少|每场必有|每章必有", voice))}


def _explicit_speaker(seg, names):
    """seg 中判定明确说话人，返回人名或 None。

    规则A：「人名」紧跟 说/道/问/答/喊/叫/笑/想/冒号
    规则B：seg 以冒号结尾（「王劭的手指停在那格上：」这类「人名+动作+冒号」），
           取冒号前最靠后的人名。中文里这个句式极常见，只按规则A会漏掉大量台词。
    """
    best, bi = None, -1
    for n in names:
        for mm in re.finditer(re.escape(n), seg):
            tail = seg[mm.end():mm.end() + 2]
            if tail[:1] in "说道问答喊叫唱骂笑想：:":
                if mm.start() > bi:
                    bi, best = mm.start(), n
    if best:
        return best
    stripped = seg.rstrip()
    if stripped.endswith(("：", ":")):
        head = stripped[:-1]
        for n in names:
            i = head.rfind(n)
            if i > bi:
                bi, best = i, n
    return best


def _leading_name(seg, names):
    """引号紧后面紧跟「人名 + 动作，」，取该人名。

    形如 `“这一册不是僧传。”王劭直起身，“你抄你的。”` —— 引号后第一个名字
    就是说话人，但「直起身」不在动词表里，规则A/B 都接不住，会整段错位。
    """
    head = seg.lstrip()[:10]
    for n in names:
        pos = head.find(n)
        if 0 <= pos <= 2:
            return n
    return None


def _leading_subject(seg, names):
    """段首（前 10 字内、位置 0–2）就是人名：通常就是本段动作/说话主体。

    2026-12-09：v13 这类“周砚把纸抽回来，……：“……””极多，
    原规则只认“人名+说/道/：”，大量段落被记未归属（9/43，21%）。
    只在段首前 10 字、位置 0–2 认，避免把句中动作主语误当说话人。
    """
    head = (seg or "").lstrip()[:10]
    for n in names:
        pos = head.find(n)
        if 0 <= pos <= 2:
            return n
    return None


def utterances(text, names):
    """按中文引号切台词并归属说话人。

    2026-11-23 重写归属：原实现是「引号前 30 字内最近的人名」，在纯对答段落里必然出错——
    上一句说完甲，下一句是乙的话，30 字窗内仍然只有甲的名字，于是乙的台词被判给甲。
    实测第4章王劭 26 句里混进沈砚 6 句、沈砚 22 句里混进王劭 3 句，
    「王劭有没有用官腔词」这类结论全部失真。

    新规则，按空行分段处理：
      1. 段内出现「人名 + 说/道/问/答/：」→ 用该人名（引号前后 12~20 字都看）
      2. 段内已确立说话人 → 同段后续无标记引号归同一人（一段里通常一个人连着说）
      3. 段内只出现两个人名且其中一人已开口 → 归另一人（双人对答）
      4. 仍判不出 → 记未归属，不猜。宁可少归属，不可错归属。
    """
    out = {n: [] for n in names}
    unattributed = []
    # 第一遍：只认明确标记（含段内同一人连说、段内双人对答）
    resolved = []
    for para in re.split(r"\n\s*\n", text):
        said = []
        in_para = [n for n in names if n in para]
        for m in QUOTE_RE.finditer(para):
            line = m.group(1).strip()
            if not line:
                continue
            pre = para[max(0, m.start() - 20):m.start()]
            post = para[m.end():m.end() + 12]
            sp = (_explicit_speaker(pre, names) or _explicit_speaker(post, names)
                  or _leading_name(post, names) or _leading_subject(para, names))
            if sp is None and said:
                if len(set(said)) == 1:
                    sp = said[-1]
                elif len(in_para) == 2:
                    other = [n for n in in_para if n != said[-1]]
                    sp = other[0] if other else None
            resolved.append([line, sp])
            if sp:
                said.append(sp)
    # 第二遍：本书是「对话单句成段」，大量台词独立成段、段内根本没有人名。
    # 2026-11-27 修（归属误判根因，比"声纹不可分"更上游）：
    # 原实现要求"本章明确标记的说话人恰好 2 人"才交替推断——条件太松。
    # 实测第3章：本章有 沈砚/王劭/门房 三个角色开口，但只认到 2 个明确标记，
    # 于是门房那句"等也没用。佐郎这几日忙…"被归给王劭，沈砚的"我等他""站到散衙"
    # 被归给沈砚又因交替规则错位 —— 两人的台词集合被搅在一起，
    # 句长中位 5.0/6.0、称呼集完全相同（都是 {佐郎,小人}）→ 必然判"声纹不可分"。
    # 收紧：交替推断只允许在**该段确实只有这两个人可能说话**时进行，
    # 即段内出现的人名集合 ⊆ {last, other}，且该段没有第三人称动作主语。
    # 判不准就记未归属（宁可少归属，不可错归属——这是本函数原本写下的原则）。
    marked = {r[1] for r in resolved if r[1]}
    last = None
    para_of = []          # 与 resolved 对齐：每句所属段落
    _i = 0
    for para in re.split(r"\n\s*\d*\s*\n", text):
        for _m in QUOTE_RE.finditer(para):
            para_of.append(para)
    for idx, (line, sp) in enumerate(resolved):
        seg = para_of[idx] if idx < len(para_of) else ""
        if sp:
            out[sp].append(line)
            last = sp
            continue
        others_in_seg = [n for n in names if n in seg]
        allowed = set()
        if last and len(marked) >= 2:
            allowed = {last} | (marked - {last})
        # 只在「段内人名全部落在这两人之内」时才交替
        if last and len(marked) == 2 and others_in_seg and set(others_in_seg) <= allowed:
            other = [n for n in marked if n != last]
            sp2 = other[0]
            out[sp2].append(line)
            last = sp2
        else:
            unattributed.append(line)
    return out, unattributed


def load_chapters(bd, chapter, text=None):
    """取本章正文——**只取一份，工作位优先**（2026-11-24 修）。

    2026-12-08：加 text 入参。体检跑的是编辑器当前稿（可能未保存），
    不能只读磁盘旧稿，否则“改完再体检”永远检的是上一版。

    原实现先扫 定稿归档、再扫 chapters，两次都 append 进 cands：
    - 返修期工作位有返稿、归档有旧稿 → 同一章被算两遍，旧稿的 P1 把新稿的绿盖掉
      （第4章连返 5 次"不过"，真相是闸门一直在读归档旧稿；原稿本身还因此报 P1=2，同一条重复两次）
    - 只有归档没有工作位时（绝大多数章）结果与以前一致
    """
    if text is not None:
        return [(f"第{chapter:02d}章.md" if chapter else "输入稿", text)]
    # 2026-11-26 C37 收口：先问统一取稿入口（章目录 chapters/第NN章/第NN章.md 也认）
    if chapter is not None:
        try:
            import sys as _s
            import pathlib as _pl
            _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
            from chapter_locator import locate as _locate
            _hit = _locate(bd, int(chapter))
            if _hit is not None:
                return [(_hit.name, _hit.read_text(encoding="utf-8"))]
        except Exception:  # noqa: BLE001
            pass
    for sub in ("chapters", "chapters/定稿归档"):
        d = bd / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            if "发布包" in p.name or "备份" in p.name:
                continue
            m = re.search(r"第(\d+)章", p.name)
            if not m:
                continue
            if chapter is not None and int(m.group(1)) != chapter:
                continue
            return [(p.name, p.read_text(encoding="utf-8"))]
    return []


def _len_median(lines):
    # 2026-12-09：声纹写的是“句长中位”，统计单位应是**句**，不是整段引号。
    # 合成器允许同一角色把几句话放在一对引号里；按整段统计会把 4 个 6 字短句算成 24 字，
    # 误报“声中位超标”，反过来逼写手把每句都拆成电报体。这里按句号/问号/感叹号/分号切句。
    vals = []
    for l in lines:
        for s in re.split(r"[。！？；]+", l):
            n = len([c for c in s if c not in PUNCT])
            if n:
                vals.append(n)
    return median(vals) if vals else 0.0


def _addr_set(lines):
    """角色台词里的**有身份选择性的**称谓集合（排除通用人称代词）。

    见 ADDRESS_WORDS_MARKED 上方注释：通用代词计入会让「声纹不可分」恒成立。
    一侧若全是通用代词（例如王劭只说"我/你"），该侧集合为空 —— 此时不能用
    Jaccard 判"分不开"，应看另一侧是否有专属称呼（那恰恰说明分得开）。
    """
    txt = "".join(lines)
    return {w for w in ADDRESS_WORDS_MARKED if w in txt}


def _classical_ratio(lines):
    txt = "".join(c for c in "".join(lines) if c not in PUNCT)
    if not txt: return 0.0
    return sum(txt.count(w) for w in CLASSICAL_WORDS) / len(txt) * 100.0


def _jaccard(a, b):
    if not a and not b: return 1.0
    u = a | b
    return len(a & b) / len(u) if u else 0.0


def compare_pair(a, b, ua, ub, flags):
    la, lb = _len_median(ua), _len_median(ub)
    hit_len = abs(la - lb) < 2
    sa, sb = _addr_set(ua), _addr_set(ub)
    jac = _jaccard(sa, sb)
    # 2026-11-27 修：一侧的**专属称谓集为空**时，Jaccard 无意义。
    # 例：王劭只说"我/你"（无专属自称），沈砚有"小人/佐郎"——两者其实分得开，
    # 但空集参与 Jaccard 会算出 0 或 1 的噪声。此时改判「分得开」，不记 hit。
    # 只有两侧都有专属称谓且高度重合，才算「开口方式分不开」。
    hit_addr = bool(sa and sb) and jac > 0.70
    hit_style = abs(_classical_ratio(ua) - _classical_ratio(ub)) < 5.0
    fa, fb = flags.get(a, {}), flags.get(b, {})
    txt_a, txt_b = "".join(ua), "".join(ub)
    # 互串只看 ≥2 字的标志词：单字（呈/压/呢）太泛，
    # 「呈上去」含「呈」就判王劭的标志串进沈砚嘴里，是假红。
    ma = [m for m in fa.get("marks", []) if m and len(m) >= 2]
    mb = [m for m in fb.get("marks", []) if m and len(m) >= 2]
    hit_mark = any(m in txt_b for m in ma) or any(m in txt_a for m in mb)
    hits = [hit_len, hit_addr, hit_style, hit_mark]
    return {"a": a, "b": b, "median_a": round(la,1), "median_b": round(lb,1),
            "addr_jaccard": round(jac,2),
            "addr_a": sorted(sa), "addr_b": sorted(sb),
            "style_a": round(_classical_ratio(ua),1), "style_b": round(_classical_ratio(ub),1),
            "hit_len": hit_len, "hit_addr": hit_addr, "hit_style": hit_style, "hit_marks": hit_mark,
            "ratio": round(sum(1 for h in hits if h)/4.0, 2)}


def drift_check(name, lines, flags):
    """声纹漂移：中位是统计倾向降 P2；禁词是硬伤仍 P1。"""
    msgs = []
    f = flags.get(name) or {}
    cap = f.get("max_len")
    floor = f.get("min_len")
    med = _len_median(lines)
    if cap and med > cap + 1:
        msgs.append(("P2", f"{name} 声纹声明中位≤{cap}字，实际中位{med:.0f}字（超{med/cap:.1f}倍）"))
    if floor and med < floor - 1:
        msgs.append(("P2", f"{name} 声纹声明中位≥{floor}字，实际中位{med:.0f}字（短了{floor-med:.0f}字）"))
    txt = "".join(lines)
    bad = [b for b in f.get("banned", []) if b and b in txt]
    if bad:
        msgs.append(("P1", f"{name} 用了明令禁词：{'、'.join(bad)}"))
    return msgs


def self_check(name, lines, flags):
    """判「这个人有没有做到自己声纹卡里写的事」——不是和谁像不像，是像不像他自己。

    起因（2026-11-23）：第4章王劭 voice 明写『官腔词 上头/照例/按规矩/压/呈/公事 每场至少一个』，
    实际台词是「照抄。」「抄你的。」「你认什么。」「我清楚什么。」—— 官腔词一个没有。
    而本工具只算两人重合度（沈砚/王劭 50%，低于 60%），判 P1=0。
    规矩写在人物档案里，判据一个都没有 —— 这是比"两人像"更根子上的假绿。

    只认 ≥2 字的标志词。单字（压/呈）太泛，正文里"压不住我也压"就会误命中，
    纳入判定等于给自己开后门。
    """
    f = flags.get(name) or {}
    # 2026-11-23：长于 4 字的标志词几乎都是「一句示范台词」（「上船吧」「我錾下去」
    # 「这块石头有脾气」），说过一次就算兑现，按密度要求复用是荒唐约束。
    # 只有短词（官腔词/账目词/自称/固定句头）才纳入密度判定。
    marks = [m for m in f.get("marks", []) if m and 2 <= len(m) <= 4]
    if not marks:
        return []
    n = len(lines)
    if n < 3:
        return []
    txt = "".join(lines)
    kinds = [m for m in marks if m in txt]
    # 「每场至少一个」不能按字面放过：王劭 24 句里只出现 1 次「上头」也满足"至少一个"，
    # 但整章官腔就此失守。改为按密度判——每 8 句台词至少 1 种语域词。
    need = max(1, n // 8) if f.get("must_each") else 1
    # 2026-11-23：need 原为 max(1, n//8)，可以超过声明的词数——
    # 顾阿绫只声明 2 个标志词（工钱/定钱）却要求命中 3 种，数学上永不通过。
    need = min(need, len(marks))
    if len(kinds) >= need:
        return []
    msg = (f"{name} 语域特征失守：声纹卡声明 {len(marks)} 个标志词"
           f"（{'/'.join(marks)}），本章 {n} 句台词只命中 {len(kinds)} 种"
           + (f"，按密度至少需要 {need} 种" if f.get("must_each") else ""))
    # 分两级：voice 明写「每场至少一个」的是强制指标，缺席即 P1；
    # 没写的属于场合性用词，只在台词够多（≥10 句）时才提示 P2，
    # 避免"沈砚对顾阿绫说话没自称小人"这种正常情况被判错。
    if f.get("must_each"):
        return [("P1", msg)]
    if n >= 10:
        return [("P2", msg)]
    return []


def carded_names(book: str = ""):
    """真正写了声纹卡的人（读 v2/v3 的「## 人名（…）· 声音硬约束」标题）。

    2026-11-22 修正：API化后多本书共存，声纹卡必须按书读（canon/人物声音硬约束.md），
    否则全局 04_调研/ 的书1声纹卡会污染书2的检查（书2报"全员无卡"假红）。
    """
    # 优先：当前书的书库内声纹卡
    if book:
        local = LIB / book / "canon" / "人物声音硬约束.md"
        if local.exists():
            t = local.read_text(encoding="utf-8")
            out_local = set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})（[^）]*）", t, re.M))
            out_local |= set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})·\s*声音硬约束", t, re.M))
            out_local.discard("数据基线")
            if out_local:
                return out_local
    # 回落：只看当前书 canon 下的 v2/v3（旧全局 04_调研/ 会把书1 声纹塞给书2，已废弃）
    out = set()
    base = (LIB / book / "canon") if book else (LIB / "我在南梁写死法" / "canon")
    for fn in ("人物声音硬约束_v2.md", "人物声音硬约束_v3.md"):
        p = base / fn
        if not p.exists():
            continue
        try:
            t = p.read_text(encoding="utf-8")
        except Exception:
            continue
        out |= set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})（[^）]*）\s*·?\s*声音硬约束", t, re.M))
        # 兼容「## 沈砚（主角）· 声音硬约束」与「## 沈砚· 声音硬约束」两种写法
        out |= set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})（[^）]*）", t, re.M))
    out.discard("数据基线")
    return out


def card_coverage(book, chapter, names_in_baseline, tiers=None, bd=None):
    """在场角色是否都有声纹卡 —— 2026-11-18 新增（坑3 的机制化）。

    起因：第1章裴县令、吴掌柜戏份重，characters.json 已登记但**无 voice 字段**，
    皂隶连登记都没有。本工具报 P1=0 —— **不是因为写得好，是因为没东西可比**。
    这类"无卡假绿"比报错危险，所以必须单独查并报 P1。

    判定用的是「真写过声纹卡的人」= carded_names()，
    不是 characters.json 的登记名册（登记不等于有卡）。
    """
    import json as _json
    bd = Path(bd) if bd else book_dir(book)
    issues = []
    if bd is not None and Path(bd) != book_dir(book):
        carded = set()
        for fn in ("人物声音硬约束.md", "人物声音硬约束_v3.md", "人物声音硬约束_v2.md"):
            p = Path(bd) / "canon" / fn
            if not p.is_file():
                continue
            t = p.read_text(encoding="utf-8", errors="replace")
            carded |= set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})（[^）]*）", t, re.M))
            carded |= set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})·\s*声音硬约束", t, re.M))
        # 新开书只有 canon/角色.md（## 人名 + 声纹/禁 两行），也算有卡。
        p = Path(bd) / "canon" / "角色.md"
        if p.is_file():
            t = p.read_text(encoding="utf-8", errors="replace")
            carded |= set(re.findall(r"^##\s*([\u4e00-\u9fa5]{2,4})\s*$", t, re.M))
        carded.discard("数据基线")
        carded.discard("角色")
    else:
        carded = carded_names(book)      # 真有卡的人，按书读；不是 characters.json 登记名册
    cc = bd / "canon" / "chapter_continuity.json"  # 真源在 canon/
    if not cc.exists():
        cc = bd / "chapter_continuity.json"  # 兼容旧根镜像
    if not cc.exists():
        return issues
    try:
        d = _json.loads(cc.read_text(encoding="utf-8"))
    except Exception:
        return issues
    chs = d.get("chapters") or d
    # 全书模式（chapter=None）要扫**所有章**的在场角色，不能因为没传 chapter 就跳过
    # ——否则 `--book X`（全书自查）会漏报，成了第二种假绿。
    keys = [str(chapter)] if chapter else list(chs.keys())
    all_miss = []
    for k in keys:
        cast = [re.sub(r"[（(].*", "", x).strip()
                for x in (chs.get(k, {}).get("cast") or [])]
        if not cast:
            continue
        miss = [c for c in cast if c not in carded]
        # 2026-11-23：C 级（一次性场景人物）不要求声纹卡。
        # 判据见 07_资料\风格范式\配角分级与出场预算.md —— C 级只给「一个标签动作 + 一句最像他的话」，
        # 本来就不该背着 long-form 声纹卡；对他们报「无卡」是把长尾配角当主角管。
        if tiers:
            miss = [m for m in miss if tiers.get(m, "C") != "C"]
        for m in miss:
            if m not in all_miss:
                all_miss.append(m)
    if all_miss:
        issues.append({
            "level": "P1",
            "chapter": ("第%d章" % chapter) if chapter else "全书",
            "msg": ("在场角色无声纹卡：%s —— 工具报 P1=0 不代表写得好，"
                    "是因为这几人没有约束可比。补卡后再判（format 见 人物声音硬约束_v2.md）"
                    % "、".join(all_miss)),
        })
    return issues


def _merge_aliases(u, a2m):
    """把别名名下的台词并回主名，避免同一人出现两条声纹记录。"""
    merged = {}
    for k, v in u.items():
        main = a2m.get(k, k)
        merged.setdefault(main, []).extend(v)
    return merged


def run(book, chapter, text=None, bd=None):
    """bd：书根目录。后端每本书在用户数据目录，不在 engine/library，
    必须由调用方直接给路径，否则声纹基线读不到（2026-12-08 加）。"""
    bd = Path(bd) if bd else book_dir(book)
    names, base, flags, a2m, tiers = load_baseline(bd)
    chapters = load_chapters(bd, chapter, text)
    issues, pairs = [], []
    stats = {"chapters": len(chapters), "attributed": 0, "unattributed": 0}
    # 无卡检查先跑：它在场但无卡，后面的相似度结论都不可信
    issues.extend(card_coverage(book, chapter, names, tiers, bd=bd))
    if not chapters:
        if chapter:
            # 2026-11-25：指定了章却拿不到正文，不能安静 exit 0 当"声纹没问题"
            return {"book": book, "p0": 0, "p1": 1, "p2": 0,
                    "issues": [{"level": "P1",
                                "msg": f"CHAPTER_TEXT_MISSING 第{chapter}章正文不存在："
                                       f"声纹查未执行，不能记为通过"}],
                    "pairs": [], "stats": stats}
        return {"book": book, "p0":0, "p1":0, "p2":0,
                "issues":[{"level":"P2","msg":"没有可扫的正文"}], "pairs":[], "stats":stats}
    for cname, text in chapters:
        u, unattr = utterances(text, names)
        u = _merge_aliases(u, a2m)
        stats["attributed"] += sum(len(v) for v in u.values())
        stats["unattributed"] += len(unattr)
        active = [n for n in names if len(u.get(n, [])) >= 3]
        thin = [n for n in names if 0 < len(u.get(n, [])) < 3]
        for n in active:
            t = tiers.get(n, "A")
            for level, msg in drift_check(n, u[n], flags):
                issues.append({"level": level, "chapter": cname, "msg": msg})
            # 按级降标（2026-11-23，判据见 07_资料\风格范式\配角分级与出场预算.md）：
            #   A 承重角色 —— 语域密度全查（必须做到自己声纹卡里写的每场语域）
            #   B 功能角色 —— 只查禁词与句长（drift），不查「必用标志词」；他只代表一方语域，
            #                一生露面就几次，强制密度会逼作家给他加戏
            #   C 场景人物 —— 不查声纹，只查出场预算（≤3 段）
            if t == "A":
                for lvl, msg in self_check(n, u[n], flags):
                    issues.append({"level": lvl, "chapter": cname, "msg": msg})
            elif t == "C" and len(u[n]) > 3:
                issues.append({"level": "P2", "chapter": cname,
                               "msg": (f"{n} 是 C 级场景人物，本章说了 {len(u[n])} 句，"
                                       f"超出预算 3 句 —— 要么升级为 B 级并补档，要么压缩戏份")})
        # 口头禅串味（2026-12-08）：甲的口头禅出现在乙的台词里。
        # 这是用户实读最先看出的问题（「依据何在？」是孙清衡的口头禅，第1章由陆簿评说），
        # 原判据只查“两人声纹是否不可分”，不查“标志词归错人”，所以没报。
        for n in names:
            for m, lines_m in u.items():
                if m == n:
                    continue
                marks_n = flags.get(n, {}).get("marks") or []
                hits = []
                for mark in marks_n:
                    hs = [x for x in lines_m if mark in x]
                    if hs:
                        hits.append((mark, hs))
                if hits:
                    mark, hs = hits[0]
                    issues.append({"level": "P2", "chapter": cname,
                                   "msg": (f"{m} 的台词里出现 {n} 的口头禅「{mark}」×{len(hs)}："
                                           f"{hs[0][:40]}（声纹串味；刻意引用请加引述标记）")})
        # 两两比对只纳入 A/B 级：C 级根本没有可比的长台词，拉进来必然制造假红
        active_cmp = [n for n in active if tiers.get(n, "A") in ("A", "B")]
        for i in range(len(active_cmp)):
            for j in range(i+1, len(active_cmp)):
                a, b = active_cmp[i], active_cmp[j]
                pr = compare_pair(a, b, u[a], u[b], flags)
                pr["chapter"] = cname
                pairs.append(pr)
                if pr["ratio"] > 0.60:
                    det = []
                    if pr["hit_len"]: det.append(f"句长中位差{abs(pr['median_a']-pr['median_b']):.1f}字")
                    if pr["hit_addr"]: det.append(f"称呼重合{pr['addr_jaccard']:.0%}")
                    if pr["hit_style"]: det.append(f"文白差{abs(pr['style_a']-pr['style_b']):.1f}点")
                    if pr["hit_marks"]: det.append("标志词互串")
                    # 2026-11-17 修正：小样本判 P1 是假阳性。
                    # 起因：第5章顾阿绫仅4句、陈阿满13句，两人都必须用"我/你"，
                    # 称呼必然100%重合；在"对话一字不改"约束下无法破坏。
                    # 4-5句的样本不足以支撑"声纹不可分"的结论，降为 P2 提示。
                    thin_pair = min(len(u[a]), len(u[b])) < 6
                    lvl = "P2" if thin_pair else "P1"
                    note = "（小样本<6句，仅供参考不作判据）" if thin_pair else ""
                    issues.append({"level":lvl,"chapter":cname,
                                   "msg":f"{a}/{b} 声纹不可分（重合{pr['ratio']:.0%}）："+";".join(det)+note})
        if len(active) < 2 and thin:
            issues.append({"level":"P2","chapter":cname,
                           "msg":f"台词样本不足3句，跳过比对：{'、'.join(thin)}"})
    total = stats["attributed"] + stats["unattributed"]
    # 2026-11-23：归属率过低时，"P1=0"不代表写得好，只代表没样本可判。
    # 书2 实测 52/289（18%）—— 这种低归属下任何声纹结论都不可信，必须单独标出来。
    if total >= 20 and stats["attributed"] / total < 0.30:
        issues.append({"level": "P2", "chapter": "全书",
                       "msg": (f"台词归属率仅 {stats['attributed'] / total:.0%}"
                               f"（{stats['attributed']}/{total}）—— 未归属句过多，"
                               f"本章/本书的声纹结论仅供参考，不能当作已通过的证据")})
    return {"book":book, "p0":0, "p1":sum(1 for i in issues if i["level"]=="P1"),
            "p2":sum(1 for i in issues if i["level"]=="P2"),
            "issues":issues, "pairs":pairs, "stats":stats}


def render(res):
    out = [f"=== 角色声纹辨识度 · 《{res['book']}》 ===",
           f"P1: {res['p1']}  P2: {res['p2']}  归属台词{res['stats']['attributed']}句/未归属{res['stats']['unattributed']}句",
           "--- P1 ---"]
    rows = [i for i in res["issues"] if i["level"]=="P1"]
    out.append("无" if not rows else "")
    for i in rows: out.append(f"[{i.get('chapter','')}] {i['msg']}")
    out.append("--- 两两重合明细（≤0.60视为可分）---")
    for p in res["pairs"]:
        out.append(f"[{p['chapter']}] {p['a']}/{p['b']} 重合{p['ratio']:.0%}"
                   f"｜句长{p['median_a']}/{p['median_b']}｜称呼{p['addr_jaccard']:.0%}"
                   f"｜文白{p['style_a']}/{p['style_b']}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="角色声纹辨识度检查（只读）")
    ap.add_argument("--book", default="")
    ap.add_argument("--chapter", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    book = a.book.strip()
    if not book:
        try:
            import book_context as bc
            book = bc.active_book()
        except Exception: pass
    if not book:
        print("ERROR: 未指定 --book", file=sys.stderr); return 2
    if not (LIB / book).is_dir():
        print(f"ERROR: 书库不存在 {book}", file=sys.stderr); return 2
    res = run(book, a.chapter)
    print(json.dumps(res, ensure_ascii=False, indent=1) if a.json else render(res))
    if any("CHAPTER_TEXT_MISSING" in str(i.get("msg", "")) for i in res.get("issues", [])):
        return 2                     # 缺稿 = 本查没执行，不是"通过"
    return 1 if res["p1"] else 0


if __name__ == "__main__":
    sys.exit(main())
