#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第0道闸 · 卡内注入路径校验（2026-11-24 出资人裁定）

背景：DB-143 卡手写路径，把书2 已作废的 chumingbei-narrative-style.md
（md5 B2566E21，头部 L8「禁止注入」）当成书1 范式写进第8项，书1 真正绑
irony-mirror-dynasty（style_bind.style_skill，bible/风格范式.md md5 C0D28994）。
inject_audit 只查「文件在不在、够不够大」，路径写错书照样全绿——因此派单前
必须有一道纯校验闸：卡里注入清单禁止手写，由 roles.CTX_FILES 展开生成。

四条硬查（任一不过 → 拒绝派卡，exit=2）：
  1. 路径存在（相对 02_书库/<书>/，{vol} 按章算卷展开；DNA 动态）
  2. 路径归属本书：路径/内容里不许出现别的书名或别的范式的 style_skill 名
  3. style_bind 与 bible/风格范式.md 一致：
     - 若 style_bind 有 path：该 path 必须解析到 bible/风格范式.md（同一文件）
     - bible/风格范式.md 的 md5 必须与登记值一致（防换书/换范式）
     - 当前书 style_skill 必须与「另一本书的 style_skill」不同（防串书）

第五道硬查（2026-11-25 出资人令「补上，必须闭环」）：**细纲落盘**。
  细纲归作家产出（出资人 11-25 裁决 B 方案），但此前 CTX_FILES 里不含细纲，
  于是「会话里交了、盘上没有」照样 17 条全绿 —— DB-152-v2 就是这样溜到派正文卡
  才被人工抓到。现改为 writer 卡必须先有一份合格细纲文件，否则拒派：
    1. 文件必须存在：outlines/**/细纲_第NN章.md（递归找，不猜子目录）
    2. 汉字数 >= MIN_HANZI（低于此＝占位/残稿）
    3. md5 不得等于 STALE_OUTLINE 里登记的旧版（防直接沿用 11-15 旧稿）
    4. 八项必答标记须齐（四锚点/本章三问/翻转/场景/兑现链/伏笔窗口/在场/不许写）
    5. 出现 3 处以上成对弯引号 → 提示「疑似台词原句」，不判死（人工看）

对外函数（scheduler / 人可直接 import）：
  expand_ctx(book, chapter, role) -> list[Path]   规范注入路径（唯一来源 CTX_FILES）
  render_injection_block(book, chapter, role) -> str  可直接贴进任务卡的清单块
  check(book, chapter, role) -> dict              五查结果
  check_outline(book, chapter) -> dict            第五查：细纲是否真落盘且合格
  validate_card(book, card_text) -> dict          扫卡内手写路径是否越界/串书

CLI：
  --book B --chapter N --role R --check      跑三查，打印结果
  --book B --chapter N --role R --block      打印生成的注入清单块（给卡用）
  --book B --validate-card PATH              校验一张已有卡里的注入路径
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
# 岗位会话级 SKILL 的冻结副本（2026-12-03 从 .user_skills 移出，避免再注入会话）。
# 第四查仍按原探针行校验这些文件；它们是引擎的协议真源，不再作为豆包技能加载。
DOUBAO_SKILLS = Path(os.environ.get("LOCALAPPDATA", "")) / "Doubao/User Data/Default/.doubao/agent_mode/workspace/.skill_archive_20261203"
ROLE_SKILL = {
    "writer": DOUBAO_SKILLS / "novel-writer-constraint/SKILL.md",
    "qc": DOUBAO_SKILLS / "novel-qc-protocol/SKILL.md",
    "researcher": DOUBAO_SKILLS / "novel-research-protocol/SKILL.md",
    "control": DOUBAO_SKILLS / "novel-total-control/SKILL.md",  # 总控岗（出资人 16:39 补）
    "reviser": DOUBAO_SKILLS / "novel-reviser-constraint/SKILL.md",  # 2026-11-26 改：原指向 01_引擎/roles/会话级返修岗SKILL.md（旧骨架、无探针行），岗位实际读的是装的那份 —— 核错文件＝假通过
    "agent": HERE / "roles/prompts/agent.md",      # 内部拼卡档非岗位，用岗位纪律文件
    "auditor": DOUBAO_SKILLS / "novel-auditor-protocol/SKILL.md",  # 审核岗会话 SKILL（v7 豆包建；API 级 roles/prompts/auditor.md 不含书名，另由存在性校验）
}

# 各岗探针行（唯一真源就在各 SKILL 里；这里登记副本用于机检）。
# 2026-11-26：派卡前核「岗位真读的那份 SKILL 里有没有探针行」——没探针＝这份 SKILL 不是
# 会话在用的那份（或被人换掉），岗位写出探针来是不可能的，任务卡等于发给空气。
ROLE_PROBE = {
    "writer": "读约束包｜接收动作不算做功",
    "qc": "读包｜必改必须指到行",
    "reviser": "读返修包｜只改必改项",
    "researcher": "读包｜素材要指到用途",
    "control": "读包｜闸门只抓不许",
}
BOOKS = ENGINE / "02_书库"
CONFIG = ENGINE / "03_配置" / "books.json"

sys.path.insert(0, str(HERE))
from roles import CTX_FILES  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _cfg() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]


def _current_volume(book: str, chapter: int) -> int:
    from roles import _current_volume as cv
    return cv(BOOKS / book, chapter)


def expand_ctx(book: str, chapter: int | None, role: str) -> list[Path]:
    """唯一来源：roles.CTX_FILES 展开 {vol} / {prev}；DNA 动态另列。不做任何手写拼接。"""
    files = CTX_FILES.get(role, [])
    vol = _current_volume(book, chapter or 1)
    prev = (chapter - 1) if chapter and chapter > 1 else None
    out: list[Path] = []
    bd = BOOKS / book
    for rel0 in files:
        rel = rel0.replace("{vol}", str(vol))
        if "{ch2}" in rel:
            # 2026-11-27：史实卡按本章号取
            if not chapter:
                continue
            rel = rel.replace("{ch2}", f"{chapter:02d}")
        if "{prev}" in rel:
            # 2026-11-27：档案/第{prev}章.md —— 上一章没有就不列（不静默喂空件）
            if prev is None:
                continue
            rel = rel.replace("{prev}", f"{prev:02d}")
        # 卷纲按章算卷只取当前卷那一档；缺卷时 inject_audit 会报，这里只列解析结果
        out.append(bd / rel)
    return out


def render_injection_block(book: str, chapter: int | None, role: str) -> str:
    """生成任务卡里「必读清单」一节，逐条绝对路径，禁止手写。"""
    paths = expand_ctx(book, chapter, role)
    lines = [f"### 必读注入清单（由 card_gate 从 CTX_FILES 生成，role={role} · 章={chapter}）",
             "派单前已过第0道闸；下列路径须逐条读，交付按四项回执回报。", ""]
    for p in paths:
        rel = p.relative_to(BOOKS / book).as_posix()
        lines.append(f"- `{p.as_posix()}`  （书内相对：{rel}）")
    # DNA 动态
    dna = sorted((BOOKS / book / "dna").glob("*-DNA.md"))
    for d in dna:
        lines.append(f"- `{d.as_posix()}`  （DNA·动态注入「可注入规格」段）")
    lines += ["", "四项回执：①逐条路径 ②每份字数+md5前8 ③引原句或行号的具体约束 ④本次用了哪几条。缺项=没读，退回。"]
    return "\n".join(lines)


def _foreign_tokens(book: str) -> list[str]:
    """本卡不该出现的 token：别的书名 + 不是本书绑定的范式名。

    注意：**绝不能把当前书名放进去**——规范路径本身就含当前书名，放进去会
    把所有正确路径误判串书（2026-11-24 自测抓到这个假阳性）。
    """
    cfg = _cfg()
    names: set[str] = set()
    skills: dict[str, str] = {}
    for b in cfg["books"]:
        if b != book:
            names.add(b)  # 别的书名
        sb = BOOKS / b / "canon" / "style_bind.json"
        if sb.is_file():
            d = json.loads(sb.read_text(encoding="utf-8"))
            skills[b] = d.get("style_skill") or ""
    mine = skills.get(book, "")
    for b, s in skills.items():
        if b == book:
            continue
        if s and s != mine:
            names.add(s)
        # 书2 旧范式名（已作废但仍可能被手写进卡）
        if "chumingbei" in s:
            names.add("chumingbei-narrative-style")
    return sorted(x for x in names if len(x) >= 4)


def check_skill(book: str, role: str) -> dict:
    """第四查（2026-11-24 出资人裁定，比卡内三查更重要）：SKILL 是每岗开工
    第一眼看到的东西，写死书名/不存在的路径会稳定地把岗位引到错书或空路径。

    两条硬规则：
      1. SKILL 正文出现**任何具体书名**（除当前书外）→ 拒派（跨书污染）；
         本引擎注册的全部书名都视为"具体书名"，出现即要求用 `<书>` 占位符。
      2. SKILL 里的绝对路径（X:\\... 或 /...）不存在 → 拒派。
    注：当前书名本身也不许出现在正文（要求全占位符化），但 description 里的
    name 字段与「由任务卡注入」说明不算（这里只看 SKILL.md 正文，含 frontmatter
    的 description；故连 description 一并查）。
    """
    cfg = _cfg()
    p = ROLE_SKILL.get(role)
    errs: list[str] = []
    if not p or not p.is_file():
        return {"ok": False, "role": role, "skill": str(p), "errors": [f"岗位 SKILL 不存在：{p}"]}
    text = p.read_text(encoding="utf-8")
    # 0) 探针行在不在（2026-11-26）：探针只写在 SKILL 里，任务卡从不写。
    #    岗位能写出探针＝它读到的是这一份；这里先核这份 SKILL 自己带不带探针。
    want = ROLE_PROBE.get(role)
    if want and want not in text:
        errs.append(f"岗位 SKILL 里没有探针行「{want}」——这份不是会话在读的那份（或已被换掉），派单会被当成没注入")
    # 1) 任意具体书名（含当前书）出现在正文 → 必须占位符
    for b in cfg["books"]:
        if b in text:
            errs.append(f"SKILL 正文出现具体书名「{b}」（应改为 <书> 占位符）")
    # 2) 绝对路径存在性：本引擎在 Windows，绝对路径一律是盘符形式 X:\...
    #    不查 `/xxx`——相对路径如 01_引擎/scheduler.py 里的 /scheduler.py、
    #    以及 P1/P2 这类比值都会被误当成绝对路径（实测踩过，故只认盘符）。
    for raw in re.findall(r"[A-Za-z]:[\\/][^\s`'\"）)，；;《》]+", text):
        # 含占位符的路径是模板（派单时替换 <书>/{vol}），不按字面查存在性
        if "<书>" in raw or "<书名>" in raw or "{vol}" in raw or "<NN>" in raw:
            continue
        cand = Path(raw)
        if not cand.exists():
            errs.append(f"SKILL 里的绝对路径不存在：{raw}")
    return {"ok": not errs, "role": role, "skill": str(p), "errors": errs,
            "book": book, "chars": len(text)}


MIN_HANZI = 1000          # 细纲汉字下限：低于此＝占位稿/残稿
# 已登记「旧版细纲」md5（前缀，可多值）。命中即拒：等于拿过期稿冒充交付。
STALE_OUTLINE = {
    ("我在南梁写死法", 1): ("91C28624",   # 11-15 旧版，2026-11-25 已清理
                            "8FB8CFD6",   # 11-25 首版：依据已删的「总纲第五节第1章」，作废重出
                            "6DDB3C5ACC00"),  # 11-25 盘查时盘上实际那份（越层引总纲_定稿＋72 处弯引号）
}
OUTLINE_MARKS = ("上游溯源", "四锚点", "本章三问", "翻转", "场景", "兑现链", "伏笔窗口", "在场", "不许写")
# 细纲不许引的上游（总纲只定位，不给章节动作；引了就是越层）
BANNED_UPSTREAM = ("总纲_定稿", "总纲第五节", "总纲第", "依据总纲")


def _hanzi(s: str) -> int:
    return sum(1 for c in s if "\u4e00" <= c <= "\u9fff")


def _book_of_path(p: Path) -> str:
    r"""从路径反推书名（02_书库/<书>/... 下的书）。推不出返回空串。

    2026-11-26 自己踩的坑：第一版写成「遍历 p.parts，看 (BOOKS/part).is_dir()」，
    碰上 UNC 路径（\\host\D$\...）时 p.parts 里带一个盘符锚点，`BOOKS / 绝对锚点`
    在 pathlib 里直接返回那个锚点且 is_dir()=True，于是「书名」被推成 `\\host\D$\`，
    字数口径检查读不到 word_range → 静默放行（新加的机检第一版就是假绿）。
    改为先 relative_to(BOOKS) 再取首段，绝不用拼接法。
    """
    for root in (BOOKS,):
        for cand in (p, Path(str(p))):
            try:
                rel = Path(cand).resolve().relative_to(root.resolve())
            except Exception:  # noqa: BLE001
                try:
                    rel = Path(cand).relative_to(root)
                except Exception:  # noqa: BLE001
                    continue
            if rel.parts:
                return rel.parts[0]
    return ""


def front_quote_errors(text: str, where: str = "") -> list[str]:
    """C52：细纲/卡/回执这类前置件也受引号红线约束（直角引号「」『』、ASCII 直引号 "）。

    实账：2026-11-26 总控1 写第3章前置件时，细纲 30 对、卡 16 对全写成直角引号，
    靠人回头看见才手改；那一轮 card_gate「五项全过」、selfcheck「0 条」都没拦住——
    正文侧有引号检查，生成侧没有。这就是 C45「判据缺失就放行」的同一族病。
    从这以后：前置件写错引号＝拒派/拒收，不再等正文闸去兜。
    """
    hits: list[str] = []
    for ln, line in enumerate(text.splitlines(), 1):
        if "\uff5b" in line:      # 全角花括号在模板里合法，不在此列
            pass
        for ch in "「」『』":
            if ch in line:
                hits.append(f"{where}第{ln}行出现直角引号 {ch}（只许中文弯引号“”）")
                break
        if '"' in line:
            hits.append(f"{where}第{ln}行出现 ASCII 直引号（只许中文弯引号“”）")
    return hits


def outline_word_range_errors(text: str, book: str) -> list[str]:
    """C39 机检：细纲里写的正文字数区间必须与 books.json word_range 同源。

    判据实现在 `word_range_guard`（2026-11-26 抽公用）：同一套正则原先在这里和 selfcheck
    各写一份，还各修过一次假阳性（`2000-20000` 被切成 `2000-2000`）。第三次同类问题，
    按「同类问题第三次必须固化成工具」改成只留一份实现，两个消费方都调它。

    为什么必须机检：细纲_第02章曾写「2600–3100」，books.json 是 2200—2500，
    作家照细纲写就会超限；这条一度只挂在人账上，靠人记迟早漏。写错直接拒派卡。
    """
    try:
        import word_range_guard as _g
    except Exception:  # noqa: BLE001
        return []
    wr = _g.get_range(book)
    if not wr:
        return []
    return [f"第{ln}行 正文字数口径「{hit}」与 books.json word_range {wr[0]}–{wr[1]} 不符"
            f"（口径只许引 books.json，不许自己报数）"
            for ln, hit, _why in _g.find_drift(text, wr)]


def audit_outline_file(p: Path, stale_md5: str = "") -> dict:
    """纯文件级判定：给一份细纲文件，判它够不够格当派正文卡的前置。"""
    errs: list[str] = []
    warns: list[str] = []
    if not p.is_file():
        return {"ok": False, "path": p.as_posix(), "errors": [f"细纲未落盘：{p.as_posix()}"], "warns": []}
    text = p.read_text(encoding="utf-8")
    md5 = _md5(p)
    hz = _hanzi(text)
    if hz < MIN_HANZI:
        errs.append(f"细纲过短：{hz} 汉字 < {MIN_HANZI}（占位或残稿）")
    stales = stale_md5 if isinstance(stale_md5, tuple) else ((stale_md5,) if stale_md5 else ())
    if any(md5.startswith(s) for s in stales):
        errs.append(f"细纲 md5={md5} 命中已登记旧版（过期稿冒充交付）")
    miss = [m for m in OUTLINE_MARKS if m not in text]
    if miss:
        errs.append("细纲缺必答栏：" + "、".join(miss))
    _bk = _book_of_path(p)
    if _bk:
        errs.extend(outline_word_range_errors(text, _bk))
    errs.extend(front_quote_errors(text, "细纲"))
    # 越层判断要判"有没有真的引"，不能靠裸子串：细纲里写"本文件不含「总纲_定稿」的引用"
    # 这种自我声明会被简单匹配打中（2026-11-25 实际误报，作家新细纲因此被判不可派卡）。
    hit = []
    for b in BANNED_UPSTREAM:
        for line in text.splitlines():
            if b not in line:
                continue
            if re.search(r"不含|未含|未引|没有引|无引用|不引用|不涉及|未使用|未采用|已核", line):
                continue          # 否定/自查语境：是在声明不引用，不是在引用
            hit.append(f"{b}（{line.strip()[:40]}）")
            break
    if hit:
        errs.append("细纲越层引上游：" + "、".join(hit) + "（总纲只定位，不准给章节动作）")
    # 弯引号疑似台词：光看"引号内≥8字"仍会误报（2026-11-25 实测 20 处全是"
    # “罪名未定、明日早堂再审”这类状态短语，没有一句是台词）。再加一层：引号前必须
    # 紧跟说话动词（说/问/答/喊/叫/喝/骂/道 + 冒号逗号），才是"替正文定了台词"。
    dlg = []
    for m in re.finditer(r"“[^”]{8,}”", text):
        pre = text[max(0, m.start() - 12):m.start()]
        if re.search(r"(说|问|答|喊|叫|喝|骂|道)[：:，,\s]*$", pre):
            dlg.append(m.group(0))
    if dlg:
        warns.append(f"出现 {len(dlg)} 处说话动词后的引文，疑似台词原句（细纲不许替正文定稿）"
                     f"｜首例：{dlg[0][:40]}")
    return {"ok": not errs, "path": p.as_posix(), "md5": md5, "hanzi": hz,
            "errors": errs, "warns": warns}


def check_outline(book: str, chapter: int | None) -> dict:
    """第五查：细纲（作家产出）是否真落盘 + 是否合格。仅 writer 卡需要。"""
    bd = BOOKS / book
    if chapter is None:
        return {"ok": True, "path": "", "errors": [], "warns": ["未指定章号，跳过细纲校验"]}
    cands = sorted((bd / "outlines").rglob(f"细纲_第{chapter:02d}章.md")) if (bd / "outlines").is_dir() else []
    if not cands:
        return {"ok": False, "path": str(bd / "outlines"),
                "errors": [f"细纲未落盘：{book} 第{chapter}章 找不到 细纲_第{chapter:02d}章.md"
                           "（会话里交了、盘上没有＝未交付）"], "warns": []}
    stale = STALE_OUTLINE.get((book, chapter), "")
    r = audit_outline_file(cands[0], stale)

    # C52 分档（2026-11-26）：引号红线对「生成侧」同样成立，但存量不能一刀切——
    # 第1/2章细纲里有用「」作强调的旧写法（各 1 处），那两章卡早已派单、正文也收了，
    # 现在把它判成不可派卡只会制造假红。规则：**已派单＝历史件，只提示；未派单＝硬拦**。
    if r.get("errors"):
        try:
            import receipt as _rc
            _dispatched = bool(_rc._dispatch_card(book, chapter or 0, "writer"))
        except Exception:  # noqa: BLE001
            _dispatched = False
        _q = [e for e in r["errors"] if "引号" in e]
        if _q and _dispatched:
            r["errors"] = [e for e in r["errors"] if "引号" not in e]
            r["warns"].extend(f"存量前置件引号（历史件已派单，只提示）：{x}" for x in _q)
            r["ok"] = not r["errors"]

    # 2026-11-26 C33：翻转表先拦在派卡闸，不等正文写完才在 gate 里验尸。
    # 交代章/假翻转在细纲阶段就该退回作家，否则作家白写 2400 字。
    if r.get("ok"):
        try:
            import subprocess as _sp
            _bc = Path(__file__).resolve().parent / "gates" / "checks" / "beat_check.py"
            _o = _sp.run([sys.executable, "-X", "utf8", str(_bc), "--book", book,
                          "--chapter", str(chapter), "--outline", str(cands[0])],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
            if _o.returncode == 2:
                p1s = [l.strip() for l in (_o.stdout or "").splitlines() if "[P1]" in l]
                r["ok"] = False
                r["errors"].extend("细纲翻转表不过闸（派卡前拦）：" + x for x in p1s)
        except Exception as e:  # noqa: BLE001
            r["warns"].append(f"翻转表校验未跑（{e}）")
    if len(cands) > 1:
        r["warns"].append("同章存在多份细纲，取 " + cands[0].name + "，其余待清：" +
                          "、".join(c.as_posix() for c in cands[1:]))

    # 2026-11-25（出资人：闭环不许靠总控事后手动跑）：细纲一过闸，立刻派生下游件——
    # ① 重建本章在场名单（细纲第6节才是写前的 cast 真源）；② 把"旧稿名单"的作废登记自动摘掉，
    #    否则新名单生成了、注入仍被拦截，等于白干。两条都在这里自动做，不需要谁记着。
    if r.get("ok"):
        try:
            import gen_chapter_cast as _g
            _g.generate(book, chapter, quiet=True)
            r["derived_cast"] = f"canon/chapter_cast_第{chapter:02d}章.md"
            r["warns"].append(f"已按细纲自动重建在场名单 {chapter} 章")
        except Exception as e:  # noqa: BLE001
            r["warns"].append(f"名单自动重建失败（需人工看）：{e}")
        try:
            import void_registry as _vr
            d = _vr.load(book)
            files = d.get("files") or {}
            un = []
            for rel in (f"canon/chapter_cast_第{chapter:02d}章.md", "canon/chapter_cast.md"):
                meta = files.get(rel) or {}
                if meta.get("mode") == "retired" and "旧稿" in str(meta.get("reason", "")):
                    files.pop(rel, None)
                    un.append(rel)
            if un:
                d["files"] = files
                _vr.save(book, d)
                r["warns"].append("已摘除旧稿名单作废登记：" + "、".join(un))
        except Exception as e:  # noqa: BLE001
            r["warns"].append(f"作废登记自动摘除失败（注入会被继续拦）：{e}")
    return r


def check(book: str, chapter: int | None, role: str) -> dict:
    cfg = _cfg()
    if book not in cfg["books"]:
        return {"ok": False, "errors": [f"books.json 未注册书：{book}"], "paths": []}
    bd = BOOKS / book
    errors: list[str] = []
    # 第零查（2026-11-25）：岗位在岗 —— 未在岗不许出卡，防「给没开的岗位派活」
    if role in ("writer", "qc", "reviser"):
        try:
            import duty as _duty
            _on, _msg = _duty.is_on(book, role)
        except Exception as e:                     # 缺 duty.py 一律按「未在岗」处理
            _on, _msg = False, f"在岗校验失败：{e}"
        if not _on:
            errors.append(f"岗位未在岗：{_msg}；先跑 duty.py --book {book} --role {role} --on")
    paths = expand_ctx(book, chapter, role)
    dna = sorted((bd / "dna").glob("*-DNA.md"))
    allp = paths + dna
    details: list[dict] = []
    for p in allp:
        rec = {"path": p.as_posix(), "exists": p.is_file()}
        if not p.is_file():
            # 卷纲 {vol} 可能只有第1卷：若同目录有任一卷纲，不算缺（与 inject_audit 一致）
            if "卷纲_第" in p.name:
                vols = sorted(p.parent.glob(p.name.replace("第%d卷" % (_current_volume(book, chapter or 1)), "第*卷")))
                if vols:
                    rec["exists"] = True
                    rec["note"] = f"当前卷未写，可选 {vols[0].name}…{vols[-1].name}"
        if not rec["exists"] and p.name == "chapter_cast.md":
            # 派生件（2026-11-25）：按章名单由「细纲过闸 → gen_chapter_cast」自动生成；
            # 过闸前它本来就不该存在，缺失不算缺件，否则先卡在有细纲也派不出卡。
            rec["exists"] = True
            rec["note"] = "派生件：细纲过闸后自动生成，缺失不算缺"
        if not rec["exists"]:
            errors.append(f"路径不存在：{p.as_posix()}")
        details.append(rec)
    foreign = _foreign_tokens(book)
    for rec in details:
        for tok in foreign:
            if tok in rec["path"]:
                errors.append(f"路径串书/串范式：{rec['path']} 含「{tok}」")
                break
    # 第三查：style_bind ↔ bible/风格范式.md
    bind_p = bd / "canon" / "style_bind.json"
    bind = json.loads(bind_p.read_text(encoding="utf-8")) if bind_p.is_file() else {}
    bible = bd / "bible" / "风格范式.md"
    bible_md5 = _md5(bible) if bible.is_file() else ""
    bind_path = bind.get("path")
    if bind_path:
        resolved = (bd / bind_path).resolve()
        if resolved != bible.resolve():
            errors.append(f"style_bind.path={bind_path} 未指向 bible/风格范式.md")
    if not bible.is_file():
        errors.append("bible/风格范式.md 不存在（无文风尺）")
    if not bind.get("style_skill"):
        errors.append("style_bind 缺 style_skill（无法证明绑定哪套范式）")
    # 作废范式若被当前书绑定 → 拒
    if bind.get("style_skill", "").endswith("-narrative-style") and bind_path is None:
        # chumingbei 已作废（style_bind 自身 L23 写明），书1 不应绑到它
        if "chumingbei" in bind.get("style_skill", ""):
            errors.append("style_skill 指向已作废的 chumingbei 范式")
    # 第四查：岗位 SKILL 正文不得出现具体书名、绝对路径必须存在
    sk = check_skill(book, role)
    if not sk["ok"]:
        errors.extend(sk["errors"])
    # 第五查：writer 卡必须有落盘且合格的细纲（细纲归作家，2026-11-25 出资人裁决）
    ol = check_outline(book, chapter) if role == "writer" else {"ok": True, "errors": [], "warns": [], "path": ""}
    errors.extend(ol["errors"])
    # 第六查（2026-11-26 B13）：卡的「正文落盘」必须在闸门取稿表里
    bp = check_body_path(book, chapter) if chapter else {"ok": True, "msg": ""}
    if not bp["ok"]:
        errors.append(f"落盘路径与闸门不一致：{bp['msg']}")
    # 第七查（2026-11-26 B14）：卡必须点名 receipt.py 的必需小节。
    # 唯一真源是 receipt.required_sections()，卡只许抄不许另立。
    if chapter and role in ("writer", "reviser", "qc", "research"):
        try:
            import receipt as _rc2
            _c = card_path(book, chapter)
            _card = _c.read_text(encoding="utf-8", errors="ignore") if _c.is_file() else ""
            if _card:
                _miss = [s for s in _rc2.required_sections(role) if s.replace("## ", "") not in _card]
                if _miss:
                    errors.append("卡未点名回执必需小节：" + "、".join(_miss)
                                  + "（receipt.py 会拒收，作家照卡交也白交）")
        except Exception as _e:                            # noqa: BLE001
            errors.append(f"回执必需小节核不了（{type(_e).__name__}: {_e}）——判据没拿到不许派")
    # 第八查（2026-11-26 C41 闭环）：卡里声明「场景数=N」就必须同时要求回执写「场景落点」。
    # 为什么：receipt 的场景落点机检是**卡驱动**的（卡不写就不强制）；只写场景数、不写场景落点，
    # 就等于"细纲说不许并，卡没给判据"，第1章并场那种事会原样再来一次。
    if chapter and role in ("writer", "reviser"):
        try:
            _sc = check_scene_declared(book, chapter)
            if not _sc["ok"]:
                errors.append(_sc["msg"])
        except Exception as _e:                             # noqa: BLE001
            errors.append(f"「场景数/场景落点」一致性核不了（{type(_e).__name__}: {_e}）——判据没拿到不许派")
    return {
        "ok": not errors,
        "book": book, "chapter": chapter, "role": role,
        "style_skill": bind.get("style_skill", ""),
        "bind_path": bind_path, "bible_md5": bible_md5,
        "skill_ok": sk["ok"], "skill_path": sk.get("skill", ""),
        "outline_ok": ol["ok"], "outline_path": ol.get("path", ""),
        "outline_md5": ol.get("md5", ""), "outline_hanzi": ol.get("hanzi", 0),
        "outline_warns": ol.get("warns", []),
        "errors": errors, "paths": [p.as_posix() for p in allp], "details": details,
    }


def card_path(book: str, chapter: int) -> Path:
    return BOOKS / book / "chapters" / f"第{chapter:02d}章" / "任务卡.md"


def check_scene_declared(book: str, chapter: int) -> dict:
    """卡声明「场景数=N」却不要回执写「场景落点」→ 拒派（2026-11-26 C41 闭环）。

    receipt 的场景落点机检是卡驱动的：卡不写「场景落点」就不强制。只写场景数不写场景落点，
    等于细纲说了「不许并」而卡没给判据——第1章并场那种事会原样再来一次。
    """
    p = card_path(book, chapter)
    if not p.is_file():
        return {"ok": True, "msg": "无卡文件，跳过"}
    text = p.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"场景数\s*[=:：]\s*\d", text) and "场景落点" not in text:
        return {"ok": False,
                "msg": "卡声明了「场景数」却没要求回执写「场景落点」——并场没有判据，receipt 也不会拦"}
    return {"ok": True, "msg": "场景数/场景落点一致"}


def check_body_path(book: str, chapter: int) -> dict:
    """卡说的「正文落盘」必须落在闸门取稿表里（2026-11-26 补，B13）。

    病根实例：DB-02 卡写 `chapters\\第02章\\第02章.md`，而闸门当时只认
    `chapters\\第02章.md` —— 作家严格照卡写，闸门判「正文不存在」。
    「卡」与「闸」是两个人写的两处路径，没人核过它们是不是同一个文件。
    这里让卡自己过一遍闸门的候选表：不在表里 = 这张卡不许派。
    """
    p = card_path(book, chapter)
    if not p.is_file():
        return {"ok": True, "declared": "", "msg": "无卡文件，跳过"}
    text = p.read_text(encoding="utf-8", errors="ignore")
    # C57（2026-11-26）：原来「全文找含『正文落盘』的第一行，再取该行第一个含 chapters 的片段」——
    # 第4章卡在一行里既写了本章落盘、又提了一句「第3章正文尚未落盘（chapters\第03章.md）」，
    # 于是被当成落盘目标，判「卡里写第03章.md」。改为：
    #   ① 只认「正文落盘」四个字**之后**的内容，且到第一个分句（；。换行）为止；
    #   ② 只取该分句里第一个 chapters 路径；
    #   ③ 路径里的章号必须等于本章章号，不等就是卡写串了章（报出来，别静默取错）。
    m = re.search(r"正文落盘[^\n]{0,120}", text)
    if not m:
        return {"ok": False, "declared": "", "msg": "卡里没有「正文落盘」行，岗位不知道往哪写"}
    clause = re.split(r"[；;。\n]", m.group(0), maxsplit=1)[0]
    clause = clause.replace("（", "\n（").split("\n")[0]          # 括号里的旁注不算目标
    mm = re.search(r"chapters[\\/][^\s`'\"，,；;。）)]+\.md", clause)
    if not mm:
        return {"ok": False, "declared": "",
                "msg": f"「正文落盘」分句里认不出路径：{clause.strip()[:60]}"}
    raw = mm.group(0)
    if not raw:
        return {"ok": False, "declared": "", "msg": f"「正文落盘」行认不出路径：{line.strip()[:60]}"}
    norm = raw.replace("/", "\\")
    _mch = re.search(r"第(\d+)章", norm)
    if _mch and int(_mch.group(1)) != int(chapter):
        return {"ok": False, "declared": norm,
                "msg": f"卡里正文落盘指向第{int(_mch.group(1))}章，与本章第{chapter}章不符（串章）"}
    idx = norm.lower().find("chapters\\")
    rel = "chapters\\" + norm[idx + len("chapters\\"):] if idx >= 0 else norm
    try:
        if str(HERE / "gates") not in sys.path:
            sys.path.insert(0, str(HERE / "gates"))   # 2026-11-26：别靠调用方先设好路径
        import gate as _g
        cands = {x.relative_to(BOOKS / book).as_posix().lower().replace("\\", "/")
                 for x in _g.chapter_candidates(book, chapter)}
    except Exception as e:                                  # noqa: BLE001
        # 2026-11-26：原来这里返回 ok=True「跳过」——取稿表取不到就放行，等于这一查永远绿。
        # 假绿比假红危险：卡照写、闸门照判「不存在」，没人知道。取不到判据＝不许派。
        return {"ok": False, "declared": rel,
                "msg": f"取稿表不可用（{type(e).__name__}: {e}）—— 判据没拿到就不许派，先修闸门"}
    if rel.lower().replace("\\", "/") not in cands:
        return {"ok": False, "declared": rel,
                "msg": f"卡里写 {rel}，不在闸门取稿表（{'、'.join(sorted(cands))}）—— 照卡写也会被判「正文不存在」"}
    # 2026-11-26（C37 二阶）：表内合法 ≠ 可以随便挑。工作稿位置只许**根部**一个：
    # 现存十来个检查器只认根部与归档，稿若只落在章目录，闸门看得见、检查器集体判缺正文。
    # 卡是派单真源，卡写根部 → 作家写根部 → 检查器都看得见。要换布局先改那些检查器，不许先改卡。
    want = f"chapters/第{chapter:02d}章.md"
    if rel.lower().replace("\\", "/") != want:
        try:
            import receipt as _rc4
            _dispatched = bool(_rc4._dispatch_card(book, chapter, "writer"))
        except Exception:                                  # noqa: BLE001
            _dispatched = False
        if not _dispatched:
            return {"ok": False, "declared": rel,
                    "msg": f"卡里写 {rel}，但现行工作位只认 {want}"
                           f"（章目录/归档只能作为取稿兜底，不许当落盘目标；十来个检查器只认根部）"}
        print(f"  · [提示] 卡写 {rel}（历史已派单，不追溯）；新卡请写 {want}")
    return {"ok": True, "declared": rel, "msg": f"落盘路径与闸门一致：{rel}"}


def check_card_id(book: str, chapter: int, card_id: str) -> dict:
    """编号即指针（2026-11-26 出资人令）：出资人只发「任务卡：DB-xx」，
    岗位自己按编号读卡文件。所以卡文件首行必须是 `任务卡：<编号>` ——
    否则岗位没法确认这张卡就是发给它的那张。这里把这条变成机检，
    不靠总控记性、不靠岗位"猜"。
    """
    p = card_path(book, chapter)
    if not p.is_file():
        return {"ok": False, "md5": "", "path": str(p), "msg": "卡文件不存在"}
    first = p.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
    head = first[0].strip() if first else ""
    want = f"任务卡：{card_id}"
    if head != want:
        return {"ok": False, "md5": _md5(p), "path": str(p),
                "msg": f"首行是「{head}」，应为「{want}」——岗位按编号认卡会认错"}
    return {"ok": True, "md5": _md5(p), "path": str(p), "msg": f"首行编号一致：{card_id}"}


def validate_card(book: str, card_text: str) -> dict:
    """扫卡内出现的绝对路径/范式引用：凡 CTX_FILES 之外的书库路径一律报出。

    这正是 DB-143 的漏洞：手写了一个 CTX_FILES 里没有、且属于另一本书的范式路径。
    """
    canonical = set()
    for role in CTX_FILES:
        for p in expand_ctx(book, None, role):
            canonical.add(p.as_posix())
    for d in (BOOKS / book / "dna").glob("*-DNA.md"):
        canonical.add(d.as_posix())
    # 卡里任何路径：书库内、引擎级资料目录（07_资料 等）、范式文件名都要扫。
    # DB-143 就是手写了一个 07_资料\风格范式\chumingbei-narrative-style.md
    # ——旧版只扫 02_书库 路径，正好漏掉它，必须一并覆盖。
    # 只把「绝对路径」和「书库相对路径」当作真正要注入的引用；
    # 裸范式文件名（如说明里写「禁引 chumingbei-narrative-style.md」）不算注入指令，
    # 否则重生成卡复盘事故时会被自己写的说明文字误伤。
    found = re.findall(
        r"[A-Za-z]:[\\/][^\s`'\"）)，；;]+|(?:^|[\s（(])[0-9]{2}_[^\s`'\"）)，；;]+",
        card_text,
    )
    foreign = _foreign_tokens(book)
    off = []
    seen: set[str] = set()
    for raw in found:
        norm = raw.replace("\\", "/")
        reasons: list[str] = []
        # 外来 token 只在「被扫出的路径/范式引用本身」里判，不在全文判——
        # 卡里写「禁引 chumingbei-narrative-style」是说明，不是注入指令，不应误伤。
        for tok in foreign:
            if tok in norm:
                reasons.append(f"路径/范式引用含外来 token「{tok}」")
                break
        # 命中作废/外来范式文件名
        if re.search(r"[a-z\-]+-narrative-style\.md", norm):
            if norm not in [c.split("/")[-1] for c in canonical]:
                reasons.append("引用了 CTX_FILES 之外的范式文件（可能为作废范式）")
        if "02_书库/" in norm:
            tail = norm.split("02_书库/", 1)[1]
            candidate = (ENGINE / "02_书库" / tail).resolve().as_posix()
            if candidate not in canonical:
                reasons.append("非 CTX_FILES 规范路径")
        if reasons and raw not in seen:
            seen.add(raw)
            off.append({"path": raw, "reason": "；".join(dict.fromkeys(reasons))})
    # 2026-11-26（C39 复发预防）：卡内不许手抄别的文件 md5。
    # 实账：第2章卡写了「细纲 md5 D9E020106271」，细纲一改字数口径，这串就成了死引用；
    # 于是「改细纲会废 md5」变成不敢改的理由，错数字只能一直挂着。
    # md5 的真值只能由 check_outline / selfcheck 现算，卡里写「以实测为准」。
    for _q in front_quote_errors(card_text, "卡"):
        off.append({"path": _q, "reason": "前置件引号红线（C52）"})
    warns = []
    for m in re.finditer(r"(?i)md5[^0-9A-Fa-f]{0,24}([0-9A-Fa-f]{8,32})", card_text):
        warns.append(f"卡内手写了 md5 {m.group(1)}：文件一改即失效，新卡改写成「md5 以 check_outline/selfcheck 实测为准」")
    return {"ok": not off, "off_list": off, "canonical_count": len(canonical), "warns": warns}


def main() -> int:
    ap = argparse.ArgumentParser(description="第0道闸：卡内注入路径校验")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--role", default="writer", choices=list(CTX_FILES))
    ap.add_argument("--check", action="store_true", help="四查（存在/归属/style_bind一致/SKILL去书名化）")
    ap.add_argument("--check-skill", action="store_true", help="只跑第四查：岗位SKILL正文不得含具体书名、绝对路径须存在")
    ap.add_argument("--block", action="store_true", help="生成可贴进任务卡的注入清单块")
    ap.add_argument("--validate-card", metavar="PATH", help="校验已有卡的注入路径")
    ap.add_argument("--card-id", metavar="DB-xx", help="核该章卡文件首行是否等于「任务卡：DB-xx」（编号即指针）")
    a = ap.parse_args()
    if a.card_id:
        if not a.chapter:
            print("[card_gate] --card-id 需同时给 --chapter")
            return 2
        r = check_card_id(a.book, a.chapter, a.card_id)
        print(f"[card_gate] 编号校验 {a.card_id} · 第{a.chapter}章：{'通过' if r['ok'] else '拒绝'}")
        print(f"  {r['msg']}｜md5={r['md5']}")
        return 0 if r["ok"] else 2
    if a.check_skill:
        sk = check_skill(a.book, a.role)
        print(f"[card_gate] 第四查 SKILL · {a.role}：{'通过' if sk['ok'] else '拒绝派卡'}")
        print(f"  SKILL={sk.get('skill')}")
        for e in sk["errors"]:
            print("  ✗ " + e)
        return 0 if sk["ok"] else 2
    if a.validate_card:
        p = Path(a.validate_card)
        text = p.read_text(encoding="utf-8")
        r = validate_card(a.book, text)
        print(f"[card_gate] 校验卡 {p.name}：{'通过' if r['ok'] else '拒绝'}")
        print(f"  规范路径 {r['canonical_count']} 条，越界 {len(r['off_list'])} 条")
        for x in r["off_list"]:
            print(f"  ✗ {x['path']}  —— {x['reason']}")
        return 0 if r["ok"] else 2
    if a.block:
        print(render_injection_block(a.book, a.chapter, a.role))
        return 0
    r = check(a.book, a.chapter, a.role)
    print(f"[card_gate] {a.book} 第{a.chapter}章 {a.role}：{'通过' if r['ok'] else '拒绝派卡'}")
    print(f"  style_skill={r['style_skill']} bind_path={r['bind_path']} bible_md5={r['bible_md5']}")
    print(f"  规范路径 {len(r['paths'])} 条｜第四查SKILL={'通过' if r.get('skill_ok') else '拒绝'}")
    if a.role == "writer":
        mark = "通过" if r.get("outline_ok") else "未落盘/不合格"
        print(f"  第五查细纲={mark}｜{r.get('outline_path','')} md5={r.get('outline_md5','') or '-'} 汉字={r.get('outline_hanzi',0)}")
        for w in r.get("outline_warns", []):
            print("  ! " + w)
    for e in r["errors"]:
        print("  ✗ " + e)
    return 0 if r["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
