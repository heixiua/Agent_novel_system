#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/gates/gate.py —— 统一闸门 runner（按书分流）

这套闸门只管三件事：

1. **注册表**（CHECK_SPEC）：配置里写的是检查名，这里映射到脚本与参数。
   加一项检查 = 往 SPEC 加一行；换书 = 改 books.json 的 checks。代码不再写死清单。
2. **按书装配**：只跑该书 checks 里声明的项。书1、书2、以后新开的书共用同一张表。
   历史遗留的差异（书1 少查 readability/dialogue_wall 等）属于漏项，不属于设计，
   已按「对齐两本书」的口径补齐。
3. **诚实覆盖**：脚本缺失不再假装通过、也不再假装失败，单独列「未覆盖」。
   以前 MISSING 会被记成 1 条 P1，看着像查出了问题，其实什么都没查——
   这跟「十二查全绿却读不下去」是同一个病。

用法：
  python gate.py --book 我在南梁写死法 --chapter 4
  python gate.py --book 我在南梁写死法 --chapter 4 --json
  python gate.py --list
  python gate.py --coverage

退出码：0可放行 / 1有条件 / 2不可放行。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
CHECKS = HERE / "checks"
# 2026-12-04：目录重排后这里还写着 02_书库 / 03_配置（目录早改成 library/ 与
# engine/config/），`--coverage` 直接 FileNotFoundError。路径统一走 paths.PATHS：
# 全项目只有一个路径出口，迁移时改一处即可。
ENGINE = HERE.parent                       # engine/
sys.path.insert(0, str(ENGINE))
from paths import PATHS  # noqa: E402

ROOT = PATHS.root                          # 工作区根（子进程 cwd 保持旧行为 = 根）
BOOKS = PATHS.library
CONFIG = PATHS.books_json

# ---------------------------------------------------------------- 注册表
# 检查名 → (脚本文件名, 参数模板)
#   {b}=书名  {c}=章号  {f}=章节正文绝对路径
#   None 表示由 gate 内联计算，没有独立脚本。
CHECK_SPEC: dict[str, tuple[str | None, list[str] | None]] = {
    # —— 十三查（两书共用的主干）
    "return_fix":      ("return_fix_check.py",      ["--book", "{b}", "--chapter", "{c}"]),
    "expand_dup":      ("expand_dup_check.py",      ["--book", "{b}", "--chapter", "{c}"]),
    "world":           ("world_check.py",           ["--book", "{b}", "--chapter", "{c}"]),  # 2026-11-25 沙盘坑2修复：显式传书名，避免读活动书注册表导致沙盘/多书串位 BROKEN
    "consistency":     ("consistency_gate.py",      ["--book", "{b}", "--chapter", "{c}", "--no-embed-world"]),
    "物逻辑":           ("物逻辑配平.py",             ["--book", "{b}", "--chapter", "{c}"]),
    "time_anchor":     ("time_anchor_check.py",     ["--book", "{b}", "--chapter", "{c}"]),
    "readability":     ("readability_check.py",     ["--book", "{b}", "--chapter", "{c}"]),
    "fingerprint":     ("fingerprint_check.py",     ["--book", "{b}", "--chapter", "{c}"]),
    "chapter_hygiene": ("chapter_hygiene_check.py", ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-12-07 番茄「投稿前必查」：乱分行/短句排比/清单罗列/特殊符号空格/章末断句
    # 只报 P2 建议，不阻塞 gate；语义项（比喻贴切度）仍走 LLM 审稿。
    "fanqie":          ("fanqie_check.py",          ["--book", "{b}", "--chapter", "{c}"]),
    "ledger":          ("ledger_check.py",          ["--book", "{b}", "--chapter", "{c}"]),
    "space":           ("space_check.py",           ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-26 第29查：场景制度（公堂座次）。规则真源 canon/stage_rules.json，
    # 病根＝出资人读第1章看出「吴掌柜坐在被告那一侧」而闸门不判。
    "stage":           ("stage_rule_check.py",     ["--book", "{b}", "--chapter", "{c}"]),
    "deadline":        ("deadline_check.py",        ["--book", "{b}", "--chapter", "{c}"]),
    "dialogue_wall":   ("dialogue_wall_check.py",   ["--book", "{b}", "--chapter", "{c}"]),
    # —— 十三查之外（旧系统挂 "+" 号，不占编号）
    "戏检":             ("prose_quota_check.py",     ["--book", "{b}", "--chapter", "{c}"]),
    "character_voice": ("character_voice_check.py", ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-24 新增：在场名单章号一致性（写第N章前若忘重跑生成器，作家会拿上一章名单）
    "cast":            ("cast_check.py",             ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-26 C32：人物状态按章（characters.json 残留 current_state、滚动层章号、A级起点缺口）
    "state":           ("state_check.py",            ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-26 C33：价值翻转表（细纲进==出=交代章、单元格空、假翻转；正文出章实体未落地报P2）
    "beat":             ("beat_check.py",            ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-26 第28查：伏笔真源结构/章号口径（identity_secret 缺回收章、回收早于埋设、
    # single_beat 带回收、章号超全书750章、回收点落在无卷纲的卷）——只判本章相关条目
    "foreshadow":      ("foreshadow_check.py",      ["--book", "{b}", "--chapter", "{c}"]),
    "chapter_dup":     ("chapter_dup_check.py",     ["check", "--book", "{b}", "--chapter", "{c}"]),
    "ai_tone":         ("ai_tone_check.py",         ["--file", "{f}"]),
    "ai_smell":        ("ai_tone_check.py",         ["--file", "{f}"]),   # 书1 旧名，同义
    # —— 2026-11-23 阶段3/5 新增，提示级（脚本恒返回0，只打印P2，不拦gate）
    "syntax":          ("syntax_check.py",          ["--book", "{b}", "--chapter", "{c}"]),
    "schema":          ("schema_check.py",          ["--book", "{b}"]),
    # —— 书1 独有的文字层
    "叠字":             ("叠字检查.py",               ["--book", "{b}", "--chapter", "{c}"]),
    "structure":       ("structure_check.py",       ["--book", "{b}", "--chapter", "{c}"]),
    # —— 内联项
    "字数":             (None, None),
    # —— 2026-11-25 第 24 查：作废账对账（旧稿被删了，账还留着并被当真源读）
    # 2026-11-27 第30查：口径表 §五 段数预算（台词段 vs 动作段，群像单独处理）。
    # 病根＝口径表 §五 专门为「县令 24 段超预算」误报而写，却只写在文档里、无判据。
    "cast_quota":      ("cast_quota_check.py",     ["--book", "{b}", "--chapter", "{c}"]),
    "void_check":      ("void_check.py",            ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-27 第31查：文风特征 vs 真人基准带（悬空设景短段超标倍数）。
    # 病根＝ai_tone 的阈值是拍脑袋的（五本神作全被判P0）；出资人凭直觉说第1章
    # 「结尾落影不落决定」，一直没有可量化的参照。
    # 判据来源＝统计五本对标语料（1094万汉字）的每万字密度带，比超标倍数。
    # ⚠ 只接入「悬空设景短段」一条：「1-2字独词句」修好引号后神作与我方都归零，
    #   无判别力，不接（判据不误报才用，宁可少一条）。
    "style_baseline":  ("style_baseline_check.py", ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-27 第33查：叙述转折率（「不对劲」密度）。
    # 四拍法的第二拍是整段的发动机：没有"哪里不对"，段就只是静物陈列。
    # 校准：五本神作 30 个 3 万字切片实测 最低45.7% / p5=45.9% / 中位56.6%；
    #       我方六章 0~3.8%；参考样本 B30.8%。
    # → 神作最低与我方最高差 12 倍且零重叠，是当前区分度最强的判据。
    "turn":            ("turn_check.py",            ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-27 第34查：段落切分过碎（叙述段密度）。
    # 真根因：我们第1章 32段/3063字 = 10.45 个/千字，超神作最大值 9.13；
    # 段长中位仅 18（神作 84~118）。每段 18 字装不下四拍，于是转折率 0%、悬空设景超标。
    # 验证：只合并段落不改一个字，转折率 54.5%→60.0%、悬空设景 0.88→0.44 倍。
    "para_split":      ("para_split_check.py",      ["--book", "{b}", "--chapter", "{c}"]),
    # 2026-11-27 第35查：认知动词与陈词滥用（ai_tone 查不到的词层面 AI 腔）。
    # 实测：writer 新规程产出 认知动词 22.94/万字、陈词 45.87/万字；
    #       五本神作上限 0.57 / 0.85，差 40~54 倍。ai_tone 对此 P0=0（守卫静默失效）。
    "cliches":         ("cliches_check.py",         ["--book", "{b}", "--chapter", "{c}"]),
}

# 首章留人（前 300 字三条齐）只对第 1 章跑：第 4 章开头不需要重新立威胁，
# 拿它判全书会误拦。
#
# 2026-11-27 修（出资人驳回第2章「L1–L7 全是『他』、第9行才出沈砚」暴露的漏洞）：
# 原来整个 opening_check 只在第 1 章跑，于是第 2–N 章「前 300 字没有主角具名」
# 完全无闸——实测第3章 343 字才点名、第4章 163 字才点名，闸门一声不响。
# 拆成两档：
#   全章通用（EVERY_CHAPTER）：只查「具体的人」——前 300 字必须出现 tier-A 主角名。
#     这条对任何一章都成立（读者每次打开新章都要立刻知道这是谁），不会误拦。
#   仅第 1 章（FIRST_CHAPTER_ONLY）：威胁 / 选择 / 爽点三条，属「开局留人」专属。
EVERY_CHAPTER = {"opening_person_check.py": ["--book", "{b}", "--chapter", "{c}"]}
FIRST_CHAPTER_ONLY = {"opening_check.py": ["--book", "{b}", "--chapter", "{c}"]}

# 依赖 canon/chapter_continuity.json 才能判的检查（2026-11-25 修 C3/C13 二阶）：
# 账上没有本章记录时，这些检查跑出来是「无基准通过」，不能当 OK。
# 处理：status 改 UNVER，计入 res["unverified"]，结论文案明示；不伪造 P1 也不假绿。
NEEDS_CONTINUITY = {"time_anchor", "space", "cast", "return_fix", "character_voice"}

# 允许检查器用 [UNVER] 声明「本条无基准，不适用」的工具（白名单收口，防检查器
# 用 [UNVER] 逃避判死）。新增前必须写清：什么情况下算无基准、为什么不能判硬伤。
ALLOW_UNVER = {
    "beat_check.py",   # 细纲没有「价值翻转表」小节（旧范式书）→ 无从核对
}


def _continuity_registered(book: str, chapter: int) -> bool:
    p = BOOKS / book / "canon" / "chapter_continuity.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        rec = (d.get("chapters") or {}).get(str(chapter)) or {}
        # 2026-11-26 修字段口径错配：backfill 写的是 start/end/main_place/places，
        # 这里原来只认 date/place/cast → 永远 False，写成账也判「未登记」，UNVER 死锁。
        return bool(rec.get("date") or rec.get("place") or rec.get("cast")
                    or rec.get("main_place") or rec.get("places") or rec.get("start"))
    except Exception:  # noqa: BLE001
        return False


def load_cfg() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def book_checks(book: str) -> list[str]:
    """该书要跑的检查清单。没写 checks 就继承 check_profile——
    以后开新书只填范式/字数/p2_max，不再维护第二份清单。"""
    cfg = load_cfg()
    b = cfg["books"][book]
    return b.get("checks") or cfg.get("check_profile") or []


def list_books() -> None:
    cfg = load_cfg()
    profile = cfg.get("check_profile") or []
    print(f"公共清单 {len(profile)} 项：{'、'.join(profile)}")
    for name, b in cfg["books"].items():
        checks = b.get("checks") or profile
        miss = [c for c in checks if c not in CHECK_SPEC]
        print(f"=== {name} === {b['gate_system']} 检查{len(checks)}项 "
              f"字数{b['word_range']} p2_max={b.get('p2_max', 8)} "
              f"定稿后缀{b.get('final_suffix', '')}")
        if miss:
            print(f"    配置里有、注册表没有：{'、'.join(miss)}")


def coverage() -> None:
    """两本书各覆盖多少项。防止配置写了 18 项、实际只跑 13 项。"""
    cfg = load_cfg()
    profile = cfg.get("check_profile") or []
    print(f"{'书':<12}{'声明':>4}{'可跑':>4}{'缺脚本':>6}  未覆盖")
    for name, b in cfg["books"].items():
        checks = b.get("checks") or profile
        ok, gap = [], []
        for c in checks:
            if c not in CHECK_SPEC:
                gap.append(c); continue
            script = CHECK_SPEC[c][0]
            if script is None or (CHECKS / script).exists() or (HERE / script).exists():
                ok.append(c)
            else:
                gap.append(c)
        print(f"{name:<12}{len(checks):>6}{len(ok):>6}{len(gap):>6}  {'、'.join(gap) or '—'}")


def chapter_path(book: str, chapter: int) -> Path | None:
    """按书找正文。书1 定稿后缀 _最终定稿.md 且放在 定稿归档；
    书2 定稿后缀 .md。

    2026-11-24 改顺序（反向）：**工作位优先，归档兜底**。
    原来先看 定稿归档，导致返修稿写到 chapters/第NN章.md 后闸门仍读归档旧稿，
    P1 永远是旧的（第4章连返 5 次都"不过"，实际是闸门看错了文件）；
    scheduler 的 chapter_md5_of 一直是工作位优先，两边顺序相反还让证据 md5 对不上（p1=99）。
    没有工作稿时（绝大多数情况）落到 定稿归档，行为与以前一致。

    2026-11-26 补（二阶）：卡的落盘路径曾是 `chapters\第NN章\第NN章.md`（每章一个
    目录，卡与回执也在里面），而本函数只认 `chapters\第NN章.md` —— 作家照卡写、
    闸门看不见，直接判「正文不存在」。现在把「章目录」也列为工作位第二顺位：
    根部工作位 > 章目录工作位 > 定稿归档。根部仍优先，不影响既有章。
    """
    for p in chapter_candidates(book, chapter):
        if p.is_file() and "发布包" not in p.name:
            return p
    # 兼容「第N章.md」单数字写法（旧稿）
    for p in chapter_candidates(book, chapter, single_digit=True):
        if p.is_file() and "发布包" not in p.name:
            return p
    return None


def chapter_candidates(book: str, chapter: int, single_digit: bool = False) -> list[Path]:
    """正文候选路径，按取稿优先级排列。**卡的「正文落盘」必须落在这一表里**，
    否则作家照卡写、闸门读不到 —— card_gate 用本函数做那项机检。"""
    d = BOOKS / book / "chapters"
    n = chapter if single_digit else f"{chapter:02d}"
    if single_digit:
        return [d / f"第{n}章.md"]
    return [d / f"第{n}章_最终定稿.md", d / f"第{n}章.md",
            d / f"第{n}章" / f"第{n}章.md",
            d / f"第{n}章" / "正文.md",
            d / "定稿归档" / f"第{n}章_最终定稿.md",
            d / "定稿归档" / f"第{n}章.md"]


def chapter_md5(book: str, chapter: int) -> str:
    p = chapter_path(book, chapter)
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12] if p else ""


def wordrange(book: str, chapter: int) -> dict:
    """字数区间。由 gate 自己数，不依赖脚本（旧系统没有独立字数检查器）。"""
    cfg = load_cfg()["books"][book]
    lo, hi = cfg["word_range"]
    p = chapter_path(book, chapter)
    if not p:
        return {"p0": 0, "p1": 1, "p2": 0, "note": "找不到正文"}
    try:
        sys.path.insert(0, str(CHECKS))
        import book_settings as bs
        n = bs.count_hanzi(p.read_text(encoding="utf-8"))
    except Exception:
        n = len(re.findall(r"[\u4e00-\u9fff]", p.read_text(encoding="utf-8")))
    if n < lo:
        return {"p0": 0, "p1": 1, "p2": 0, "note": f"{n} 字，低于下限 {lo}"}
    if n > hi:
        # 2026-11-26 出资人把口径调成 2200-2500（原 2600-3100）。旧稿停在老区间上，
        # 一律报 P1 会把已经冻结/待重跑的旧章全翻成硬伤（账面上凭空多十几条 P1）。
        # 所以只对「明显超配」判硬伤：超上限 15% 以内报 P2 提示，超过 15% 才是 P1。
        # 下限不动：写得不够就是偷工，仍判 P1。
        over = (n - hi) / hi
        if over <= 0.15:
            return {"p0": 0, "p1": 0, "p2": 1,
                    "note": f"{n} 字，超上限 {hi}（{(n - hi)} 字 / {over:.0%}，旧口径余量内，仅提示）"}
        return {"p0": 0, "p1": 1, "p2": 0,
                "note": f"{n} 字，超上限 {hi}（{(n - hi)} 字 / {over:.0%}，超配）"}
    return {"p0": 0, "p1": 0, "p2": 0, "note": f"{n} 字，区间 {lo}-{hi}"}


def build_cmds(book: str, chapter: int) -> list[tuple[str, list[str], str]]:
    """按该书声明的 checks 装配，返回 [(显示名, 脚本, 参数)]。"""
    out = []
    for key in book_checks(book):
        if key not in CHECK_SPEC:
            out.append((key, "", []))   # 注册表没有 → 未覆盖
            continue
        script, tmpl = CHECK_SPEC[key]
        if script is None:
            out.append((key, "", []))   # 内联项
            continue
        out.append((key, script, tmpl))
    # 全章通用：前 300 字必须主角具名（第 2–N 章也要，见 EVERY_CHAPTER 注释）
    for script, tmpl in EVERY_CHAPTER.items():
        out.append(("opening_person", script, tmpl))
    # 仅第 1 章：威胁 / 选择 / 爽点
    if chapter == 1:
        for script, tmpl in FIRST_CHAPTER_ONLY.items():
            out.append(("opening", script, tmpl))
    return out


def parse_counts(out: str) -> dict:
    res = {"p0": 0, "p1": 0, "p2": 0}
    try:
        for chunk in reversed(re.findall(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", out, re.S)):
            try:
                d = json.loads(chunk)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            got = False
            for k in ("p0", "p1", "p2"):
                for kk in (k, k + "_count", k.upper()):
                    if kk in d and isinstance(d[kk], (int, float)):
                        res[k] = int(d[kk]); got = True; break
            if got:
                return res
            iss = d.get("issues") or []
            # 2026-12-07 修：`{"issues": []}` 是合法零判据，不是“输出与闸门脱钩”。
            # 旧实现只在 iss 非空时 return，空列表会落到 _unparsed=True → 被记 P1，
            # 于是“没发现问题”的检查器反而把整章判死。
            if isinstance(iss, list):
                for i in iss:
                    lv = str(i.get("level") or i.get("severity") or "").upper()
                    if lv.startswith("P0"): res["p0"] += 1
                    elif lv.startswith("P1"): res["p1"] += 1
                    elif lv.startswith("P2"): res["p2"] += 1
                return res
    except Exception:
        pass
    mm = re.search(r"P0\s*[=:：]\s*(\d+).*?P1\s*[=:：]\s*(\d+).*?P2\s*[=:：]\s*(\d+)", out, re.S)
    if mm:
        return {"p0": int(mm.group(1)), "p1": int(mm.group(2)), "p2": int(mm.group(3))}
    mm = re.search(r"P1\s*[=:：]\s*(\d+).*?P2\s*[=:：]\s*(\d+)", out, re.S)
    if mm:
        return {"p0": 0, "p1": int(mm.group(1)), "p2": int(mm.group(2))}
    mm = re.search(r"P1\s*[=:：]\s*(\d+)", out)
    if mm:
        res["p1"] = int(mm.group(1)); return res
    mm = re.search(r"P2\s*[=:：]\s*(\d+)", out)
    if mm:
        res["p2"] = int(mm.group(1)); return res
    # 2026-11-26 C45：一段计数都没解析出来 = 这个检查器的输出格式跟闸门脱钩了。
    # 原来这里静默返回 0/0/0（＝全绿），等于"换个输出格式就能绕过闸门"。标出来，由上层判 P1。
    res["_unparsed"] = True
    return res


def classify_output(out: str, chapter: int) -> dict:
    """P2/P1 归属与口径分类（2026-11-24 出资人裁定）：

    - 逐行看 `[第N章]` 标签：标签章号 != 目标章 → 全书级，不计入单章账；
    - 输出自声明「不阻塞 gate」→ 该检查器 P2 不进 p2_max 合计；
    - 行内含「人判／请人工核对／请确认」→ 人判类提示（单列，仍算本章 P2，
      但不强判为硬伤；供人审清单用）。
    返回 dict: p0/p1/p2（本章计入口径）, global_p2, human_p2, nonblocking, per_line。
    """
    base = parse_counts(out)
    res = {"p0": base["p0"], "p1": base["p1"], "p2": base["p2"],
           "unparsed": bool(base.get("_unparsed")),
           "global_p2": 0, "human_p2": 0, "nonblocking": False, "per_line": []}
    low = out
    res["nonblocking"] = ("不阻塞 gate" in low) or ("不阻塞gate" in low)
    # 跨章行识别：`[第7章]` / `第7章 L..` 等，取第一条章号标签
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        # [第N章] 行首标签："[第7章] xxx" 是全书扫描里第7章的问题，不是本章的。
        mtag = re.match(r"[\[【]第\s*(\d+)\s*章[\]】]", s)
        m = mtag or re.search(r"第\s*(\d+)\s*章", s)
        tag_ch = int(m.group(1)) if m else chapter
        is_human = bool(re.search(r"人判|请人工核对|请确认|人工核", s))
        is_p2 = bool(re.search(r"P2", s)) or bool(mtag) or s.startswith("[P2]")
        res["per_line"].append({"line": s[:120], "ch": tag_ch, "p2": is_p2, "human": is_human})
        if is_p2 and tag_ch != chapter:
            res["global_p2"] += 1
        if is_p2 and is_human and tag_ch == chapter:
            res["human_p2"] += 1
    # 全书级 P2 从不计入本章（无论检查器输出格式）
    res["p2"] = max(0, res["p2"] - res["global_p2"])
    # 自声明不阻塞 → 不计入 p2_max 合计
    if res["nonblocking"]:
        res["p2"] = 0
    return res


def build_summary(res: dict) -> dict:
    """给下游（前端/任务系统/自动写入门禁）一份稳定、可机读的结论。

    约定：
      · `p0/p1/p2` 是本章计入口径；`p1` 就是 effective_p1（真实硬伤）。
      · `blocking=True` 当且仅当 exit != 0 —— 下游只看这一格，不再自己猜状态。
      · `infra_errors` 单独列出“工具没跑起来/路径漂移/输出脱钩”，与正文硬伤分开；
        它们仍计入 p1（fail-closed），但不该被人误读成“作者写错了”。
      · `requires_human_accept` 表示 exit=0 但需人审签字（P2 超量 / UNVER）。
    """
    rows = res.get("rows") or []
    infra_markers = (
        "书库不存在", "ModuleNotFoundError", "找不到正文目录", "缺角色档案或正文",
        "无档案", "文件不存在", "无法导入", "Traceback", "ERROR:",
    )
    infra = []
    for r in rows:
        if int(r.get("p1") or 0) <= 0:
            continue
        tail = "".join(r.get("tail") or [])
        if r.get("status") in ("CRASH", "TIMEOUT", "BROKEN") or any(m in tail for m in infra_markers):
            infra.append({"check": r.get("check"), "tool": r.get("tool"),
                          "status": r.get("status"), "reason": tail[-180:]})
    hard = [r for r in rows if int(r.get("p0") or 0) > 0 or int(r.get("p1") or 0) > 0
            or r.get("status") in ("CRASH", "TIMEOUT", "BROKEN", "BLOCK")]
    reasons = [r.get("check") or r.get("tool") or "未命名检查" for r in hard]
    if int(res.get("effective_p1") or 0) > 0 and not reasons:
        reasons = ["正文不存在" if not rows else "未归属 P1"]
    return {
        "p0": int((res.get("tot") or {}).get("p0") or 0),
        "p1": int(res.get("effective_p1") or 0),
        "p2": int((res.get("tot") or {}).get("p2") or 0),
        "p2_gate": int(res.get("p2_gate") or 0),
        "p2_over": int(res.get("p2_over") or 0),
        "p2_max": int(res.get("p2_max") or 0),
        "exit": int(res.get("exit") or 0),
        "verdict": res.get("verdict") or "",
        "blocking": int(res.get("exit") or 0) != 0,
        "requires_human_accept": bool(res.get("p2_over")) or bool(res.get("unverified")),
        "checks_ran": int(res.get("ran") or 0),
        "checks_declared": int(res.get("declared") or 0),
        "checks_blocking": reasons,
        "infra_errors": infra,
        "uncovered": list(res.get("uncovered") or []),
        "unverified": list(res.get("unverified") or []),
    }


def run(book: str, chapter: int, p2_max: int) -> dict:
    chap = chapter_path(book, chapter)
    # 2026-11-25 修（正文链盘查发现）：无正文时不要跑 23 查。实测无稿空跑，
    # fingerprint/space/deadline/dialogue_wall/戏检/character_voice/cast/schema/叠字
    # 九个查会返回 exit=0 判「通过」（无稿却报绿），ai_tone 空转到 180s 超时，
    # chapter_dup 直接 KeyError 崩。这里一票拦死，省 3 分钟并避免假绿。
    if chap is None:
        res = {
            "book": book, "chapter": chapter,
            "ts": datetime.now().isoformat(timespec="seconds"),
            "md5": "", "p2_max": p2_max, "p2_over": 0,
            "frozen": chapter in (load_cfg()["books"][book].get("frozen_chapters") or []),
            "tot": {"p0": 0, "p1": 1, "p2": 0, "global_p2": 0, "human_p2": 0},
            "effective_p1": 1,
            "verdict": f"不可放行(第{chapter}章正文不存在)",
            "exit": 2, "ran": 0,
            "declared": (len(book_checks(book)) + len(EVERY_CHAPTER)
                         + (len(FIRST_CHAPTER_ONLY) if chapter == 1 else 0)),
            "uncovered": [], "rows": [],
            "note": "正文文件不存在：23 查全部不跑（防无稿假绿/空转超时）",
        }
        res["summary"] = build_summary(res)
        return res
    rows, uncovered = [], []
    for name, tool, tmpl in build_cmds(book, chapter):
        # 内联项：字数
        if name == "字数":
            c = wordrange(book, chapter)
            rows.append({"tool": "字数(内联)", "status": "OK" if c["p1"] == 0 else "WARN",
                         "p0": c["p0"], "p1": c["p1"], "p2": c["p2"], "exit": 0,
                         "tail": [c["note"]]})
            continue
        # 注册表里没有 / 脚本不存在 → 未覆盖，不记判据
        if not tool:
            uncovered.append(name); continue
        path = CHECKS / tool
        if not path.exists():
            path = HERE / tool
        if not path.exists():
            uncovered.append(name); continue
        args = [a.replace("{b}", book).replace("{c}", str(chapter))
                 .replace("{f}", str(chap) if chap else "") for a in tmpl]
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", str(path)] + args,
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=180, cwd=str(ROOT))
            out = (r.stdout or "") + (r.stderr or "")
            c = classify_output(out, chapter)
            # 2026-11-26 C45：输出里一个 P0/P1/P2 计数都没有 = 判据没拿到。不许当 0 放行。
            # 例外：检查器**自己声明** `[NOCOUNT]`（纯提示级，不产出判据）。声明是显式的，
            # 沉默不是——沉默按 P1 处理，这样"改个输出就能绕过闸门"的路被堵死。
            if c.get("unparsed"):
                if "[NOCOUNT]" in out:
                    status = "INFO"
                    c["p1"] = 0
                else:
                    c["p1"] = max(c.get("p1", 0), 1)
                    print(f"  ! {tool} 输出无 P0/P1/P2 计数（格式与闸门脱钩）→ 记 P1，先修脚本输出")
            if r.returncode != 0 and (c["p0"] + c["p1"] + c["p2"]) == 0:
                # 非零退出 + 零判据 = 这一项根本没查出来，记 BROKEN，至少 1 条 P1。
                # 不能当成"没发现问题"。
                status = "BROKEN"
                c["p1"] = max(c["p1"], 1)
            else:
                status = "OK" if r.returncode == 0 and c["p0"] == 0 and c["p1"] == 0 \
                         else ("BLOCK" if r.returncode == 2 or c["p0"] > 0 or c["p1"] > 0 else "WARN")
            # 2026-11-25 修（出资人裁定）：P1 就是真实硬伤，任何一条都不可放行。
            # 原实现 P1>0 只给 WARN、总判给 exit=1「有条件放行」，与契约「P1 一条都不能有」矛盾。
            if c["p1"] > 0:
                status = "BLOCK"
            # 2026-11-26：允许检查器自报「本条无基准」——输出里带 [UNVER] 且工具在
            # ALLOW_UNVER 白名单，统一记 UNVER（不假绿、也不假红）。
            # 起因：beat_check 假设细纲有「价值翻转表」（书1 新范式），书2 旧细纲没有，
            # 于是每章都 P1 不可放行——新规则套到旧范式书，把书判死。无基准≠硬伤。
            if "[UNVER]" in out and tool in ALLOW_UNVER:
                status = "UNVER"
                c["p1"] = 0
            rows.append({"tool": tool, "check": name, "status": status, "exit": r.returncode,
                         "p0": c["p0"], "p1": c["p1"], "p2": c["p2"],
                         "global_p2": c["global_p2"], "human_p2": c["human_p2"],
                         "nonblocking": c["nonblocking"],
                         "tail": out.strip().splitlines()[-3:] if out.strip() else []})
        except subprocess.TimeoutExpired:
            rows.append({"tool": tool, "check": name, "status": "TIMEOUT", "p0": 0, "p1": 1, "p2": 0, "exit": -2})
        except Exception as e:  # noqa: BLE001
            rows.append({"tool": tool, "check": name, "status": "CRASH", "p0": 0, "p1": 1, "p2": 0,
                         "exit": -3, "note": f"{type(e).__name__}: {e}"})
    # 取稿器漂移诊断（2026-11-26 C37）：闸门读得到正文，却有一批检查器齐刷刷 P1 —— 典型是
    # 它们各自拼 `chapters` 路径、跟不上取稿表（本轮实测第1章撤封后 18 条假 P1，查了一个小时）。
    # 这里不改判（它们仍是 P1），只在汇总里点名，让下一次 5 秒定位，而不是逐个翻检查器。
    _missing_marks = ("缺正文", "缺角色档案或正文", "找不到第", "文件不存在", "无本章正文")
    _drift = [r["tool"] for r in rows
              if r.get("p1", 0) >= 1 and any(m in "".join(r.get("tail") or []) for m in _missing_marks)]
    if _drift and chapter_path(book, chapter):
        print(f"\n  [诊断] 取稿器漂移：{len(_drift)} 个检查器称自己找不到正文，而闸门已定位到 "
              f"{chapter_path(book, chapter)}。它们仍在自拼 chapters 路径 → 统一改用 chapter_locator.locate。")
        print("  · " + "、".join(_drift[:10]) + ("…" if len(_drift) > 10 else ""))
    # 无基准检查显性化：continuity 没有本章记录时，依赖它的检查即使 exit=0 也不算验过。
    if not _continuity_registered(book, chapter):
        for r in rows:
            if r.get("check") in NEEDS_CONTINUITY and r.get("status") == "OK" and r.get("p1", 0) == 0:
                r["status"] = "UNVER"
                r["note"] = "本章 continuity 未登记，无跨章基准，未验证"
    unverified = [r["check"] for r in rows if r.get("status") == "UNVER"]
    tot = {k: sum(r.get(k, 0) for r in rows) for k in ("p0", "p1", "p2")}
    # 全书级 P2 与人判 P2 单列，不进 p2_max 合计（出资人 2026-11-24 裁定）
    tot["global_p2"] = sum(r.get("global_p2", 0) for r in rows)
    tot["human_p2"] = sum(r.get("human_p2", 0) for r in rows)
    # 2026-11-24 出资人拍板：P2 不再压成 P1。人审看到的 P1 必须是真实硬伤数。
    # p2_max 改为「极端量闸」：只有本章 P2 > p2_max（默认 20）才拦，作为异常量
    # 提示；P2 独立清单交人审，不再参与 P1 合计。
    # 2026-11-26 修：human_p2 是 p2 的子集，此前只扣 global_p2，导致「人判 P2 不进
    # p2_max 合计」这条注释与代码相反——人判项越多，极端量闸越容易误红。
    # 2026-11-26 B11 二阶修正（出资人：闸按建议落）：**单检查器噪声上限**。
    # 一个检查器刷屏（如 dialogue_wall 一章 8 条、state 5 条）不该把整章推过极端量闸，
    # 否则人会变成「每天签一张超量条」，闸迟早被签习惯化，等于失效。
    # 规则：每个检查器最多把 cap 条计入量闸；超出的部分仍留在 P2 独立清单里，
    # 不隐藏、不少报，只是不参与「章是否超量」这一个判断。
    _cap = int(load_cfg()["books"].get(book, {}).get("p2_cap_per_check", 8))
    _per = [(r.get("check") or r.get("tool"), max(0, int(r.get("p2") or 0) - int(r.get("human_p2") or 0)))
            for r in rows]
    noisy = [{"check": n, "count": c, "cap": _cap} for n, c in _per if c > _cap]
    gate_p2 = sum(min(c, _cap) for _, c in _per)
    p2_over = max(0, gate_p2 - p2_max)
    effective_p1 = tot["p1"]          # 真实硬伤数，不含 P2
    declared = (len(book_checks(book)) + len(EVERY_CHAPTER)
                + (len(FIRST_CHAPTER_ONLY) if chapter == 1 else 0))
    if tot["p0"] > 0 or any(r["status"] in ("CRASH", "TIMEOUT", "BROKEN", "BLOCK") for r in rows):
        verdict, code = "不可放行", 2
    elif effective_p1 > 0:
        # 2026-11-25 修（出资人裁定）：P1 不再是「有条件放行」。
        # 入选理由：P1＝真实硬伤，一条都不能有；exit=1 会被下游当"过了"。
        # 2026-11-26 修（次序 bug）：此判断原先排在 p2_over 之后，P1 与 P2 超量同时出现时
        # 结论只写「P2超极端量」，真实 P1 被埋 —— 硬伤必须先报。
        verdict, code = "不可放行(P1硬伤)", 2
    elif p2_over > 0:
        # 2026-11-26 B11 落地（出资人：闸按建议落）：
        # 闸保留、阈值不动，但不再把「P2 多」写成「不可放行」——那等于把 P2 抬成 P1，
        # 违背 2026-11-24「P2 不压成 P1」的裁定，也逼人为了过关去洗 P2 提示。
        # 改成 exit=0 + 结论显式写「须人审签放行」；真正的硬门在 approve.py：
        # p2_over>0 且没带 --accept-p2-over 一律拒签；seal 只认带该签的批文。
        verdict, code = f"可放行（P2 超极端量 {p2_over} 条，须人审 --accept-p2-over 签放行）", 0
    else:
        verdict, code = "可放行", 0
    # 2026-11-25：无基准不假绿。P1=0 但存在 UNVER 项时，结论必须显式写出来，
    # 否则「可放行」会被人当成 24 项全验过。approve.py 另有 --accept-unverified 硬门。
    if code == 0 and unverified:
        verdict = f"可放行（{len(unverified)} 项未验证：{'、'.join(unverified)}）"
    res = {"book": book, "chapter": chapter, "ts": datetime.now().isoformat(timespec="seconds"),
            "md5": chapter_md5(book, chapter), "p2_max": p2_max, "p2_over": p2_over,
            "p2_gate": gate_p2, "p2_cap_per_check": _cap, "noisy_checks": noisy,
            # C6（2026-11-26）：只记 md5 不够——封版后 chapters/ 无稿时 gate 会兜归档稿，
            # 同一 md5 可能来自不同文件。把"这份证据跑的是哪个文件"记进证据，
            # seal 校验1 才判得出"跑的是不是要封的那一稿"。
            "body_path": str(chapter_path(book, chapter) or ""),
            "frozen": chapter in (load_cfg()["books"][book].get("frozen_chapters") or []),
            "tot": tot, "effective_p1": effective_p1, "verdict": verdict, "exit": code,
            "ran": len(rows), "declared": declared, "uncovered": uncovered,
            "unverified": unverified, "rows": rows}
    res["summary"] = build_summary(res)
    return res


def save_evidence(res: dict) -> Path:
    d = BOOKS / res["book"] / "evidence"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{res['book']}_第{res['chapter']:02d}章_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    f.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return f


def main() -> int:
    ap = argparse.ArgumentParser(description="统一闸门 runner（按书分流）")
    ap.add_argument("--book")
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--p2-max", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--coverage", action="store_true")
    ap.add_argument("--no-prune", action="store_true", help="跑完不自动瘦身证据（默认每章保留最近 2 份）")
    a = ap.parse_args()
    if a.list:
        list_books(); return 0
    if a.coverage:
        coverage(); return 0
    if not a.book or not a.chapter:
        print("用 --book <书> --chapter <N>，或 --list / --coverage"); return 2
    cfg = load_cfg()["books"]
    if a.book not in cfg:
        print(f"books.json 里没有这本书：{a.book}（现有：{'、'.join(cfg)}）"); return 2
    p2_max = a.p2_max if a.p2_max is not None else cfg[a.book].get("p2_max", 8)
    res = run(a.book, a.chapter, p2_max)
    ev = save_evidence(res)
    # 2026-11-25：证据自动瘦身（二阶：原来 prune 只是手动 CLI，实测书2 第1章积了 31 份）。
    # 每章留最近 2 份，旧的先进 evidence_archive/<书> 再删原件；
    # seal.find_evidence 已加归档兜底，所以瘦身不会让封版校验1 断粮。
    # --no-prune 留给"要留着历史证据比对"的场合。
    if not a.no_prune:
        import contextlib
        import io
        try:
            sys.path.insert(0, str(ENGINE))
            from prune_evidence import prune as _prune  # noqa: PLC0415
            with contextlib.redirect_stdout(io.StringIO()):
                _n = _prune(a.book, 2, True)
            if _n:
                print(f"[prune] 证据瘦身：移走 {_n} 份旧证据（每章留 2，原件进 evidence_archive）")
        except Exception as _e:  # noqa: BLE001
            print(f"[prune] 跳过（{type(_e).__name__}: {_e}）")
    # 证据四类归置（只把只写不读的 AUDIT 流水下放 evidence/audit/，其余只报告）
    try:
        import contextlib as _cl
        import io as _io
        sys.path.insert(0, str(ENGINE))
        from evidence_layout import run as _layout  # noqa: PLC0415
        with _cl.redirect_stdout(_io.StringIO()):
            _layout(a.book, True)
    except Exception:  # noqa: BLE001
        pass
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"=== 闸门 · {a.book} 第{a.chapter}章（{cfg[a.book]['gate_system']}）===")
        for r in res["rows"]:
            extra = ""
            if r.get("global_p2"):
                extra += f" 全书级P2={r['global_p2']}"
            if r.get("human_p2"):
                extra += f" 人判P2={r['human_p2']}"
            if r.get("nonblocking"):
                extra += " [自声明不阻塞→P2不计]"
            print(f"  {r['status']:8s} {r['tool']:24s} P0={r['p0']} P1={r['p1']} P2={r['p2']}{extra}")
        # P2 不压 P1（2026-11-24）：P1 就是真实硬伤数；P2 独立成清单交人审，
        # p2_max=20 只作极端量闸（超了单独拦，不伪装成 P1）。
        _ov = res['p2_over']
        _eff = res['effective_p1']
        _gatep2 = res.get('p2_gate', 0)
        print(f"\n合计 P0={res['tot']['p0']} P1={_eff} P2={res['tot']['p2']}"
              f"（P2上限{res['p2_max']}仅拦极端量，人判P2不计闸：计闸P2={_gatep2}"
              f"，单检查器封顶{res.get('p2_cap_per_check', 8)}"
              + (f"，超{_ov}已触发极端量闸" if _ov else "") + "）")
        for _n in res.get("noisy_checks") or []:
            print(f"  ! 检查器噪声：{_n['check']} 计闸 P2 {_n['count']} 条 > 封顶 {_n['cap']}，"
                  f"超出部分不计入量闸（该修检查器，不压章）")
        print(f"  P2独立清单（交人审）：本章P2={res['tot']['p2']}"
              f" / 全书级P2={res['tot'].get('global_p2', 0)}"
              f" / 其中人判P2={res['tot'].get('human_p2', 0)}")
        if res["uncovered"]:
            print(f"未覆盖 {len(res['uncovered'])} 项（没有脚本，这章这些项没查）："
                  f"{'、'.join(res['uncovered'])}")
        print(f"覆盖 {res['ran']}/{res['declared']}")
        print(f"结论：**{res['verdict']}** exit={res['exit']}")
        _sum = res.get("summary") or {}
        print(f"机读：blocking={_sum.get('blocking')} p0={_sum.get('p0')} p1={_sum.get('p1')} "
              f"p2={_sum.get('p2')} 阻断项={len(_sum.get('checks_blocking') or [])} "
              f"基础设施错误={len(_sum.get('infra_errors') or [])}")
        if res.get("frozen"):
            print(f"⚠ 第{a.chapter}章已冻结（{cfg[a.book].get('frozen_reason', '')}）"
                  f"—— 上面这份结果只归档，不作返修依据。")
        print(f"证据：{ev}")
    # 2026-11-25 闭环（用户要求「不靠 AI 自觉」）：过闸即回填确定性事实账。
    # continuity 的时间/地点/在场是正则从正文抽出的事实，可以自动写；
    # 伏笔状态是语义判断，仍只出候选、不自动改。
    # 无 db 的书只写 continuity，实体类回填返回 unverified 并明示。
    # 2026-11-26 解死锁（质检复检实测踩到）：回填原来只在 exit==0 时做，
    # 于是 P1>0 → 不回填 → continuity 空 → 5 项依赖检查永远 UNVER → 改完重跑还是 UNVER，
    # 永远拿不到跨章基准。回填是「这章写了什么」的事实账，不是合格奖章，与过不过无关。
    if chapter_path(a.book, a.chapter):
        cp = chapter_path(a.book, a.chapter)
        try:
            sys.path.insert(0, str(ENGINE))
            import backfill as _bf  # noqa: PLC0415
            txt = cp.read_text(encoding="utf-8")
            _r1 = _bf.backfill_continuity(a.book, a.chapter, txt, dry=False)
            _r2 = _bf.backfill_db_entities(a.book, a.chapter, txt, dry=False)
            _r4 = _bf.backfill_json_appear(a.book, a.chapter, txt, dry=False)
            # 2026-11-26：`entities=0` 会被读成「实体没抓到」，实际含义是「本章出现的实体
            # 章号已登记过、本次无变化」。两种含义必须分开报，否则人会把正常当故障。
            if _r2.get("unverified"):
                _estat = "无db·未回填"
            else:
                _n = len(_r2.get("touched", []))
                _estat = (f"更新{_n}条" if _n else "本章实体章号已登记·无变化（不是未抓到）")
            print(f"[backfill] continuity={'已写' if _r1.get('changed') else '无变化'}"
                  f"｜entities={_estat}"
                  f"｜items/locations={'无db·未回填' if _r4.get('unverified') else '已回填'}")
            if res.get("unverified"):
                print(f"       ↳ 本章首跑账空（{len(res['unverified'])} 项 UNVER），已回填；"
                      f"请重跑 gate 复验——approve 要求无 UNVER 项")
        except Exception as _e:  # noqa: BLE001
            print(f"[backfill] 跳过（{type(_e).__name__}: {_e}）")
    return res["exit"]


if __name__ == "__main__":
    sys.exit(main())
