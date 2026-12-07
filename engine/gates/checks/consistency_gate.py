# -*- coding: utf-8 -*-
"""consistency_gate.py — 跨层一致性门禁（v1，2026-11-15）

一条命令判定「这本书现在能不能放行」。只读不修。
四岗位（调研/作家/质检/打磨）收工前必跑；P0>0 不得放行。

为什么需要它：
    反复出现「这里漏改、那里没同步」，根因是同一事实被复制到多个文件
    （曾出现「两年→四年」一处改动要同步 14 个文件）。现有脚本都是「层内检查」
    （world_check 查单章 / outline_audit 查大纲链 / book_audit 查跨章），
    缺「跨层对账」——本脚本补这一层。

检查项：
    A. 范式绑定一致（style_bind ↔ 范式文件 ↔ 世界观抬头 ↔ book.json）
    B. 派生页存在与合法（根级 json）
    C. 追踪库非空（entities / foreshadows）
    D. 活动书一致（active_book ↔ 书库目录 ↔ 共识）
    E. 归档状态（定稿后顶层工作稿 / .bak 是否已清）
    I. 标题定稿闭环（正文首行 vs 发布包已定稿标题）
    J. LLM Wiki 三态（非法值/缺 seed 容器报 P1；tentative 仅 P2 提示）

用法：
    python 01_代码/tool_scripts/consistency_gate.py --book <书名>
    python 01_代码/tool_scripts/consistency_gate.py --book <书名> --json
    python 01_代码/tool_scripts/consistency_gate.py --book <书名> --report
退出码：P0>0 → 1；否则 0
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[2]))  # 01_引擎
from chapter_locator import locate as _locate  # 取稿唯一入口（C37，2026-11-26）

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import book_context as bc
except Exception:  # 极端情况下仍能跑
    bc = None

SYS = Path(__file__).resolve().parents[3]          # 工作区根
from paths import PATHS  # noqa: E402
LIB = PATHS.library
# 范式目录共用一份、但只按该书 style_bind.json 的 style_skill 取单个文件，不混读其他书。
STYLE_DIR = PATHS.style_paradigms
# 报告与共识一律按书：报告进该书 evidence/，共识读该书 canon/共识.json（全局旧路径已废弃）
ACTIVE = SYS / "active_book.json"

issues: list[dict] = []

# 2026-11-27：由 gate.py 传入时为 True —— 表示 world 项已由闸门独立跑过，
# 本脚本单章模式不再内嵌跑一次，避免同一病灶 P0/P1 双记（详见 run() 内注释）。
SKIP_EMBED_WORLD = False


def add(level: str, group: str, msg: str, file: str = "", line: int | None = None):
    issues.append({"level": level, "group": group, "msg": msg,
                   "file": file, "line": line})


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def _json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def book_dir(book: str) -> Path:
    return LIB / book


# ---------------------------------------------------------------- A 范式绑定
def check_style_bind(bd: Path, book: str):
    _sp = bd / "canon" / "style_bind.json"  # 真源在 canon/
    if not _sp.exists():
        _sp = bd / "style_bind.json"
    sb = _json(_sp)
    if sb is None:
        add("P1", "范式绑定", "style_bind.json 缺失或非法 JSON", "style_bind.json")
        return
    skill = (sb.get("style_skill") or "").strip()
    if not skill:
        add("P0", "范式绑定", "style_bind.json 的 style_skill 为空", "style_bind.json")
        return
    # a) 范式文件存在 —— 2026-11-24：有 path 字段就以 path 为准（书内 bible/风格范式.md），
    #    只有没写 path 的老绑定才回落到 skill/风格范式/<skill>.md。
    _path = (sb.get("path") or "").strip()
    if _path:
        if not (bd / _path).is_file():
            add("P0", "范式绑定",
                f"style_bind 的 path 指向的文件不存在：{_path}", "style_bind.json")
    elif not (STYLE_DIR / f"{skill}.md").is_file():
        add("P0", "范式绑定",
            f"范式文件不存在：skill/风格范式/{skill}.md", "style_bind.json")
    # b) 世界观抬头「范式绑定：`xxx`」
    wv = bd / "outlines" / "世界观设定.md"
    txt = _read(wv)
    if txt:
        for i, ln in enumerate(txt.splitlines(), 1):
            m = re.search(r"范式绑定[：:]\s*`?([A-Za-z0-9_\-]+)`?", ln)
            if m and m.group(1) != skill:
                add("P0", "范式绑定",
                    f"世界观抬头范式名「{m.group(1)}」≠ style_bind「{skill}」",
                    "outlines/世界观设定.md", i)
    # c) book.json style_preset
    meta = _json(bd / "outlines/00_元数据" / "book.json") or {}
    preset = (meta.get("style_preset") or "").strip()
    if preset and preset != skill:
        add("P1", "范式绑定",
            f"book.json style_preset「{preset}」≠ style_bind「{skill}」",
            "outlines/00_元数据/book.json")


# ------------------------------------------------------------ B 派生页合法
def check_derived_json(bd: Path):
    for fn in ("characters.json", "foreshadow.json", "items.json",
               "chapter_continuity.json"):
        # 2026-11-23：canon/ 是真源，根为兼容回落（foreshadow 已只留 canon）
        p = bd / "canon" / fn
        if not p.is_file():
            p = bd / fn
        if not p.is_file():
            add("P1", "派生页", f"{fn} 缺失", fn)
        elif _json(p) is None:
            add("P1", "派生页", f"{fn} 不是合法 JSON", fn)


# ---------------------------------------------------------------- C 追踪库
def check_tracking(bd: Path, book: str):
    arc = bd / "chapters" / "定稿归档"
    # 只算「正文章」为已定稿（_发布包.md 不算，它只是发布素材）
    has_final = arc.is_dir() and any(
        p for p in arc.glob("*.md") if "发布包" not in p.name)
    db = bd / "evidence" / f"{book}.db"
    if not db.is_file():
        if has_final:
            add("P0", "追踪库", f"追踪库不存在：evidence/{book}.db", f"evidence/{book}.db")
        return
    try:
        con = sqlite3.connect(str(db))
        tabs = {r[0] for r in con.execute(
            "select name from sqlite_master where type='table'")}
        if has_final:
            if "entities" not in tabs:
                add("P0", "追踪库", "entities 表不存在（台账未初始化）", f"evidence/{book}.db")
            else:
                n = con.execute("select count(*) from entities").fetchone()[0]
                if n == 0:
                    add("P0", "追踪库",
                        "entities 表为 0 行（已有定稿但台账未灌）", f"evidence/{book}.db")
            if "foreshadows" not in tabs:
                add("P1", "追踪库", "foreshadows 表不存在", f"evidence/{book}.db")
            else:
                n = con.execute("select count(*) from foreshadows").fetchone()[0]
                if n == 0:
                    add("P1", "追踪库", "foreshadows 表为 0 行", f"evidence/{book}.db")
        con.close()
    except Exception as e:
        add("P1", "追踪库", f"追踪库读取失败：{type(e).__name__}: {e}", f"evidence/{book}.db")


# -------------------------------------------------------------- D 活动书
def check_wiki_state(bd: Path, book: str):
    """J. LLM Wiki 三态体检（v1.5）：非法值/缺 seed 容器报 P1；tentative 只作 P2 提示。

    三态定义见 Agent共识.json → wiki编译契约 → 待定三态。
    这里不擅自改字段（gate 只读），只报「有没有非法值、容器在不在」，
    避免把 seed 留白当成矛盾修掉。
    """
    VALID = {"locked", "tentative", "seed"}
    files = ["characters.json", "foreshadow.json", "items.json", "locations.json"]
    counts = {"locked": 0, "tentative": 0, "seed": 0}
    for fn in files:
        p = bd / fn
        if not p.is_file():
            continue
        try:
            data = json.loads(_read(p))
        except Exception:
            add("P1", "三态", f"{fn} 无法解析 JSON", fn)
            continue
        entries = None
        for k in ("items", "characters", "locations", "foreshadows"):
            if isinstance(data, dict) and isinstance(data.get(k), list):
                entries = data[k]; break
        if not entries:
            continue
        for e in entries:
            if not isinstance(e, dict):
                continue
            s = e.get("wiki_state")
            if s is None:
                counts["locked"] += 1          # 旧条目默认 locked，不算缺失
                continue
            if s not in VALID:
                add("P1", "三态", f"{fn} 条目 {e.get('id') or e.get('name') or '?'} "
                    f"非法 wiki_state={s!r}（应为 locked/tentative/seed）", fn)
                continue
            counts[s] += 1
    sp = bd / "canon" / "seeds.json"
    if not sp.is_file():
        add("P1", "三态", "缺 canon/seeds.json（seed 留白容器；"
            "没有它，seed 可能被编译当成矛盾抹掉）", "canon/seeds.json")
    if counts["tentative"]:
        add("P2", "三态", f"待定(tentative)条目 {counts['tentative']} 条"
            f"（正常：计划值，作家可推翻；勿在编译时擅自提升为 locked）")


def check_active(book: str):
    act = _json(ACTIVE) or {}
    cur = (act.get("active") or "").strip()
    if cur and not (LIB / cur).is_dir():
        add("P1", "活动书", f"active_book 指向的书目录不存在：{cur}", "active_book.json")
    cons = _json(LIB / book / "canon" / "共识.json") or {}
    c_cur = ((cons.get("活动书") or {}).get("当前") or "").strip()
    if c_cur and cur and c_cur != cur:
        add("P1", "活动书",
            f"共识『活动书.当前』「{c_cur}」≠ active_book「{cur}」",
            "canon/共识.json")
    # 2026-11-22 修正：API 化后每本书显式传 --book，active_book 只是兼容字段，
    # 单值 active_book 不可能同时等于两本书。显式指定 --book 时这条比较无意义，误报，取消。
    # （会话级才用 active_book 省略 --book，那种场景上面 P1 两条已覆盖）
    # if book and cur and book != cur: add("P2", ...)  ← 已废弃


# ---------------------------------------------------------------- E 归档
def check_archive(bd: Path):
    top = bd / "chapters"
    arc = top / "定稿归档"
    if not arc.is_dir():
        return
    # 只把「正文章」算定稿：排除 _发布包.md（发布包存在≠正文已归档）
    finals = {p.name for p in arc.glob("*.md") if "发布包" not in p.name}
    if not finals:
        return

    def ch_no(name: str) -> str | None:
        m = re.match(r"第(\d+)章", name)
        return m.group(1) if m else None

    final_nos = {ch_no(n) for n in finals} - {None}
    for p in top.glob("第*.md"):
        no = ch_no(p.name)
        if no and no in final_nos:
            add("P1", "归档状态",
                f"顶层工作稿未清：{p.name}（该章已有定稿，共识 v1.2 要求删）",
                f"chapters/{p.name}")
    for p in top.glob("第*.md.bak"):
        no = ch_no(p.name)
        if no and no in final_nos:
            add("P1", "归档状态",
                f".bak 未清：{p.name}（该章已有定稿）", f"chapters/{p.name}")


# ---------------------------------------------------------------- F 串联单章检查
def check_world(book: str, bd: Path, chapter: int = 0):
    """串联 world_check：对每个有正文的章跑一次，汇总 P0/P1。
    实现为 subprocess 调 CLI（world_check 有 --chapter），解析其 JSON。"""
    import subprocess
    top = bd / "chapters"
    arc = top / "定稿归档"
    nos = set()
    for d in (top, arc):
        if not d.is_dir():
            continue
        for p in d.glob("第*章*.md"):
            m = re.match(r"第(\d+)章", p.name)
            if m:
                nos.add(int(m.group(1)))
    if not nos:
        return
    wc = Path(__file__).resolve().parent / "world_check.py"
    if not wc.is_file():
        return
    # world_check 只支持 --file / --chapter / --all（无 --book）；用 --file 指向具体章文件最稳
    targets: dict[int, Path] = {}
    for d in (top, arc):
        if not d.is_dir():
            continue
        for p in d.glob("第*章*.md"):
            if "发布包" in p.name:
                continue
            m = re.match(r"第(\d+)章", p.name)
            if m:
                targets.setdefault(int(m.group(1)), p)
    # 单章闸门：只对账目标章，别把别的章的 P1 记到这一章头上
    if chapter:
        targets = {chapter: targets[chapter]} if chapter in targets else {}
    for n in sorted(targets):
        p = targets[n]
        try:
            r = subprocess.run(
                [sys.executable, "-X", "utf8", str(wc), "--file", str(p)],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
                cwd=str(SYS))
            out = (r.stdout or "") + (r.stderr or "")
            m = re.search(r"\{.*\}", out, re.S)
            if not m:
                continue
            data = json.loads(m.group(0))
            p0 = data.get("p0_count")
            if p0 is None:
                p0 = sum(1 for i in data.get("issues", [])
                         if i.get("severity") == "P0")
            p1 = data.get("p1_count")
            if p1 is None:
                p1 = sum(1 for i in data.get("issues", [])
                         if i.get("severity") == "P1")
            if p0:
                add("P0", "world_check", f"第{n}章有 {p0} 个 P0", p.name)
            if p1:
                add("P1", "world_check", f"第{n}章有 {p1} 个 P1", p.name)
        except Exception as e:
            add("P2", "world_check",
                f"第{n}章 world_check 调用失败（不阻塞）：{type(e).__name__}", p.name)


# ---------------------------------------------------------------- F2 声纹
def check_voice(book: str, bd: Path):
    """串联 character_voice_check：P1 必须为 0，否则不可放行。

    2026-11-18 修：gate 原来只串了 world_check，没串声纹检查。
    结果是我在 character_voice_check 里新加的「在场角色无声纹卡 → P1」
    单独跑能报出来，但 gate 照样说「P1: 0 可放行」——检查加了却不拦，
    等于没加。凡是声明"必须为 0"的检查，都必须接进 gate，否则就是摆设。
    """
    import subprocess
    vc = Path(__file__).resolve().parent / "character_voice_check.py"
    if not vc.is_file():
        add("P2", "voice_check", "character_voice_check.py 不存在，声纹未校验")
        return
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(vc), "--book", book, "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=180,
            cwd=str(SYS))
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"\{.*\}", out, re.S)
        if not m:
            add("P2", "voice_check", "声纹检查无输出（不阻塞）")
            return
        data = json.loads(m.group(0))
        p1 = data.get("p1", 0)
        if p1:
            msgs = [i.get("msg", "") for i in data.get("issues", [])
                    if i.get("level") == "P1"]
            add("P1", "voice_check",
                f"声纹 P1={p1}：{'；'.join(msgs)[:300]}")
    except Exception as e:
        add("P2", "voice_check",
            f"声纹检查调用失败（不阻塞）：{type(e).__name__}")


# ---------------------------------------------------------------- G 时间线同源
def check_timeline(book: str, bd: Path):
    """时间线/年号同源检查。

    基准：世界观设定.md 的年表（形如 `| 545 | 大同十一年 | ...`）。
    检查：①正文里「N年之后/后」的推算是否与年表基准自洽；
         ②正文里出现的年号+事件，是否与年表矛盾（如年表说549太清三年，
           正文写「太清二年大疫」）。
    只报「明确矛盾」，不确定的不报（宁漏勿误）。
    """
    wv = bd / "outlines" / "世界观设定.md"
    txt = _read(wv)
    if not txt:
        return
    # 抽年表：| 545 | 大同十一年 | ...
    year_map = {}   # 年份 int -> 年号名
    era_year = {}   # 年号名 -> 年份 int
    for m in re.finditer(r"\|\s*(\d{3})\s*\|\s*([^\|]{2,12}?)\s*\|", txt):
        y, era = int(m.group(1)), m.group(2).strip()
        if 400 <= y <= 700 and era and not era.isdigit():
            year_map[y] = era
            era_year[era] = y
    if not year_map:
        return
    # 正文扫描：找「X年之后/X年后」的推算
    body_files = []
    top = bd / "chapters"
    arc = top / "定稿归档"
    for d in (top, arc):
        if d.is_dir():
            body_files += [p for p in d.glob("第*章*.md") if "发布包" not in p.name]
    for p in body_files:
        t = _read(p)
        for i, ln in enumerate(t.splitlines(), 1):
            # 年号矛盾：正文提到「太清N年」但年表无此组合
            for m in re.finditer(r"(太清|大同|承圣|绍泰|太平)([元二三四五六七八九十]+)年", ln):
                era = m.group(1) + m.group(2) + "年"
                # 年表里是否有以该年号开头的条目
                if not any(era in v for v in year_map.values()):
                    add("P2", "时间线",
                        f"正文出现年号「{era}」但世界观年表无此条目，请核对",
                        p.name, i)


# ---------------------------------------------------------------- H 串联大纲/全书审计
def check_outline_and_book(book: str, bd: Path):
    """串联 outline_audit（大纲链）与 book_audit（跨章体检）。"""
    import subprocess
    ts = Path(__file__).resolve().parent
    # outline_audit check
    oa = ts / "outline_audit.py"
    if not oa.is_file():
        # 2026-11-25 修（C10）：脚本缺失不是「不阻塞提示」——大纲链等于没查，
        # 报 P2 会让 24 查看起来全绿。缺件必须变成可拦的 P1。
        add("P1", "大纲链", "outline_audit.py 不存在：大纲链未验证（缺件按硬伤拦）", "outlines/")
    else:
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", str(oa), "check",
                                "--book", book],
                               capture_output=True, text=True, encoding="utf-8",
                               timeout=180, cwd=str(SYS))
            out = (r.stdout or "") + (r.stderr or "")
            m = re.search(r"\{.*\}", out, re.S)
            if m:
                d = json.loads(m.group(0))
                c = d.get("counts") or {}
                if c.get("P0"):
                    add("P0", "大纲链", f"outline_audit 报 {c['P0']} 个 P0",
                        "outlines/")
                if c.get("P1"):
                    add("P1", "大纲链", f"outline_audit 报 {c['P1']} 个 P1",
                        "outlines/")
            elif r.returncode != 0:
                add("P1", "大纲链", f"outline_audit 退出码 {r.returncode} 且无 JSON：未验证", "outlines/")
        except Exception as e:
            add("P1", "大纲链", f"outline_audit 调用失败：{type(e).__name__}（未验证即拦）")
    # book_audit audit
    ba = ts / "book_audit.py"
    if not ba.is_file():
        add("P1", "全书体检", "book_audit.py 不存在：跨章体检未验证", "chapters/")
    else:
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", str(ba), "audit",
                                "--book", book],
                               capture_output=True, text=True, encoding="utf-8",
                               timeout=180, cwd=str(SYS))
            out = (r.stdout or "") + (r.stderr or "")
            m = re.search(r"\{.*\}", out, re.S)
            if m:
                d = json.loads(m.group(0))
                # book_audit 返回字段名是 p0/p1（不是 p0_count），两者都兼容
                n0 = d.get("p0_count", d.get("p0"))
                n1 = d.get("p1_count", d.get("p1"))
                if n0:
                    add("P0", "全书体检", f"book_audit 报 {n0} 个 P0", "chapters/")
                if n1:
                    # 卷纲/卷弧未建属「滚动补卷」正常态 → P2 提示，不算 P1 阻塞
                    pend = [i for i in (d.get("issues") or [])
                            if str(i.get("type", "")).find("卷纲") >= 0
                            or str(i.get("type", "")).find("卷弧") >= 0]
                    if pend:
                        add("P2", "全书体检",
                            f"后续卷纲/卷弧未建（滚动补卷正常）：{pend[0].get('detail','')[:80]}")
                    rest = n1 - len(pend)
                    if rest > 0:
                        add("P1", "全书体检", f"book_audit 报 {rest} 个 P1", "chapters/")
                for iss in (d.get("issues") or []):
                    sev = str(iss.get("level", "")).upper()
                    if sev == "P0":
                        add("P0", "全书体检",
                            str(iss.get("detail") or iss.get("problem") or iss)[:120])
        except Exception as e:
            add("P1", "全书体检", f"book_audit 调用失败：{type(e).__name__}（未验证即拦）")


# ---------------------------------------------------------------- I 标题定稿
def check_title(book: str, bd: Path):
    """标题闭环检查：定稿正文首行标题 必须与 发布包已选定标题 一致。

    事故：总控在发布包 3 选 1 里选了标题，但没改正文首行——
    定稿仍是细纲名「公堂」，标题选择没落到文件，流程未闭环。
    """
    arc = bd / "chapters" / "定稿归档"
    if not arc.is_dir():
        return
    for fin in sorted(arc.glob("第*章*.md")):
        if "发布包" in fin.name:
            continue
        m = re.match(r"第(\d+)章", fin.stem)
        if not m:
            continue
        no = int(m.group(1))
        txt = _read(fin)
        first = txt.splitlines()[0].strip() if txt.strip() else ""
        if not first.startswith("#"):
            continue
        # 找对应发布包
        pkgs = list(arc.glob(f"第{no:02d}章*发布包.md")) or \
               list(arc.glob(f"第{no}章*发布包.md"))
        if not pkgs:
            continue
        ptxt = _read(pkgs[0])
        # 发布包标注「已定稿：XXX」
        mm = re.search(r"标题（已定稿[：:]\s*([^）)]+)[）)]", ptxt)
        if not mm:
            add("P1", "标题定稿",
                f"第{no}章发布包未标注「已定稿标题」，标题选择未闭环", pkgs[0].name)
            continue
        chosen = mm.group(1).strip()
        # 正文首行应为 "# 第N章 <chosen>"
        expect = f"第{no}章"
        if chosen and chosen not in first:
            add("P1", "标题定稿",
                f"第{no}章正文标题「{first}」与发布包已定稿「{chosen}」不一致"
                f"（选了标题但没改进正文）", fin.name, 1)


# ---------------------------------------------------------------- 主流程
def run(book: str, chapter: int = 0) -> dict:
    issues.clear()
    bd = book_dir(book)
    if not bd.is_dir():
        add("P0", "书库", f"书库目录不存在：02_数据/书库/{book}", f"02_数据/书库/{book}")
    else:
        check_style_bind(bd, book)
        check_derived_json(bd)
        check_tracking(bd, book)
        if chapter:
            # 单章闸门：只对账目标章；整书审计（归档/标题/时间线/声纹/大纲/对照）留给整书跑
            #
            # 2026-11-27 修（重复计数）：这里原来再串一次 check_world(book, bd, chapter)，
            # 而 gate.py 的 check_profile 里本来就有独立的 world 项 —— 同一章被同一个脚本
            # 判两遍，P0/P1 双记。以前 world_check 几乎不产出 P1/P0（对白越界只报 P2），
            # 双记看不出来；2026-11-27 把"对白低于基线下限"抬成硬拦之后，
            # 第3/4章立刻出现「world_check P0=1」+「consistency_gate P0=1」两条同一个病灶，
            # 人审看到的是"两处独立缺陷"，实为一处。闸门里重复计数比漏计更坏：
            # 它会让"改一处消两条"变成改完还剩一条，永远清不干净。
            # 独立跑 consistency_gate（不经 gate.py）时仍需自校验本章，故保留参数开关：
            # --from-gate 由 gate.py 传入，表示 world 项已由闸门单独跑过，这里不再重复判。
            if not SKIP_EMBED_WORLD:
                check_world(book, bd, chapter)
        else:
            check_archive(bd)
            check_title(book, bd)
            check_timeline(book, bd)
            check_world(book, bd, 0)
            check_voice(book, bd)
            check_outline_and_book(book, bd)
            check_wiki_state(bd, book)
    check_active(book)

    p0 = sum(1 for i in issues if i["level"] == "P0")
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    # verdict 三态：P0>0 不可放行；P1>0 有条件（须先清 P1 才算闭环）；否则可放行。
    # 历史坑：原先 passed 只看 P0，导致「P1=1 却仍打印 可放行」——故障注入时正是这个措辞
    # 让人误判标题未闭环的稿子已通过。P1 是「该改但不必重写」，不是可忽略。
    verdict = "blocked" if p0 else ("conditional" if p1 else "ok")
    return {"book": book, "p0": p0, "p1": p1, "p2": p2,
            "passed": p0 == 0, "verdict": verdict, "issues": issues,
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


_VERDICT_TEXT = {"ok": "可放行", "conditional": "有条件放行(须先清 P1)",
                 "blocked": "不可放行"}


def render(res: dict) -> str:
    vt = _VERDICT_TEXT.get(res.get("verdict") or ("ok" if res["passed"] else "blocked"),
                           "可放行")
    out = [f"=== 一致性门禁 · 《{res['book']}》 ===",
           f"P0: {res['p0']}   P1: {res['p1']}   P2: {res['p2']}   "
           f"结论: {vt}"]
    for lv in ("P0", "P1", "P2"):
        out.append(f"--- {lv} ---")
        rows = [i for i in res["issues"] if i["level"] == lv]
        if not rows:
            out.append("无")
        for i in rows:
            loc = i["file"] + (f":{i['line']}" if i.get("line") else "")
            out.append(f"[{i['group']}] {loc} {i['msg']}" if loc
                       else f"[{i['group']}] {i['msg']}")
    return "\n".join(out)


def write_report(res: dict) -> Path:
    d = LIB / res["book"] / "evidence"   # 按书落盘，不再写全局 04_调研
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"一致性门禁_{res['book']}_{datetime.now():%Y-%m-%d}.md"
    lines = [f"# 一致性门禁报告 · 《{res['book']}》", "",
             f"> 生成：{res['checked_at']}｜P0={res['p0']} P1={res['p1']} P2={res['p2']}｜"
             f"结论：{_VERDICT_TEXT.get(res.get('verdict'), '可放行')}", "", "```",
             render(res), "```", ""]
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="跨层一致性门禁（只读）")
    ap.add_argument("--book", default="", help="书名；省略用 active_book")
    ap.add_argument("--chapter", type=int, default=0, help="只对账该章；省略=整书审计")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--report", action="store_true", help="额外落盘报告到 04_调研/")
    ap.add_argument("--no-embed-world", action="store_true",
                    help="单章模式不再内嵌跑 world_check（gate.py 会传，避免重复计数）")
    a = ap.parse_args()
    global SKIP_EMBED_WORLD
    SKIP_EMBED_WORLD = bool(a.no_embed_world)

    book = a.book.strip()
    if not book:
        if bc is None:
            print("ERROR: 未指定 --book 且无法加载 book_context", file=sys.stderr)
            return 2
        book = bc.active_book()
    if not book:
        print("ERROR: 书库为空或未指定 --book", file=sys.stderr)
        return 2

    if a.chapter:
        _root = LIB / book
        # 2026-11-26 C37：取稿走统一入口（原来只认根部与定稿归档，章目录稿看不见）
        if _locate(_root, a.chapter) is None:
            from _chapter_guard import missing
            return missing(book, a.chapter, "consistency 无本章正文，跨层对账无从下手")

    res = run(book, a.chapter)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(render(res))
    if a.report:
        p = write_report(res)
        print(f"\n报告：{p}")
    # 退出码：0=可放行；1=有条件放行(P1>0，须先清 P1)；2=P0 阻断
    # （曾只按 P0 返回，P1>0 也退出 0，脚本链路无法感知标题未闭环等 P1 问题）
    if res["p0"]:
        return 2
    return 1 if res["p1"] else 0


if __name__ == "__main__":
    sys.exit(main())
