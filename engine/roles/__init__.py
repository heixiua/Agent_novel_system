#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/roles/__init__.py —— 岗位函数（无状态）。

设计：role = 一段 system prompt（通用纪律）+ 书数据（canon/outlines/正面样本）+ 本轮任务。
      不含会话、不含记忆状态；每次调用从文件重读，崩了也能恢复。
      豆包 5 个 skill 的通用结构抽到这里；书专属内容（口径/角色/范式）由传入的 book_ctx 提供。

岗位：writer(0.8) / qc(0.2) / researcher(0.3) / control(0.2)
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
PROMPTS = HERE / "prompts"

# 各岗位 system prompt 片段文件（通用纪律，不含书内容）
PROMPT_FILES = {
    "writer": "writer.md",
    "qc": "qc.md",
    "researcher": "researcher.md",
    "control": "control.md",
    "agent": "agent.md",  # 内部拼卡档，非岗位，不对应会话：爽点/钩子由代码自动定，人不坐这个席
    "reviser": "reviser.md",  # 返修岗：按反馈改稿，风格锁死
    "auditor": "auditor.md",  # 审核岗：只复核交付真伪/账目/有没有绕规矩，不判作品（与 qc 分工写死）
}


def load_system(role: str) -> str:
    """读岗位通用纪律（模板文件）。"""
    p = PROMPTS / PROMPT_FILES.get(role, "control.md")
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def _current_volume(book_dir: Path, chapter: int | None) -> int:
    """按章号算第几卷（books.json 的 chapters_per_volume；缺省当第1卷）。

    2026-11-24 修（审核 C-03）：六卷只写了第1卷卷纲，且卷纲从未注入任何岗位——
    等于写了没人看，长线走向没人对。现在按章算卷，注入 {vol} 占位。
    """
    if not chapter:
        return 1
    try:
        import json as _json
        cfg_p = book_dir.parents[1] / "03_配置" / "books.json"
        cfg = _json.loads(cfg_p.read_text(encoding="utf-8"))
        n = int((cfg.get("books") or {}).get(book_dir.name, {}).get("chapters_per_volume") or 0)
    except Exception:
        n = 0
    return max(1, (chapter - 1) // n + 1) if n else 1


def _fallback_versioned(book_dir: Path, rel: str) -> Path | None:
    """canon/xxx_v3.md 在本书不存在时，退回同族里版本号最高的 xxx_v*.md，再退回无版本号 xxx.md。

    2026-11-24：多书命名不统一（书1 有 人物声音硬约束_v3.md，书2 只有无版本号版），
    CTX_FILES 是书无关的，不能让某一本书因此静默缺件。
    """
    m = re.match(r"^(.*?)_v(\d+)(\.[A-Za-z0-9]+)$", rel)
    if not m:
        return None
    base, ext = m.group(1), m.group(3)
    cands = [p for p in book_dir.glob(f"{base}_v*{ext}")
             if re.search(r"_v\d+\.[A-Za-z0-9]+$", p.name)]
    if cands:
        cands.sort(key=lambda p: int(re.search(r"_v(\d+)\.", p.name).group(1)))
        return cands[-1]
    plain = book_dir / f"{base}{ext}"
    return plain if plain.is_file() else None


def _dna_injectable(text: str, mode: str = "full") -> str:
    """从一份 DNA 蒸馏文件抽出可注入 AI 的部分。

    2026-11-24 修（豆包/dsh 双向核对确认的真 bug）：原来只取「可注入规格」
    之后那一段（约 2.6KB），前面十几 KB 的逐条原文例证全被丢掉——
    作家只拿到"要文白夹击"的规则，拿不到"文白夹击长什么样"的例句。
    规则保证不犯错，例句才保证"像"。现在：规格清单全文 + 正文原文语感例证池。

    2026-11-25 沙盘第3条修复（按需检索）：真实作家"写时才翻，不写时不记"。
    mode="write"（写作默认）只给直接用于落笔的五节——语言/结构/爽点/人物/规格；
    "〇量化基线"和"四考据"是需要核对时才翻的，写作时不注入，省 token 也避免背诵感。
    mode="full"（默认，向后兼容需要完整核对的调用）仍给全部七节。
    """
    sections = re.split(r"(?m)^## ", text)
    if mode == "write":
        keep_titles = ("一、语言DNA", "二、结构DNA", "三、爽点",
                       "五、人物刻画", "六、可注入")
        header = "【对标DNA·写作节（语言/结构/爽点/人物/规格；原句均附行号，照其句式语域写，勿复制情节。量化基线/考据按需另查 dna/ 原文）】\n"
    else:
        keep_titles = ("〇", "一、语言DNA", "二、结构DNA", "三、爽点", "四、考据",
                       "五、人物刻画", "六、可注入")
        header = "【对标DNA全本蒸馏·核心节（量化基线/语言/结构/爽点/考据/人物/规格；原句均附行号，照其句式语域写，勿复制情节）】\n"
    kept: list[str] = []
    for s in sections:
        title = s.splitlines()[0] if s.strip() else ""
        if any(title.startswith(k) for k in keep_titles):
            kept.append(s.strip())
    if kept:
        return header + "\n\n".join(kept)
    # 兜底：老格式（无二级标题分节）仍用旧逻辑
    m = re.search(r"可注入[\s\S]{0,12}?规格清单|可注入.{0,4}规格", text)
    spec = text[m.start():].strip() if m else ""
    body = text[: m.start()] if m else text
    norm = (body.replace("\u201c", '"').replace("\u201d", '"')
                .replace("\u300c", '"').replace("\u300d", '"'))
    quotes = re.findall(r'"([^"\n]{8,90})"', norm)
    seen: set[str] = set()
    samples: list[str] = []
    for q in quotes:
        q = q.strip()
        if q in seen or not re.search(r"[\u4e00-\u9fff]", q):
            continue
        seen.add(q)
        samples.append(q)
        if len(samples) >= 24:
            break
    parts = ([spec] if spec else []) + (
        ["【原文语感例证】\n" + "\n".join(f"- {s}" for s in samples)] if samples else [])
    return "\n\n".join(parts) if parts else text[-5000:]


def _trim_foreshadow(text: str, chapter: int) -> str:
    """按章裁剪伏笔真源：只给本章窗口内该埋/该加重的条目。

    2026-11-25：原来 20 条全量注入（7.4K 字符），但写第 1 章只需要 FS-001。
    全量注入会让作家把还没到的伏笔提前埋掉，也白烧上下文。
    窗口 = [ch-2, ch+10]（埋设章或回收章落在其中）。其余条只报数量，不报内容。
    """
    try:
        d = json.loads(text)
        items = d.get("items") or []
    except Exception:
        return text
    lo, hi = chapter, chapter + 8          # 本章该埋的 + 近 8 章该加重的；更远的不许提前埋
    keep, rest = [], 0
    for it in items:
        pc = it.get("planted_chapter")
        rc = it.get("planned_recover_chapter")
        hit = (isinstance(pc, int) and pc == chapter) or (isinstance(rc, int) and lo <= rc <= hi)
        if hit:
            keep.append(it)
        else:
            rest += 1
    head = {"book_id": d.get("book_id"),
            "_note": f"按第{chapter}章窗口裁剪：本章该埋的＋{lo}-{hi} 章该加重的共 {len(keep)} 条在此，"
                     f"其余 {rest} 条留在盘上未注入（未到窗口不许提前埋）。",
            "items": keep}
    return json.dumps(head, ensure_ascii=False, indent=1)


def _dna_spec_only(text: str) -> str:
    """次对标只取「六、可注入规格」一节：防两份 DNA 对冲着往两个语感写。"""
    m = re.search(r"(?m)^##\s*六[、.．]?\s*可注入", text)
    if not m:
        return text[-3500:]
    seg = text[m.start():]
    tail = re.search(r"(?m)^##\s", seg[5:])
    if tail:
        seg = seg[:tail.start() + 5]
    return "【对标DNA·次对标仅规格（只取句法/节奏/钩子规格；语感以主对标为准）】\n" + seg.strip()


def _primary_dna(book_dir: Path) -> str:
    """主对标由 canon/style_bind.json 的 primary_dna 指定；缺省空 = 全部按写作节注入。"""
    p = book_dir / "canon" / "style_bind.json"
    try:
        return str(json.loads(p.read_text(encoding="utf-8")).get("primary_dna") or "")
    except Exception:
        return ""


def _void_mode(book: str, rel: str) -> str | None:
    """查作废登记：返回 paused/cleared/retired 或 None。"""
    try:
        import void_registry as _vr
        return _vr.file_mode(book, rel)
    except Exception:
        return None


def _trim_characters(book_dir: Path, text: str, chapter: int) -> tuple[str, bool]:
    """按本章在场名单裁剪 characters.json（2026-11-24 注入减负）。

    作家/质检只需要"这一章会出现的人 + 主角/核心"的完整设定；
    储备角色（未出场且 tier 低）占篇幅又干扰。裁剪只删条目，不动任何字段，
    并在块首写明"已裁剪/完整版在盘上"，避免 AI 以为人物只有这几个。
    读不到 cast 或 JSON 结构异常时原样返回（保守，宁可不省也不丢人）。
    """
    try:
        import json as _json
        data = _json.loads(text)
        chars = data.get("characters") if isinstance(data, dict) else None
        if not isinstance(chars, list):
            return text, False
        # 本章在场名单
        names: set[str] = set()
        cast_p = book_dir / "canon" / f"chapter_cast_第{chapter:02d}章.md"
        # 2026-11-25：该章名单若已登记作废（旧稿产物），不许再拿它裁人物——
        # 否则旧名单会把"裴县令/吴掌柜/皂隶"这些人硬留进第 1 章注入。
        if _void_mode(book_dir.name, f"canon/chapter_cast_第{chapter:02d}章.md"):
            cast_p = None
        if cast_p is not None and cast_p.is_file():
            for line in cast_p.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\s*[-*]?\s*([\u4e00-\u9fff]{2,6})(?:\s*[（(])", line)
                if m:
                    names.add(m.group(1))
        # 主角/核心：tier=A 或 chapter<=debut 或明确标记核心
        keep = []
        for c in chars:
            cid = str(c.get("id") or c.get("name") or "")
            tier = str(c.get("tier", "")).upper()
            debut = c.get("debut")
            try:
                debut_n = int(debut) if debut is not None else 9999
            except Exception:
                debut_n = 9999
            if cid in names or tier == "A" or debut_n <= chapter:
                keep.append(c)
        if len(keep) >= len(chars) or not keep:
            return text, False
        data2 = dict(data)
        data2["characters"] = keep
        head = (f"【characters.json 已按第{chapter}章裁剪：{len(keep)}/{len(chars)}人"
                f"（在场名单+主角+已登场核心）；完整版见 canon/characters.json，"
                f"如需其他角色请回读原文件】\n")
        return head + _json.dumps(data2, ensure_ascii=False, indent=1), True
    except Exception:
        return text, False


def _trim_outline(text: str, chapter: int) -> tuple[str, bool]:
    """总纲按章裁剪：保留卖点/冲突引擎/主角弧/六卷表，裁掉长篇分卷细纲。

    总纲前几节是全书通用骨架（必须留），后面常有按章/按细纲展开的长段——
    那些在 outlines/细纲_第NN章.md 与卷纲里已有，作家岗重复读纯属浪费。
    以二级标题为边界：保留到"章法/细纲/分章"类标题之前。
    """
    lines = text.splitlines()
    cut = len(lines)
    stop_kw = ("细纲", "分章", "章节细目", "逐章", "每章梗概")
    for i, ln in enumerate(lines):
        if ln.startswith("## ") and any(k in ln for k in stop_kw):
            cut = i
            break
    if cut >= len(lines):
        return text, False
    kept = "\n".join(lines[:cut]).rstrip()
    head = ("【总纲已裁剪：保留全书骨架（卖点/冲突引擎/主角弧/六卷表），"
            "细纲另见 outlines/细纲_第NN章.md 与卷纲；完整版见 总纲_定稿.md】\n")
    return head + kept, True


def read_book_ctx(book_dir: Path, files: list[str], role: str = "",
                  chapter: int | None = None) -> str:
    """从书目录读指定上下文文件，拼成注入块（文件是真源）。

    2026-11-22：agent/writer 岗自动附带该书所有 DNA 的「可注入规格」段——
    蒸馏出的写作 DNA 不许只躺在 dna/ 目录，必须进写作 prompt（用户最反对查了不落地）。

    2026-11-24 修（审核 B-07）：canon/chapter_cast.md 是「每章覆盖」的单档，盘上停在第5章，
    而 cast_check 读的是 history 档 → 返修第4章会被喂第5章名单，而检查仍绿。
    现在：给了 chapter 就优先取 canon/chapter_cast_第NN章.md；只有单档且首行章号对不上时
    **拒绝注入并留下明确提示**，绝不静默喂错。
    """
    parts = []
    vol = _current_volume(book_dir, chapter)
    # 2026-11-27：{prev} = 上一章号，供「档案/第{prev}章.md」注入。
    # 第1章没有上一章，此时该件不存在 → 走缺件提示，不静默。
    prev = (chapter - 1) if chapter and chapter > 1 else None
    for rel0 in files:
        rel = rel0.replace("{vol}", str(vol))
        if "{ch2}" in rel:
            # 2026-11-27：史实卡按本章号取，第NN章.md
            if not chapter:
                continue
            rel = rel.replace("{ch2}", f"{chapter:02d}")
        if "{prev}" in rel:
            if prev is None:
                parts.append(
                    "===== 档案/第{prev}章.md（本章是第1章，无上一章档案）=====\n"
                    "本章为首章，没有前置档案；人物状态以 canon/character_state.json 为准。")
                continue
            rel = rel.replace("{prev}", f"{prev:02d}")
        p = book_dir / rel
        label = rel
        blocked = ""
        if rel == "canon/chapter_cast.md" and chapter:
            per = book_dir / "canon" / f"chapter_cast_第{chapter:02d}章.md"
            if per.is_file():
                p, label = per, per.relative_to(book_dir).as_posix()
            elif p.is_file():
                head = p.read_text(encoding="utf-8").split("\n", 1)[0]
                m = re.search(r"第\s*(\d+)\s*章", head)
                if m and int(m.group(1)) != int(chapter):
                    blocked = (
                        f"===== canon/chapter_cast.md（未注入）=====\n"
                        f"盘上这档首行是「{m.group(0)}」，与目标第{chapter}章不符；"
                        f"注入会喂错在场名单，故本次不给。\n"
                        f"补法：python 01_引擎/gen_chapter_cast.py --book {book_dir.name} "
                        f"--chapter {chapter}"
                    )
        if not blocked and not p.is_file():
            alt = _fallback_versioned(book_dir, rel)
            if alt is not None:
                p, label = alt, alt.relative_to(book_dir).as_posix()
            elif rel == "canon/人物声音硬约束_v3.md":
                # 2026-11-24 注入减负时发现：书2只有无版本号版 人物声音硬约束.md，
                # _fallback_versioned 只处理 xxx_vN 文件名，回落不到它 → 书2三岗缺件。
                plain = book_dir / "canon" / "人物声音硬约束.md"
                if plain.is_file():
                    p, label = plain, plain.relative_to(book_dir).as_posix()
        # 按章换档后（如 chapter_cast_第NN章.md）再查一次作废登记：拦的必须是实际要注入的那一件
        if not blocked:
            mode = _void_mode(book_dir.name, label)
            if mode:
                parts.append(
                    f"===== {label}（已作废·未注入 mode={mode}）=====\n"
                    f"该件登记在 canon/_void_registry.json，注入已停；"
                    f"等新细纲重出后再重建，不许把旧名单/旧势能拿给作家。")
                continue
        if blocked:
            parts.append(blocked)
        elif p.is_file():
            content = p.read_text(encoding="utf-8")
            trimmed = ""
            if chapter and role in ("writer", "qc", "reviser", "agent"):
                if rel == "canon/characters.json":
                    content, trimmed = _trim_characters(book_dir, content, chapter)
                elif rel == "canon/foreshadow.json":
                    content = _trim_foreshadow(content, chapter)
                    trimmed = "按章窗口"
                elif rel.endswith("总纲_定稿.md"):
                    content, trimmed = _trim_outline(content, chapter)
            parts.append(f"===== {label}{'（已裁剪）' if trimmed else ''} =====\n{content}")
        else:
            # 2026-11-24：缺件原来静默跳过 → 岗位不知道自己少读一份，交付时也查不出来。
            # 现在显式写进上下文，让"漏注入"在对话里就可见（selfcheck.py 另做全量体检）。
            parts.append(f"===== {rel}（缺件，未注入）=====\n"
                         f"盘上没有这一件；本次少读一份，不许假装读过，交付时在回执里注明。")
    if role in ("agent", "writer", "reviser"):  # 返修也要沿用DNA手法，不能乱改风格
        dna_dir = book_dir / "dna"
        if dna_dir.is_dir():
            primary = _primary_dna(book_dir)
            for p in sorted(dna_dir.glob("*-DNA.md")):
                t = p.read_text(encoding="utf-8")
                # 2026-11-25：主对标全给「写作节」；次对标只给规格，防两份 DNA 对冲着写。
                if not primary or primary in p.stem:
                    injectable = _dna_injectable(t, mode="write")
                    tag = "主对标·写作节：语言/结构/爽点/人物/规格"
                else:
                    injectable = _dna_spec_only(t)
                    tag = "次对标·仅规格（句法/节奏/钩子；语感以主对标为准）"
                parts.append(f"===== 对标DNA·{p.stem}（{tag}）=====\n{injectable}")
    return "\n\n".join(parts)


CFG_DIR = Path(__file__).resolve().parents[2] / "03_配置"
BOOKS = Path(__file__).resolve().parents[2] / "02_书库"   # 供检查器算「按书实际注入清单」


def _ctx_files_for(role: str, book_dir: Path | None) -> list[str]:
    """按书覆盖注入清单（2026-11-26 · C26）。

    共享 CTX_FILES 里直接删「已 retired/cleared」的件会连累另一本书（书2 仍在用），
    所以覆盖写在 03_配置/ctx_override.json：
        {"<书>": {"<role>": {"drop": ["materials/xxx.md"], "add": ["canon/yyy.md"]}}}
    缺文件或解析失败一律回落原清单（宁可多注入，不可静默少注入）。
    """
    files = list(CTX_FILES.get(role, []))
    if book_dir is None:
        return files
    try:
        ov = json.loads((CFG_DIR / "ctx_override.json").read_text(encoding="utf-8"))
        rule = (ov.get(book_dir.name) or {}).get(role) or {}
    except Exception:
        return files
    drop = set(rule.get("drop") or [])
    add = [x for x in (rule.get("add") or []) if x not in files]
    return [f for f in files if f not in drop] + add


# 各岗位默认要注入的书内文件（相对 02_书库/<书名>/）
CTX_FILES = {
    "writer": ["canon/口径表.md", "bible/风格范式.md",   # ★ 2026-11-24 补：作家原来只有参数没有笔法全书
               "outlines/01_大纲与规划/卷纲_第{vol}卷.md",  # ★ C-03：卷纲按章算卷注入（原来没人看）
               "outlines/01_大纲与规划/总纲_定稿.md",       # ★ 2026-11-24 补（出资人指正）：六卷定稿表在总纲里，
                                                            #   独立卷纲只有第1卷；少了总纲，第2卷起作家不知道整卷走向
               "canon/characters.json", "canon/foreshadow.json",
               "canon/行为指纹.json", "canon/style_bind.json",
               "canon/chapter_cast.md",              # ★ S-04：本章在场名单+级别+预算
               "materials/正面样本.md", "materials/style_fingerprint.json",
               "materials/narrative_momentum.json",
               "materials/伏笔三模型规范.md",        # ★ 伏笔规范给写的人（writer），非agent
               "canon/人物声音硬约束_v3.md",        # ★ 2026-11-24 出资人拍板：v3 原来 0 岗在读，
                                                     #   台词只能按剧情编 = 「写得傻」的根。每章动笔前读
               "outlines/01_大纲与规划/卷弧_第{vol}卷.md",  # ★ 2026-11-24 补：卷弧是「唯一真相源」
                                                     #   (弧名/章界/弧内节拍/时间带)，此前 0 岗在读 → 作家不知本章属哪弧。
                                                     #   注意：两书目前只写到第1卷，第2卷起会显式报「缺件」
               "canon/clock.md",                      # ★ 2026-11-25 补：故事时钟（谁在第几章知道什么）。
                                                     #   缺它就会写出「角色知道不该知道的」，且无处可查
               # ★★ 2026-11-27 补（本次最重要的一处）：考据卡。
               #   病根：调研岗早就产出了 4 篇考据卡（3350汉字，含原文摘录+简体要点+使用边界），
               #   还有 354KB 原始史料在 materials/原文/ —— 但 CTX_FILES 里一个字都没有，
               #   全盘 grep「考据卡」0 处引用。作家只能靠大纲里的"侯景""台城"两个词硬写，
               #   不知道朱异主纳、谢举反对、玄武湖灌城这些能撑起反讽的细节。
               #   对照马良：给它 56 字输入，它自己查太清元年/侯景降梁/市籍制度 → 写出好稿。
               #   我们不缺考据，缺的是把考据接进闭环。
               "materials/考据卡/01_侯景之乱与死法.md",
               "materials/考据卡/02_著作佐郎与撰史学士.md",
               "materials/考据卡/03_诏令与官文书格式.md",
               "materials/考据卡/04_士人言语节奏.md",
               # ★★ 2026-11-27 补：上一章档案（照马良档案员机制）。
               #   病根：character_state.json 是手填的静态数据；正文里"这一章实际发生了什么"、
               #   数值怎么变的、局面怎么翻转的，**没有任何地方沉淀**。
               #   下一章作家只能从细纲推，推错就前后矛盾。
               #   马良的档案员每写完一章就记一份（只写 档案/，不碰正文），下一章注入时读。
               #   我们已生成 档案/第01~04章.md（每份 577~769 汉字，6 节结构完整）。
               "档案/第{prev}章.md",
               # ★★ 2026-11-27 补：本章史实卡（写前考据产出）。
               #   病根：马良给它 56 字，它自己查太清元年/侯景降梁/市籍制度 → 写出好稿；
               #   我们有 354KB 史料 + 4 篇考据卡，却从没在"动笔前"用过。
               #   现在 pre_research.py 按本章场景挑 3 部史料，捞出可用史实：
               #   谢举反对纳侯景、抄书日课五十纸、通籍、留谒、藏书以厨计……
               #   还给出"本章禁写"（禁知县/进士/惊堂木/大人老爷）。
               #   注入时只给本章那一张（第NN章.md），不给全部。
               "materials/史实卡/第{ch2}章.md"],
    # QC 要判"文风像不像、谁不该出场"，必须拿到文风尺+正面样本+在场名单（2026-11-23 补，之前只有3件）
    "qc": ["canon/口径表.md", "canon/characters.json", "canon/foreshadow.json",
           "bible/风格范式.md",              # 文风尺：判"这段话像不像本书写的"
           "materials/正面样本.md",           # 正面例证
           "canon/chapter_cast.md",           # 在场名单：查"不该出场的人出场了"
           "materials/style_fingerprint.json",
           "canon/人物声音硬约束_v3.md",      # ★ 质检判「这句话谁说的」要有声纹硬约束作尺，不能只靠风格范式
           "canon/clock.md",                  # ★ 2026-11-25：判「谁知道不该知道的」必须有时钟
           # 2026-11-27：质检判「与史实/设定矛盾」也要有考据依据，否则只能凭感觉
           "materials/考据卡/01_侯景之乱与死法.md",
           "materials/考据卡/02_著作佐郎与撰史学士.md",
           "materials/考据卡/03_诏令与官文书格式.md",
           "materials/考据卡/04_士人言语节奏.md"],
    "researcher": ["canon/口径表.md", "canon/共识.json"],
    # 总控：注入摘要而非全文（2026-11-24）。原文 191/225KB，单次注入吃掉二十万字符，
    # 九成是已验收历史卡，把上下文挤爆还挤掉真正在办的事。
    "control": ["canon/口径表.md", "ledger_摘要.md"],
    # 返修岗：reviser.md 明写要照 voice/样本/DNA，这些必须注入，不能靠它"自觉去读"
    "reviser": ["canon/口径表.md", "canon/characters.json", "bible/风格范式.md",
                "outlines/01_大纲与规划/卷纲_第{vol}卷.md",  # ★ C-03：返修也得对得上整卷走向
                "outlines/01_大纲与规划/总纲_定稿.md",        # ★ 同上：返修也要看六卷定稿表
                "bible/style_samples.md", "materials/正面样本.md",
                "canon/chapter_cast.md", "canon/foreshadow.json",
                "materials/narrative_momentum.json",
                "canon/人物声音硬约束_v3.md",   # ★ 返修最容易把声纹改走形，必须手上有尺
                "canon/clock.md"],               # ★ 2026-11-25：返修改台词时不能凭空让人物多知道一件事
    "agent": ["bible/写作知识.md", "bible/任务卡模板.md",
              "materials/narrative_momentum.json", "canon/foreshadow.json",
              "materials/伏笔三模型规范.md",       # 书库内路径，不跨目录跳出
              "canon/clock.md"],                  # ★ 2026-11-25：派卡要写在场的知情状态
    # 审核岗（2026-11-24 出资人定）：只给账本摘要，**不给口径表/范文/风格范式**——
    # 它判「这轮交付是不是真的、账对不对、有没有绕规矩」，不判「这章写得好不好」。
    # 一旦注入书库材料就会滑到 qc 的地盘，与质检撞车。触发：封版前/每10张卡/事故后。
    "auditor": ["ledger_摘要.md"],
}


def build_messages(role: str, task: str, book_dir: Path | None = None,
                   extra_ctx: str = "", ctx_files: list[str] | None = None,
                   chapter: int | None = None) -> list[dict]:
    """拼成 API messages（system + user）。这是'作家注入什么'的确切答案。"""
    system = load_system(role)
    ctx = ""
    if book_dir is not None:
        ctx = read_book_ctx(book_dir,
                            ctx_files if ctx_files is not None else _ctx_files_for(role, book_dir),
                            role=role, chapter=chapter)
    if extra_ctx:
        ctx += "\n\n" + extra_ctx
    user = ""
    if ctx:
        user += "【本书上下文（文件真源，权威值以此为准）】\n" + ctx + "\n\n"
    user += "【本轮任务】\n" + task
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def dispatch(role: str, task: str, book_dir: Path | None = None,
             max_tokens: int = 6000, **kwargs) -> dict:
    """角色函数：拼 messages → 调 api_client.chat（按岗位温度）→ 返回结果+落章由调用方决定。

    2026-11-24 加 dry 开关（12:33 事故后）：设环境变量 NOVEL_DRY=1 时只拼 messages
    不调模型——复检/演练时用，防止"以为只是过闸门、结果真派作家重写八章"再发生。
    """
    sys_path = str(HERE.parent)
    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)

    # C方案：cache_rounds 是 chat 的参数，不进 build_messages
    cache_rounds = kwargs.pop("cache_rounds", 0)
    messages = build_messages(role, task, book_dir, **kwargs)
    # 2026-11-25（闭环补口）：出资人令「不用 API 写正文」不能靠人记得 export NOVEL_DRY=1。
    # 落到配置里：03_配置/books.json 顶层 api_enabled=false（可按书覆盖）→ 任何岗位、任何调用点
    # 都只能拼 messages，不许真调模型。这样"别调 API"是系统状态，不是人的自觉。
    api_on = True
    try:
        cfg = json.loads((HERE.parent.parent / "03_配置" / "books.json").read_text(encoding="utf-8"))
        api_on = bool(cfg.get("api_enabled", True))
        if book_dir is not None:
            api_on = bool(cfg.get("books", {}).get(book_dir.name, {}).get("api_enabled", api_on))
    except Exception:  # noqa: BLE001
        api_on = True
    if os.environ.get("NOVEL_DRY") == "1" or not api_on:
        why = "NOVEL_DRY=1" if os.environ.get("NOVEL_DRY") == "1" else "books.json api_enabled=false"
        print(f"[dry] 不调模型：role={role} messages={sum(len(m['content']) for m in messages)}字 "
              f"（{why}，只拼装不调用）")
        return {"role": role, "text": "", "dry": True, "ok": True,
                "messages_chars": sum(len(m["content"]) for m in messages)}

    from api_client import chat  # 延迟导入，避免循环
    from engine_io import prefix_hash  # C方案：前缀字节指纹
    out = chat(role, messages, max_tokens=max_tokens, cache_rounds=cache_rounds)
    out["role"] = role
    out["messages_chars"] = sum(len(m["content"]) for m in messages)
    out["messages_hash"] = prefix_hash(messages)  # 章内迭代校验前缀是否稳定
    return out


if __name__ == "__main__":
    print("岗位:", ", ".join(PROMPT_FILES))
    for r in PROMPT_FILES:
        print(f"  {r}: system {len(load_system(r))} 字")
