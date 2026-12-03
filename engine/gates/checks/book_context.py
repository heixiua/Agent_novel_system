# -*- coding: utf-8 -*-
"""
book_context.py — 多书系统唯一入口（2026-11-07 闭环地基）

原则（借鉴 awesome-novel-agent「单一状态源」+ StoryMemory「按书键控」）：
    「当前是哪本书、数据放在哪」只许问本模块。
    以前 38 处「九曲锈河」写死在 13 个脚本里，开新书=全仓库手术。

每本书自包含（可整目录拷贝/备份，多书并行互不污染）：
    书库/<书名>/
        outlines/00_元数据/book.json            书名、题材、主角、创建时间
        outlines/                  总纲、卷纲、细纲_第NN章.md、调研笔记
        chapters/ 及 chapters/定稿归档/    草稿与最终定稿
        canon/                      facts.db、chroma_store/、style_locks/*.md
        canon/rules.json              书专属规则（叠加在 style_rules.py 通用层上）
        .agent/status.md                进度状态（断档失忆的解药）

活动书登记表：repo/active_book.json（2026-11 扁平化，取消 01_当前主线_Hermes 层）

规则分层：
    style_rules.py  —— 跨书通用（AI 腔模板句、连接词密度、情感总结句式）
    rules.json      —— 书专属（主角代词、世界观黑名单、境界表、女角名单、
                       power_rules_md 能力铁律注入块）
    load_rules()    —— 合并两层，产出 world_check 期待的形状

CLI：
    python book_context.py list
    python book_context.py show
    python book_context.py set <书名>
    python book_context.py status [--refresh]
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

HERMES_ROOT = Path(__file__).resolve().parents[3]
# 2026-11-11 仓库合并校验：
# 原来是 repo/01_代码/tool_scripts/ → parent.parent = repo/
# 现在扁平化成 01_代码/tool_scripts/ 直接在项目根 → parent.parent = 项目根
# 两者都指向「含 书库/ 的那一层」（codex_api_config.yaml 已废弃删除），所以表达式不用改，
# 但加一个自愈：如果算出来那层没有 书库/ 且上一级有，就上溯一级。
if not (HERMES_ROOT / "书库").is_dir() and (HERMES_ROOT.parent / "书库").is_dir():
    HERMES_ROOT = HERMES_ROOT.parent
LIBRARY_DIR = HERMES_ROOT / "02_书库"
REGISTRY_PATH = HERMES_ROOT / "active_book.json"

_BOOK_DIRS = ("outlines/00_元数据", "outlines", "chapters",
              "chapters/定稿归档", "canon", "canon/style_locks",
              "canon", ".agent")


# ── 活动书 ────────────────────────────────────────────────
def list_books() -> List[str]:
    """书库里所有书的名字。

    过滤规则（2026-11-11 加固）：
    - 下划线开头 → 内部目录（_deleted 回收站、_none_ 占位）
    - 已知系统目录名 → 绝不能当书（曾经 05_追踪库 被误当书，
      导致 active_book 返回它、tracking_db_path 又往里建目录，自激循环）
    """
    if not LIBRARY_DIR.is_dir():
        return []
    SYSTEM_DIRS = {"evidence", "canon", "chapters", "outlines",
                   "outlines/00_元数据", "canon", "_deleted", "_none_"}
    return sorted(
        d.name for d in LIBRARY_DIR.iterdir()
        if d.is_dir()
        and not d.name.startswith("_")
        and d.name not in SYSTEM_DIRS
        # 真正的书一定带 outlines/00_元数据/book.json（幽灵目录没有）
        and (d / "outlines/00_元数据" / "book.json").exists()
    )


def active_book() -> str:
    """当前活动书。

    自愈规则（2026-11 加）：登记表里指的书如果已经不存在（目录被删、
    或测试残留指向了临时书），不要直接报错——静默改选书库里第一本并
    重写登记表。否则一个过期指针会让所有脚本集体报「书库为空」。

    实测过这个坑：跑测试建了几本临时书又删掉目录，active_book.json 还
    指着已删的名字，于是 ping/status 全部失败。
    """
    books = list_books()

    if REGISTRY_PATH.exists():
        try:
            name = json.loads(REGISTRY_PATH.read_text(encoding="utf-8")).get("active", "")
        except (json.JSONDecodeError, OSError):
            name = ""
        if name and (LIBRARY_DIR / name).is_dir():
            return name
        # 指针失效：自愈
        if books:
            try:
                set_active(books[0])
            except OSError:
                pass
            return books[0]

    if len(books) == 1:
        return books[0]
    if not books:
        # 2026-11-11：书库为空是**正常状态**（新建项目就是空的），不该抛异常。
        # 以前这里 raise RuntimeError，导致 status/chapters/outline-state/world/
        # facts/health/logs-index/read-outline 等 7 个 action 在空库时全崩，
        # 前端把 Python traceback（含 spawn 命令行）当错误文字渲染到界面顶部，
        # 用户看到一大段 "spawn D:\...\python.exe ENDENT" 的噪音。
        # 现在返回空串，调用方按空书名走「空状态」分支。
        return ""
    # 有多本书但登记表缺失：仍然抛（这是真配置问题，需要用户指定）
    raise RuntimeError(
        f"书库里有多本书 {books} 但 active_book.json 缺失，"
        f"运行: python book_context.py set <书名>")




def safe_active_book(name: Optional[str] = None) -> tuple:
    """取活动书，**不抛异常**。返回 (书名 or None, 是否成功)。

    2026-11-11：书库为空是正常状态（新建项目时就是空的），
    不该让每个 action 都抛 RuntimeError 把 traceback 甩到界面上。
    调用方拿到 (None, False) 就返回 {ok:true, empty:true}。
    """
    if name:
        return (name, (LIBRARY_DIR / name).is_dir())
    try:
        n = active_book()
        return (n, True)
    except Exception:
        # 退一步：书库里有书就用第一本
        try:
            books = list_books()
            if books:
                return (books[0], True)
        except Exception:
            pass
        return (None, False)

def set_active(name: str) -> None:
    if not (LIBRARY_DIR / name).is_dir():
        raise FileNotFoundError(f"书库/{name} 不存在")
    REGISTRY_PATH.write_text(
        json.dumps({"active": name, "switched_at": datetime.now().isoformat()},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")


# ── 路径解析（唯一入口）──────────────────────────────────
def book_root(name: Optional[str] = None) -> Path:
    """某本书的根目录。

    2026-11-11：空书名不再回退到 active_book()（那会与 tracking_db_path
    形成自激循环），直接返回一个不存在的占位路径。
    """
    if not name:
        name = active_book()
    if not name:
        return LIBRARY_DIR / "_none_"
    return LIBRARY_DIR / name


def outline_dir(name: Optional[str] = None) -> Path:
    return book_root(name) / "outlines"


def chapters_dir(name: Optional[str] = None) -> Path:
    return book_root(name) / "chapters"


def volume_outline_path(name: Optional[str] = None, volume: int = 1) -> Path:
    """某卷卷纲文件：outlines/卷纲_第{N}卷.md

    2026-11-11 修：界面「卷纲未存」误报。
    根因不是文件没写，是这里（以及 novel_api 的 action_outline_state /
    action_read_outline）还在用单卷时代的旧文件名 `卷一_卷纲_前10章.md`。
    多卷改造后调研写的是 `卷纲_第{N}卷.md`，旧名永远不存在 → hasVolume 恒 false。
    """
    return outline_dir(name) / f"卷纲_第{int(volume)}卷.md"


def arc_paths(name: Optional[str] = None) -> List[Path]:
    """全部卷弧文件（按卷号升序）：outlines/卷弧_第{N}卷.md"""
    d = outline_dir(name)
    if not d.exists():
        return []

    def _num(p: Path) -> int:
        m = re.search(r"第(\d+)卷", p.stem)
        return int(m.group(1)) if m else 0

    return sorted(d.glob("卷弧_第*卷.md"), key=_num)


def has_volume_outline(name: Optional[str] = None) -> bool:
    """是否至少存了一卷卷纲。

    兼容两种命名：
      新：卷纲_第{N}卷.md（多卷，调研产出）
      旧：卷一_卷纲_前10章.md（单卷时代，别再为新书生成这种名字）
    """
    d = outline_dir(name)
    if not d.exists():
        return False
    if any(d.glob("卷纲_第*卷.md")):
        return True
    return (d / "卷一_卷纲_前10章.md").exists()


def archive_dir(name: Optional[str] = None) -> Path:
    return chapters_dir(name) / "定稿归档"


def worldview_path(name: Optional[str] = None) -> Path:
    """世界观设定文档（2026-11 新增，2026-11-09 修）。

    位置：书库/<书>/01_大纲与规划/世界观设定.md

    为什么在「大纲与规划」而不是「记忆库」：
      世界观是**人写的上层约束**（生成正文时要遵循它），
      记忆库是**从正文里提取出来的**（正文的产物）。性质相反。

    ⚠️ 2026-11-09 修：原来这里在新书缺世界观设定.md 时会回退读
       _legacy/worldbuilding_output/终版_卷一设定.md（旧《九曲锈河》v2.0
       设定：金阙市/神骨/钝化/七阶）。实测开《剑悬诸天》后 load_worldview()
       返回的是旧书设定 —— 直接串书。多书时代绝不能跨书回退：每本书
       只读自己目录下的世界观设定.md，缺了就返回空（调用方已有告警）。
       世界观设定.md 由 outline_pipeline.step_world_bible 在采用总纲后生成。
    """
    return outline_dir(name) / "世界观设定.md"


def load_worldview(name: Optional[str] = None) -> str:
    """读世界观设定全文；没有就返回空串（调用方自己决定怎么降级）。"""
    p = worldview_path(name)
    try:
        if p.exists():
            return p.read_text(encoding="utf-8")
    except OSError:
        pass
    return ""


def memory_dir(name: Optional[str] = None) -> Path:
    return book_root(name) / "canon"


def facts_db_path(name: Optional[str] = None) -> Path:
    return memory_dir(name) / "facts.db"


def chroma_path(name: Optional[str] = None) -> Path:
    return memory_dir(name) / "chroma_store"


def style_locks_dir(name: Optional[str] = None) -> Path:
    return memory_dir(name) / "style_locks"


def rules_path(name: Optional[str] = None) -> Path:
    return book_root(name) / "canon" / "rules.json"


def status_path(name: Optional[str] = None) -> Path:
    return book_root(name) / ".agent" / "status.md"


def meta_path(name: Optional[str] = None) -> Path:
    return book_root(name) / "outlines/00_元数据" / "book.json"


def book_meta(name: Optional[str] = None) -> Dict[str, Any]:
    p = meta_path(name)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"name": name or active_book()}


def tracking_db_path(name: Optional[str] = None) -> Path:
    """追踪库路径。

    2026-11 重构：从「HERMES_ROOT/tracking_db/<书>.db」搬到
    「书库/<书>/05_追踪库/<书>.db」—— 每本书完全自包含，删书
    = 删一个目录（之前 tracking_db 在外面，删书删不干净）。

    兼容旧位置：新路径不存在但旧路径存在时返回旧路径，这样迁移
    过程中（或还没跑迁移的机器）不会突然读不到库。
    """
    name = name or active_book()
    if not name:
        # 2026-11-11 修：空书名时不能走下面的 book_root(name) ——
        # 那会用空名拼出 书库/ 本身，再 mkdir 造出 书库/05_追踪库 这种
        # 幽灵目录，然后 list_books() 把它当成一本书，形成自激循环
        # （active_book → list_books → 幽灵书 → book_root 又建目录）。
        # 返回一个不存在的占位路径，调用方看到 .exists()==False 会走空状态。
        return LIBRARY_DIR / "_none_" / "_none_.db"
    new = book_root(name) / "evidence" / f"{name}.db"
    if new.exists():
        return new
    old = HERMES_ROOT / "tracking_db" / f"{name}.db"
    if old.exists():
        return old
    # 都不存在：返回新位置，并**主动建父目录**。
    #
    # 2026-11-10 修：原来只注释「让调用方按需创建」，但调用方（tracking_system）
    # 直接 sqlite3.connect(路径)，父目录不存在时抛
    # 「unable to open database file」—— 追踪数据（人物/伏笔/物品）全部丢失。
    # 作家会话实测第1章跑完后 05_追踪库 目录不存在、facts.db 0 行。
    # 这里建目录不建文件：空库由 sqlite3.connect 自己生成，避免造无表空壳。
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return new


# ── 规则合并 ─────────────────────────────────────────────
def load_rules(name: Optional[str] = None) -> Dict[str, Any]:
    """通用层(style_rules.DEFAULT_RULES) + 书层(rules.json) 合并。

    书层键值直接覆盖同名键；characters/worldview/style/combat 做浅合并。
    额外透传键：realm_order / high_realm_pattern / female_names /
    power_rules_md / protagonist_name。
    """
    try:
        from style_rules import DEFAULT_RULES
        rules: Dict[str, Any] = json.loads(json.dumps(DEFAULT_RULES))  # 深拷贝
    except Exception:
        rules = {}

    p = rules_path(name)
    book_rules = {}
    if p.exists():
        book_rules = json.loads(p.read_text(encoding="utf-8"))
        for key, val in book_rules.items():
            if isinstance(val, dict) and isinstance(rules.get(key), dict):
                rules[key] = {**rules[key], **val}
            else:
                rules[key] = val

    # 2026-11-09 去硬编码：style_rules.DEFAULT_RULES 里的 imagery.words 是
    # 旧《九曲锈河》的（糖纸/豆浆/虎口…）。新书若不覆盖，质检门禁会拿旧书
    # 意象表去套新书正文（假警报 + 真意象不设防）。这里按当前书动态重建：
    # 书层 rules.json 显式给了 imagery.words 就用它，否则从世界观设定抽。
    explicit = (book_rules.get("imagery") or {}).get("words") if isinstance(book_rules.get("imagery"), dict) else None
    if not explicit:
        try:
            import book_profile
            words = book_profile.load_profile(name).get("imagery", []) or []
            cfg = dict(rules.get("imagery") or {})
            cfg["words"] = words   # 空列表 = 关闭意象打卡检查（check_imagery 会直接返回）
            rules["imagery"] = cfg
        except Exception:
            pass
    return rules


def book_from_path(path: Any) -> Optional[str]:
    """从任意文件路径反推它属于哪本书（在 书库/<名>/ 之下就返回 <名>）。

    用途：world_check --file "…/书库/乙书/02_正文/第01章.md" 时，
    规则必须跟着这个文件走，而不是跟着 active_book 走——否则检查甲书的
    规则去套乙书的正文，全是假警报。
    """
    try:
        p = Path(path).resolve()
    except Exception:
        return None
    try:
        rel = p.relative_to(LIBRARY_DIR.resolve())
    except ValueError:
        return None
    parts = rel.parts
    return parts[0] if parts else None


# ── 骨架创建 ─────────────────────────────────────────────
def ensure_skeleton(name: str) -> Path:
    root = LIBRARY_DIR / name
    for d in _BOOK_DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    return root


# ── 进度状态 ─────────────────────────────────────────────
def latest_chapter(name: Optional[str] = None) -> int:
    """最大章号（从文件名 第NN章 解析）：定稿归档 + 草稿区都算。

    2026-11-11 修：原来写成
        d = archive_dir(name)
        if not d.is_dir(): return 0     ← 归档目录不存在就直接返回 0
    但「还没归档过任何一章」是常态（新建书、刚写几章都还没归档），
    结果 latest_chapter 永远 0，界面上「最新章：0 / 下一章：1」永不前进，
    即使书里已经有 3 章正文。现在归档目录缺失时跳过它，继续统计草稿区。
    """
    import re
    best = 0
    d = archive_dir(name)
    if d.is_dir():
        for f in d.iterdir():
            m = re.search(r"第(\d{1,3})章", f.stem)
            if m:
                best = max(best, int(m.group(1)))
    # 草稿区也算（未归档但已写）
    cd = chapters_dir(name)
    if cd.is_dir():
        for f in cd.glob("第*章*.md"):
            m = re.search(r"第(\d{1,3})章", f.stem)
            if m:
                best = max(best, int(m.group(1)))
    return best


def refresh_status(name: Optional[str] = None) -> Path:
    """从各数据库现算进度，重写 .agent/status.md。全部只读，随时可跑。"""
    import sqlite3
    name = name or active_book()
    ch = latest_chapter(name)

    facts_n, facts_cur = 0, 0
    fp = facts_db_path(name)
    if fp.exists():
        c = sqlite3.connect(fp)
        facts_n = c.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        facts_cur = c.execute(
            "SELECT COUNT(*) FROM facts WHERE is_current=1").fetchone()[0]
        c.close()

    ent_n, fs_rows = 0, []
    tp = tracking_db_path(name)
    if tp.exists():
        c = sqlite3.connect(tp)
        c.row_factory = sqlite3.Row
        try:
            ent_n = c.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
            for r in c.execute(
                    "SELECT code, content, status, mentioned, planted_chapter "
                    "FROM foreshadows WHERE status NOT IN ('resolved','abandoned')"):
                # mentioned 是文本（逗号分隔章号）也可能是数字，统一取最大章号
                raw = r["mentioned"]
                last = r["planted_chapter"] or 0
                if isinstance(raw, int):
                    last = max(last, raw)
                elif raw:
                    for tok in str(raw).replace("，", ",").split(","):
                        tok = tok.strip()
                        if tok.isdigit():
                            last = max(last, int(tok))
                gap = ch - last
                risk = ("🔴高" if gap >= 15 else
                        "🟡中" if gap >= 8 else
                        "🟢低" if gap <= 3 else "⚪常规")
                fs_rows.append((r["code"] or "?", r["content"][:40],
                                r["status"], gap, risk))
        except sqlite3.OperationalError:
            pass
        c.close()

    meta = book_meta(name)
    lines = [
        f"# 《{name}》进度状态",
        "",
        f"> 机器现算于 {datetime.now().strftime('%Y-%m-%d %H:%M')}，"
        "任何脚本/会话/人都读这份。断档后先看这里。",
        "",
        f"- 题材：{meta.get('genre', '未填')}｜主角：{meta.get('protagonist', '未填')}",
        f"- **进度：已定稿 {ch} 章**（下一步：第 {ch + 1} 章）" if ch
        else "- **进度：0 章**（正文未开写；前置大纲以 outlines/ 为准，作家按总纲_定稿出细纲）",
        f"- 事实库：{facts_n} 条（现行 {facts_cur}）｜追踪实体：{ent_n} 个",
        "",
    ]
    if fs_rows:
        lines.append("## 未回收伏笔（按晾着的章数排序）")
        lines.append("")
        total_fs = len(fs_rows)
        shown = sorted(fs_rows, key=lambda x: -x[3])
        # 全量显示（曾用 [:12] 截断，导致 F013-F018 不可见、误判「伏笔可控」）
        for fid, content, status, gap, risk in shown:
            lines.append(f"- {risk} {fid}［{status}，晾 {gap} 章］{content}")
        if total_fs > 20:
            lines.append("")
            lines.append(f"> 共 {total_fs} 条未回收伏笔（已全量列出）。"
                         f"超过 10 条警戒线时请优先安排回收。")
        lines.append("")
    todos = meta.get("pending_decisions", [])
    if todos:
        lines.append("## 待人工裁决")
        lines.extend(f"- [ ] {t}" for t in todos)
        lines.append("")
    p = status_path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


# ── CLI ─────────────────────────────────────────────────
def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    ap = argparse.ArgumentParser(description="多书上下文管理")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list")
    sub.add_parser("show")
    sp = sub.add_parser("set"); sp.add_argument("name")
    st = sub.add_parser("status"); st.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    if args.cmd == "set":
        set_active(args.name)
        print(f"活动书 → {args.name}")
        return 0
    if args.cmd == "status":
        name = active_book()
        p = refresh_status(name)
        print(p.read_text(encoding="utf-8"))
        return 0
    if args.cmd == "show":
        name = active_book()
        print(f"活动书: {name}")
        for fn in (book_root, outline_dir, chapters_dir, archive_dir,
                   memory_dir, facts_db_path, style_locks_dir, rules_path,
                   status_path, tracking_db_path):
            print(f"  {fn.__name__}: {fn()}")
        return 0
    # 默认 list
    cur = active_book() if REGISTRY_PATH.exists() else None
    for b in list_books():
        print(f"{'*' if b == cur else ' '} {b}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
