# -*- coding: utf-8 -*-
"""book_snapshot.py — 资产注入器（架构纠偏 · 2026-11-11）

## 这个模块要解决的问题

旧架构：工坊插件里跑 subprocess 调 API，自己拉起 agent 串行接力 →
上下文越滚越长、任一环慢就整体超时、失败无降级。

新架构（见 novel-agent-kit/03-architecture/架构纠偏说明.md）：
**工坊不发起任何 LLM 请求。** 它只做三件事：
  ① 书籍资产持久化
  ② 可视化视图
  ③ 资产注入器 ← 本模块

会话（作家/调研/质检）通过本模块**按需读取**本书资产，
读完在会话自己的上下文里推理，推理完把变更写回文件。

## 核心契约

- 本模块**不调任何 LLM**，只读写本地文件
- 读出来的东西是「本轮快照」，用完即弃，不写全局记忆
- 写回通过 save_* 系列，只写本地文件

## 用法（会话里直接调）

    from book_snapshot import load_book_snapshot, save_foreshadow, save_character_state

    snap = load_book_snapshot("BK-001", chapter_no=45)
    # snap["worldbook"] / snap["characters"] / snap["foreshadow"] /
    # snap["style_skill"] / snap["card"] / snap["prev_ending"]
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

def _style_dir() -> Path:
    """风格范式所在目录。

    2026-11-11 A 方案：从 02_数据/style_skill/ 挪到 03_协作/会话装填/skill/风格范式/。
    理由：风格范式本质是「给会话注入的说明书」，不该混在书的数据里。

    这里按顺序找，兼容两者（迁移期可能有旧位置）：
      1. 03_协作/会话装填/skill/风格范式/   ← 当前正确位置
      2. 02_数据/style_skill/                ← 旧位置（已不存在，兜底）
    """
    try:
        cand = bc.HERMES_ROOT / "03_协作" / "会话装填" / "skill" / "风格范式"
        if cand.is_dir():
            return cand
    except Exception:
        pass
    try:
        legacy = _workspace_root() / "style_skill"
        if legacy.is_dir():
            return legacy
    except Exception:
        pass
    # 都不存在：返回正确位置（调用方会判文件存在性）
    try:
        return bc.HERMES_ROOT / "03_协作" / "会话装填" / "skill" / "风格范式"
    except Exception:
        return Path(__file__).resolve().parents[2] / "03_协作" / "会话装填" / "skill" / "风格范式"


# 内容库（书库/风格范式/方法论）统一在 02_数据/ 与 03_协作/ 下
def _workspace_root() -> Path:
    """内容库根目录（2026-11-14 方案C 重排后叫「02_数据」）。

    历史：曾叫 novel_workspace → 内容/，与 书库/ 并列；方案C 后收进 02_数据/：
        02_数据/书库/          所有书的数据
        03_协作/会话装填/skill/风格范式/   成品风格范式（见 _style_dir）
        02_数据/knowledge/     写作方法论
    这里优先找 02_数据/，再兼容旧名 novel_workspace（改名过渡期）。
    """
    for name in ("02_数据", "novel_workspace"):
        try:
            cand = bc.HERMES_ROOT / name
            if cand.is_dir():
                return cand
        except Exception:
            pass
    # 兜底：返回 HERMES_ROOT/内容（调用方会判存在性）
    try:
        return bc.HERMES_ROOT / "02_数据"
    except Exception:
        return Path(__file__).resolve().parents[2] / "02_数据"


def _book_dir(book: str) -> Path:
    """优先新规范目录，退化到旧生产目录。"""
    ws = _workspace_root() / "books" / book
    if ws.exists():
        return ws
    return bc.book_root(book)


# ─────────────────────────────────────────────────────────────────
# 快照装配（核心）
# ─────────────────────────────────────────────────────────────────

def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _read(p: Path, limit: Optional[int] = None) -> str:
    if not p.exists():
        return ""
    try:
        t = p.read_text(encoding="utf-8")
    except OSError:
        return ""
    return t[:limit] if limit else t


def _load_json(p: Path) -> Any:
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


# ─────────────────────────────────────────────────────────────────
# 卷弧解析（纯文件操作，不依赖 outline_pipeline）
#
# 2026-11-11 架构纠偏：原来这两件事借 outline_pipeline 的两个函数，
# 而 outline_pipeline 里还有大量 LLM 生成逻辑（已废弃）。
# 这里内联成纯解析，删掉整个 outline_pipeline 也不影响本模块。
# ─────────────────────────────────────────────────────────────────

# 「## 弧 V1-A · 暴雨启程（第1-3章）」——「弧」「第」均可选，兼容旧格式
_ARC_HEAD_RE = re.compile(
    r"^##\s*(?:弧\s*)?(V\d+-?[A-Z]?)\s*[·:：]\s*(.+?)\s*"
    r"[（(]\s*第?\s*(\d+)\s*[-–~]\s*(\d+)\s*章\s*[）)]",
    re.M)


def _vol_num(filename: str) -> int:
    """从「卷弧_第3卷.md」里取卷号，取不到返回 0（排最后）。"""
    m = re.search(r"第(\d+)卷", filename)
    return int(m.group(1)) if m else 0


def _all_arc_files(book: str) -> list:
    """所有卷弧文件，按卷号升序。"""
    od = bc.outline_dir(book)
    if not od.is_dir():
        return []
    return sorted(od.glob("卷弧_第*卷.md"), key=lambda p: _vol_num(p.name))


def volume_of_chapter(book: str, chapter_no: int) -> int:
    """本章属于第几卷。

    判定顺序（取第一个能确定的）：
      1. 各卷弧文件里的弧章段（弧标题写了「第1-3章」）
      2. 各卷纲文件里的章段（标题写了「第X章 - 第Y章」）
      3. 从 book.json 的 chapters_per_volume ÷ volume_count 推算
    都定不出来返回 0。
    """
    # 1. 卷弧
    for p in _all_arc_files(book):
        try:
            t = p.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in _ARC_HEAD_RE.finditer(t):
            if int(m.group(3)) <= chapter_no <= int(m.group(4)):
                return _vol_num(p.name)
    # 2. 卷纲
    od = bc.outline_dir(book)
    if od.is_dir():
        for p in sorted(od.glob("卷纲_第*卷.md"), key=lambda x: _vol_num(x.name)):
            try:
                t = p.read_text(encoding="utf-8")
            except OSError:
                continue
            for m in re.finditer(r"第?\s*(\d+)\s*章\s*[-–~至]\s*第?\s*(\d+)\s*章", t):
                if int(m.group(1)) <= chapter_no <= int(m.group(2)):
                    return _vol_num(p.name)
    # 3. 按每卷章数推算
    try:
        meta = json.loads(bc.meta_path(book).read_text(encoding="utf-8"))
        cpv = int(meta.get("chapters_per_volume") or 0)
        vc = int(meta.get("volume_count") or 0)
        if cpv > 0 and vc > 0 and chapter_no > 0:
            v = (chapter_no - 1) // cpv + 1
            return v if v <= vc else 0
    except Exception:
        pass
    return 0


def _arc_paths(book: str, chapter_no: int = 0) -> list:
    """卷弧文件路径，按优先级排。

    2026-11-11 修：原来写死 [卷弧_第1卷.md, 卷弧规划.md]，
    写到第 2 卷就再也读不到本卷弧（实测第25/45/65/85 章全返回空）。
    现在：
      1. 若给了章号，先算本章属于第几卷，那个文件排最前
      2. 再把所有 卷弧_第N卷.md 按卷号排进去（兜底：章号算不出卷号时逐个试）
      3. 最后兼容旧文件名 卷弧规划.md
    """
    od = bc.outline_dir(book)
    paths = []
    if chapter_no > 0:
        v = volume_of_chapter(book, chapter_no)
        if v:
            cand = od / f"卷弧_第{v}卷.md"
            if cand.exists():
                paths.append(cand)
    # 兜底：所有卷弧按序
    for p in _all_arc_files(book):
        if p not in paths:
            paths.append(p)
    # 旧名兼容
    legacy = od / "卷弧规划.md"
    if legacy.exists() and legacy not in paths:
        paths.append(legacy)
    return paths


def load_arc_plan_text(book: str, chapter_no: int = 0) -> str:
    """读卷弧规划全文（按章号定位到对应卷）。"""
    for p in _arc_paths(book, chapter_no):
        t = _read(p)
        if t:
            return t
    return ""


def load_arc_for_chapter(book: str, chapter_no: int) -> str:
    """取「本章属于哪个弧」的那一段原文。

    找不到返回空串（调用方负责告警）。
    """
    text = load_arc_plan_text(book, chapter_no)
    if not text:
        return ""
    blocks = re.split(r"\n(?=##\s*(?:弧\s*)?V)", text)
    for blk in blocks:
        m = _ARC_HEAD_RE.search(blk)
        if not m:
            continue
        lo, hi = int(m.group(3)), int(m.group(4))
        if lo <= chapter_no <= hi:
            return blk.strip()
    return ""


def extract_beat_from_volume(volume_text: str, chapter_no: int) -> str:
    """从卷纲/卷弧抽某章节拍。找不到返回空串。

    2026-11-11 修：原来只认「### 第N章」这种逐章格式，但调研产出的
    是**弧级**文件（`## 弧 V1-A · 名（第1-5章）`），逐章根本不存在，
    于是每章节拍都是空。现在优先按「（第X-Y章）」弧段匹配。
    """
    if not volume_text:
        return ""
    # 弧级格式：「## 弧 V1-A · 名（第1-5章）」——命中该章所在弧
    arc_pat = re.compile(r"^##\s*弧\s*[^\n（(]*[（(]第\s*(\d+)\s*[-–—]\s*(\d+)\s*章[）)]",
                         re.M)
    blocks = []
    for m in arc_pat.finditer(volume_text):
        lo, hi = int(m.group(1)), int(m.group(2))
        blocks.append((lo, hi, m.start()))
    for i, (lo, hi, start) in enumerate(blocks):
        if lo <= chapter_no <= hi:
            end = blocks[i + 1][2] if i + 1 < len(blocks) else len(volume_text)
            return volume_text[start:end].strip()

    # 单章格式（旧）：### 第N章 / **第N章：标题** / 第N章：
    pats = [
        rf"^###\s*第\s*{chapter_no}\s*章.*?(?=^###\s*第|\Z)",
        rf"\*\*第\s*{chapter_no}\s*章[：:].*?\*\*\n(.*?)(?=\n\*\*第\d+章|\Z)",
        rf"第\s*{chapter_no}\s*章[：:].*?\n(.*?)(?=\n第\d+章|\Z)",
    ]
    for pat in pats:
        m = re.search(pat, volume_text, re.M | re.S)
        if m:
            return m.group(0).strip()
    return ""


def _continuity_anchor(book: str, chapter_no: int) -> Dict[str, Any]:
    """上一章的时间/地点/在场人物锚点，供作家写下一章起算。

    从 chapter_continuity.py 自动扫正文抽取，不依赖人工填写。
    第 1 章（无上一章）返回空结构但带提示，让作家知道本章要自定基准。
    """
    out: Dict[str, Any] = {"prev_chapter": chapter_no - 1,
                           "prev_start": None, "prev_end": None,
                           "prev_place": None, "prev_date": None,
                           "prev_cast": [], "warnings": []}
    if chapter_no <= 1:
        out["warnings"].append(
            "这是第 1 章：请在本章细纲里定死 start/place/date，"
            "并用 chapter_continuity.py set 登记，供第 2 章起算")
        return out
    try:
        import chapter_continuity as cc
        # 扫上一章正文：优先顶层工作稿，缺则读 定稿归档/（兼容 _最终定稿 与 无后缀 命名）
        prev_no = f"第{chapter_no-1:02d}章"
        cands = (bc.chapters_dir(book) / f"{prev_no}.md",
                 bc.archive_dir(book) / f"{prev_no}_最终定稿.md",
                 bc.archive_dir(book) / f"{prev_no}.md")
        for p in cands:
            if not p.exists():
                continue
            r = cc.scan_chapter(p.read_text(encoding="utf-8"), chapter_no - 1)
            out["prev_start"] = r.get("start")
            out["prev_end"] = r.get("end")
            out["prev_place"] = r.get("main_place") or (r.get("places") or [None])[0]
            for i in r.get("issues", []):
                if i.get("level") == "P0":
                    out["warnings"].append(f"上章时间线有 P0：{i.get('msg')}")
            break
            out["prev_start"] = r.get("start")
            out["prev_end"] = r.get("end")
            out["prev_place"] = r.get("main_place") or (r.get("places") or [None])[0]
            for i in r.get("issues", []):
                if i.get("level") == "P0":
                    out["warnings"].append(f"上章时间线有 P0：{i.get('msg')}")
        # 台账里的第几夜/人物
        d = cc.load(book)
        meta = d.get("chapters", {}).get(str(chapter_no - 1), {})
        out["prev_date"] = meta.get("date")
        out["prev_cast"] = meta.get("cast", [])
        if out["prev_end"]:
            out["warnings"].append(
                f"本章 start 必须 >= 上章 end {out['prev_end']}（同一夜）；"
                f"若换夜，开头必须点明「第二天/又一夜」，且地点延续「{out['prev_place']}」或写明转场")
    except Exception as e:
        out["warnings"].append(f"连续性锚点读取失败: {type(e).__name__}: {e}")
    return out


def load_book_snapshot(book: str, chapter_no: int = 1,
                       characters: Optional[List[str]] = None) -> Dict[str, Any]:
    """装配本轮写作快照。**不写文件、不调 LLM、不写记忆。**

    返回结构：
      book_id / chapter_no / captured_at
      worldbook          世界观全文（或摘要）
      worldbook_hash     用于判断是否变更
      characters         出场角色卡（含 current_state）
      foreshadow         伏笔台账（含统计）
      foreshadow_plant_targets / foreshadow_recover_targets
      style_skill        绑定的风格 Skill 名
      style_params       风格参数
      card               本章节拍卡片
      prev_ending        上一章结尾 300 字（只作语境参考）
      prev_facts         上一章事实摘要 + 已用过的长句（禁止复用清单）
      meta               书名/类型/字数配置
    """
    d = _book_dir(book)
    now = datetime.now().isoformat(timespec="seconds")

    # --- 世界观 ---
    wb_path = d / "WorldBook.md"
    if not wb_path.exists():
        # 旧结构
        wb_path = bc.outline_dir(book) / "世界观设定.md"
    worldbook = _read(wb_path)

    # --- 角色卡 ---
    chars_raw = _load_json(d / "characters.json")
    if chars_raw is None:
        # 旧结构：从 rules.json 的 character_actions + story_state 组合
        chars_raw = {"characters": []}
        try:
            import story_state as ss
            names = characters or []
            if names:
                st = ss.get_character_state(book, max(chapter_no - 1, 0), names)
                for nm, s in st.items():
                    chars_raw["characters"].append({
                        "id": nm, "role": "", "current_state": s,
                    })
        except Exception:
            pass
    char_list = (chars_raw or {}).get("characters") or []
    if characters:
        active = [c for c in char_list
                  if c.get("id") in characters or c.get("name") in characters]
    else:
        active = char_list

    # --- 伏笔台账 ---
    fs_raw = _load_json(d / "foreshadow.json")
    if fs_raw is None:
        try:
            import story_state as ss
            items = ss.active_foreshadows(book)
            fs_raw = {"items": items, "stats": {"active": len(items)}}
        except Exception:
            fs_raw = {"items": [], "stats": {}}
    items = (fs_raw or {}).get("items") or []

    # 本弧匹配的埋/收目标
    arc_name = ""
    arc = load_arc_for_chapter(book, chapter_no)
    if arc:
        m = _ARC_HEAD_RE.search(arc)
        if m:
            arc_name = f"{m.group(1)} {m.group(2).strip()}"

    plant_targets, recover_targets = [], []
    for f in items:
        planned = (f.get("planned_recover_chapter") or
                   f.get("planned_payoff_arc") or "")
        planted = f.get("planted_chapter")
        status = f.get("status", "active")
        # 计划本章回收
        if str(planned).isdigit() and int(planned) == chapter_no:
            recover_targets.append(f.get("id") or f.get("code"))
        # 计划本章埋
        if planted is not None and int(planted) == chapter_no and status == "待埋":
            plant_targets.append(f.get("id") or f.get("code"))

    # --- 风格 Skill ---
    style_bind = _load_json(d / "style_bind.json") or {}
    style_skill = style_bind.get("style_skill", "")
    style_params = style_bind.get("params", {})
    style_text = ""
    if style_skill:
        sp = _style_dir() / f"{style_skill}.md"
        style_text = _read(sp)

    # --- 本章节拍卡片 ---
    #
    # 优先级（2026-11-11 修，第三层）：
    #   ① 细纲_第NN章.md   ← 作家用 outline-splitter 出的单章卡（最细、最该用）
    #   ② chapters/NNN.cards.json  ← 旧结构
    #   ③ 本卷卷弧（5 章一弧，粗）→ 本卷卷纲 → 旧名兜底
    #
    # 为什么必须把细纲排第一：卷弧是「5 章一个弧」，只有 1 条弧目标，
    # 撑不起 5 章。若快照只给弧目标，作家等于单章无约束 —— 必然写散。
    card = None
    beat_p = bc.outline_dir(book) / f"细纲_第{chapter_no:02d}章.md"
    beat_text = _read(beat_p)
    if beat_text.strip():
        card = {"beat": beat_text.strip(), "source": beat_p.name}
    if card is None:
        card = _load_json(d / "chapters" / f"{chapter_no:03d}.cards.json")
    if card is None:
        # 旧结构：从卷弧/卷纲抽节拍。
        # 2026-11-11 修：原来硬编码 `卷一_卷纲_前10章.md`（单卷时代命名），
        # 且只读卷纲不读卷弧 —— 但调研产出的是**弧级**文件
        # `卷弧_第{N}卷.md`（`## 弧 V1-A · 名（第1-5章）`），逐章节拍在弧里。
        # 结果每章 card 都是空，作家拿不到本章节拍。
        # 新顺序：本卷卷弧（有弧段）→ 本卷卷纲 → 旧名兜底。
        card = {}
        vnum = volume_of_chapter(book, chapter_no)
        vt = ""
        for cand in (bc.outline_dir(book) / f"卷弧_第{vnum}卷.md",
                     bc.volume_outline_path(book, vnum),
                     bc.outline_dir(book) / "卷一_卷纲_前10章.md"):
            vt = _read(cand)
            if vt:
                card = {"beat": extract_beat_from_volume(vt, chapter_no),
                        "source": cand.name,
                        "coarse": True}
                if card["beat"]:
                    break

    # --- 上一章结尾（衔接用）---
    #
    # 2026-11-12 实报修：原先只给最后 800 字**原文**，结果作家把上章的
    # 句式/意象/结尾套式整段搬过来（第2章复刻第1章，整句照搬 3 句，
    # 结尾同套式，10-gram 复用 11.5%）。
    # 800 字原文既是最强的「范文」，又是最弱的「事实」——
    # 该给的是事实（时间/地点/在场/发生了什么），不是可供模仿的散文。
    # 现在：原文**截短**为 300 字，并附结构化摘要 + 反重复硬警告。
    prev_ending = ""
    prev_ending_long = ""
    prev_facts: Dict[str, Any] = {}
    prev_no = f"第{chapter_no - 1:02d}章"
    # 优先顶层工作稿；若定稿后已删顶层，回退读 定稿归档/（兼容 _最终定稿 与 无后缀 两种命名）
    cands = (d / "chapters" / f"{chapter_no - 1:03d}.md",
             bc.chapters_dir(book) / f"{prev_no}.md",
             bc.archive_dir(book) / f"{prev_no}_最终定稿.md",
             bc.archive_dir(book) / f"{prev_no}.md")
    for cand in cands:
        t = _read(cand)
        if t:
            t = t.split("```json")[0]
            prev_ending_long = t.rstrip()
            prev_ending = prev_ending_long[-300:]
            try:
                import chapter_dup_check as _dc
                prev_facts = _dc.prev_facts(prev_ending_long)
            except Exception:
                prev_facts = {}
            break

    # --- meta ---
    meta = _load_json(d / "meta.json") or {}
    if not meta:
        try:
            import book_settings as bs
            m2 = _load_json(bc.meta_path(book)) or {}
            meta = {**m2, "settings": bs.get_settings(book)}
        except Exception:
            meta = {}

    # --- 物品/装备台账（2026-11-11 新增）---
    #
    # 会话写这一章时必须知道「主角手上有什么、谁的、什么状态」，
    # 否则容易写出「掏出已经丢掉的东西」这类矛盾。
    # 只带出场角色的物品（全书物品可能很多，全塞进去浪费上下文）。
    items_block, items_list = "", []
    try:
        import items_ledger as il
        char_names = [c.get("name") or c.get("id") for c in active]
        for nm in char_names:
            if nm:
                items_list.extend(il.list_items(book, owner=nm))
        if items_list:
            items_block = il.render_block(book)
            # render_block 不带 owner 参数会渲染全部，这里只用出场角色那部分
            lines = []
            by_owner = {}
            for it in items_list:
                by_owner.setdefault(it.get("owner") or "无主", []).append(it)
            for who, arr in by_owner.items():
                lines.append(f"### {who}")
                for it in arr:
                    st = it.get("status", "active")
                    mark = {"active": "", "lost": "［已遗失］",
                            "destroyed": "［已毁］", "consumed": "［已消耗］",
                            "given_away": "［已给出］"}.get(st, "")
                    eff = f"｜{it['effects']}" if it.get("effects") else ""
                    lines.append(
                        f"- {it['id']} {it['name']}（{it.get('kind')}）{mark}{eff}"
                        f"｜第{it.get('acquired', {}).get('chapter', '?')}章得")
            items_block = "\n".join(lines)
    except Exception:
        items_block, items_list = "", []

    return {
        "book_id": book,
        "chapter_no": chapter_no,
        "captured_at": now,
        "worldbook": worldbook,
        "worldbook_hash": _hash(worldbook),
        "arc": arc_name,
        "characters": active,
        "foreshadow": {"items": items, "stats": (fs_raw or {}).get("stats", {})},
        "foreshadow_plant_targets": plant_targets,
        "foreshadow_recover_targets": recover_targets,
        "style_skill": style_skill,
        "style_params": style_params,
        "style_skill_text": style_text,
        "card": card,
        "prev_ending": prev_ending,
        # 2026-11-12 加：上一章「事实」摘要（时间/地点/在场/已用过的句子）。
        # 修复：只给 800 字原文时，作家会把上章当范文照着写，
        # 第 2 章复刻第 1 章（整句照搬 3 句 / 结尾同套式 / 10-gram 11.5%）。
        "prev_facts": prev_facts,
        # 2026-11-12 加：跨章时间/地点锚点。
        # 之前只给「上章结尾 800 字」，没有可比较的时间，
        # 于是第 2 章开头写了「凌晨两点半」，比第 1 章的 03:40 还早；
        # 第 1 章内部还出现「3:40 → 半小时后 → 3:52」的倒退。
        # 时间与地点必须是被管理的数据，不能靠模型从散文里猜。
        "continuity": _continuity_anchor(book, chapter_no),
        "meta": meta,
        "items": items_list,          # 出场角色持有的物品（结构化）
        "items_block": items_block,   # 同上，已渲染成文本
    }


def snapshot_to_prompt(snap: Dict[str, Any], max_worldbook: int = 12000) -> str:
    """把快照渲染成可直接塞进会话上下文的文本块。"""
    parts = []
    parts.append(f"# 本轮写作快照 · 《{snap['book_id']}》第 {snap['chapter_no']} 章")
    parts.append(f"> 抓取时间 {snap['captured_at']}｜WorldBook 哈希 {snap['worldbook_hash']}")
    if snap.get("arc"):
        parts.append(f"> 所属弧：{snap['arc']}")

    wb = snap.get("worldbook") or ""
    if wb:
        parts.append("\n## 世界观（硬设定锁死，不得违背）")
        parts.append(wb[:max_worldbook] + ("\n…（以下省略）" if len(wb) > max_worldbook else ""))
    else:
        parts.append("\n## 世界观\n（缺失！请检查 WorldBook.md）")

    chars = snap.get("characters") or []
    if chars:
        parts.append("\n## 本章出场角色")
        for c in chars:
            lines = [f"### {c.get('name') or c.get('id')}"]
            for k in ("role", "want", "fear", "wont", "voice", "arc"):
                if c.get(k):
                    lines.append(f"- {k}：{c[k]}")
            st = c.get("current_state")
            if isinstance(st, dict):
                for k, v in st.items():
                    if v and k not in ("character",):
                        lines.append(f"- {k}：{v}")
            elif st:
                lines.append(f"- current_state：{st}")
            parts.append("\n".join(lines))

    fs = snap.get("foreshadow") or {}
    items = fs.get("items") or []
    if items:
        parts.append(f"\n## 伏笔台账（共 {len(items)} 条未回收）")
        for f in items:
            fid = f.get("id") or f.get("code")
            title = f.get("content") or f.get("title") or ""
            parts.append(f"- {fid}｜{f.get('status', 'active')}｜{title}")
        if snap.get("foreshadow_plant_targets"):
            parts.append(f"\n🔴 本章计划埋入：{', '.join(snap['foreshadow_plant_targets'])}")
        if snap.get("foreshadow_recover_targets"):
            parts.append(f"🔴 本章计划回收：{', '.join(snap['foreshadow_recover_targets'])}")
        if len(items) > 10:
            parts.append(f"\n⚠️ 未回收已达 {len(items)} 条，建议先收 1-2 条再埋新的。")

    if snap.get("style_skill"):
        parts.append(f"\n## 风格范式：{snap['style_skill']}")
        if snap.get("style_params"):
            parts.append(f"参数：{json.dumps(snap['style_params'], ensure_ascii=False)}")
        if snap.get("style_skill_text"):
            parts.append(snap["style_skill_text"][:6000])

    card = snap.get("card") or {}
    if card:
        if card.get("coarse"):
            # 只有弧级节拍 = 作家跳过了第 0 步（没出细纲）。
            # 必须当场喊出来，否则他拿 5 章的弧目标当单章目标写。
            parts.append("\n## ⚠️ 本章节拍卡片（弧级粗节拍 —— 你还没出细纲！）")
            parts.append(
                f"> 来源：`{card.get('source')}`（5 章一个弧，只有弧目标）\n"
                "> 这是**5 章共用**的粗节拍，不是本章的单章约束。\n"
                "> 请先按 `outline-splitter` 出本章细纲：\n"
                "> `novel_save_outline(kind=\"chapter_beat\", chapter=N)`\n"
                "> 再回来写正文，否则本章节奏无约束（易写成 3 个以上核心事件）。"
            )
        else:
            parts.append("\n## 本章节拍卡片（单章细纲）")
        parts.append(json.dumps(card, ensure_ascii=False, indent=1)[:3000])

    # 物品/装备台账：让会话知道谁手上有什么、什么状态
    if snap.get("items_block"):
        parts.append("\n## 出场角色的物品/装备（写这一章时不得凭空变出/凭空消失）")
        parts.append(snap["items_block"])

    if snap.get("prev_ending"):
        parts.append("\n## 上一章结尾（只取事实，禁止照抄写法）")
        pf = snap.get("prev_facts") or {}
        if pf:
            parts.append(
                "\n**上一章事实**（本章从这些事实往后走）：\n"
                f"- 结尾落点：『…{pf.get('ending_tail', '')}』\n"
                f"- 上一章最后一段：{pf.get('ending_para', '')}"
            )
            if pf.get("longest_sentences"):
                parts.append(
                    "\n**以下几句话上一章已经用过 —— 本章不得整句复用，"
                    "也不要换个近义词再写一遍**："
                )
                for s in pf["longest_sentences"]:
                    parts.append(f"- 『{s[:40]}』")
        parts.append(
            "\n⚠️ 下面是上一章原文的最后 300 字。**它的唯一用途是让你确认真实语境**。\n"
            "**不要**沿用它的句式、意象、比喻、结尾句式。\n"
            "硬红线：本章与上 3 章不得有 ≥12 字整句相同；"
            "结尾段不得与上章结尾段同套式（公共 ≥10 字且覆盖 ≥40%）。"
        )
        parts.append(f"\n```\n{snap['prev_ending']}\n```")

    # 时间/地点锚点：比散文结尾更硬的约束，必须显式给出
    cont = snap.get("continuity") or {}
    if cont:
        parts.append("\n## ⏱ 时间 / 地点连续性锚点（写本章前先读）")
        if cont.get("prev_chapter"):
            parts.append(
                f"> 上一章：第 {cont['prev_chapter']} 章｜"
                f"时间 {cont.get('prev_start')} → {cont.get('prev_end')}｜"
                f"第几夜 {cont.get('prev_date') or '（未登记）'}｜"
                f"地点 {cont.get('prev_place') or '（未抽出）'}"
            )
            if cont.get("prev_cast"):
                parts.append(f"> 在场：{'、'.join(cont['prev_cast'])}")
        for w in cont.get("warnings", []):
            parts.append(f"> ⚠️ {w}")
        parts.append(
            "> 本章开头的时间必须接续上一章；换夜必须在第一句点明。"
            "写完后跑 `python 01_代码/tool_scripts/chapter_continuity.py check --book <书名>` 自检。"
        )

    return "\n".join(parts)


# ─────────────────────────────────────────────────────────────────
# 写回接口（会话产出 → 本地文件，不写记忆）
# ─────────────────────────────────────────────────────────────────

def save_foreshadow(book: str, item: Dict[str, Any]) -> Dict[str, Any]:
    """新增/更新一条伏笔。只写本地文件。"""
    d = _book_dir(book)
    p = d / "foreshadow.json"
    data = _load_json(p) or {"book_id": book, "items": [], "stats": {}}
    items = data.setdefault("items", [])
    fid = item.get("id") or item.get("code")
    if not fid:
        # 自动编号
        n = len(items) + 1
        fid = f"FS-{n:03d}"
        item["id"] = fid
    for i, x in enumerate(items):
        if (x.get("id") or x.get("code")) == fid:
            items[i] = {**x, **item}
            break
    else:
        items.append(item)
    # 补齐默认状态（避免出现 status=None 的条目）
    for x in items:
        if not x.get("status"):
            x["status"] = "待埋" if x.get("planted_chapter") is None else "已埋"
    # 重算统计
    st = {"total": len(items)}
    for x in items:
        s = x.get("status", "待埋")
        st[s] = st.get(s, 0) + 1
    data["stats"] = st
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return data


def save_character_state(book: str, char_id: str, state: Dict[str, Any]) -> None:
    """更新角色当前状态。同时写 characters.json 与 story_state（兼容旧结构）。"""
    d = _book_dir(book)
    p = d / "characters.json"
    data = _load_json(p) or {"characters": []}
    chars = data.setdefault("characters", [])
    for c in chars:
        if c.get("id") == char_id or c.get("name") == char_id:
            c["current_state"] = {**(c.get("current_state") or {}), **state}
            break
    else:
        chars.append({"id": char_id, "current_state": state})
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)

    # 同步到 story_state（供旧流水线使用）
    try:
        import story_state as ss
        st = dict(state)
        st["character"] = char_id
        ss.record_character_state(book, int(state.get("chapter", 1)), st)
    except Exception:
        pass


def bind_style_skill(book: str, skill_name: str) -> Dict[str, Any]:
    """绑定风格 Skill（互斥校验：一本书只能一个）。"""
    d = _book_dir(book)
    p = d / "style_bind.json"
    cur = _load_json(p) or {}
    if cur.get("style_skill") and cur["style_skill"] != skill_name:
        raise ValueError(
            f"本书已绑定 {cur['style_skill']}。风格 Skill 互斥，"
            f"同一本书只能生效一个（范式互斥，同时加载会导致叙事节奏自相矛盾）。"
            f"要换请先解绑。")
    sp = _style_dir() / f"{skill_name}.md"
    if not sp.exists():
        raise FileNotFoundError(f"找不到 Skill 文件：{sp}")
    data = {"book_id": book, "style_skill": skill_name,
            "params": cur.get("params", {})}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return data


def list_books() -> List[Dict[str, Any]]:
    """列出所有书 + 状态。"""
    out = []
    ws = _workspace_root() / "books"
    if ws.exists():
        for d in sorted(ws.iterdir()):
            if d.is_dir():
                meta = _load_json(d / "meta.json") or {}
                out.append({"book_id": d.name, "source": "novel_workspace",
                            **meta})
    for name in bc.list_books():
        if name not in [x["book_id"] for x in out]:
            m = _load_json(bc.meta_path(name)) or {}
            out.append({"book_id": name, "source": "书库", **m})
    return out


# ─────────────────────────────────────────────────────────────────
# CLI：会话可以直接 shell 调用，不必写 Python
# ─────────────────────────────────────────────────────────────────

def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="书籍资产注入器（不调 LLM）")
    ap.add_argument("cmd", choices=["snapshot", "books", "bind-style"])
    ap.add_argument("--book", default=None)
    ap.add_argument("--chapter", type=int, default=1)
    ap.add_argument("--skill", default=None)
    ap.add_argument("--json", action="store_true", help="输出原始 JSON")
    args = ap.parse_args()

    if args.cmd == "books":
        print(json.dumps(list_books(), ensure_ascii=False, indent=1))
        return 0

    if args.cmd == "bind-style":
        if not (args.book and args.skill):
            print("需要 --book 与 --skill")
            return 2
        print(json.dumps(bind_style_skill(args.book, args.skill),
                         ensure_ascii=False, indent=1))
        return 0

    book = args.book or bc.active_book()
    snap = load_book_snapshot(book, args.chapter)
    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=1))
    else:
        print(snapshot_to_prompt(snap))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
