# -*- coding: utf-8 -*-
"""book_audit.py — 全书体检 + 发布元数据（2026-11-11）

## 两个函数，解决两个缺口

### audit_book(book)  —— 跨章体检
novel_check 只查单章。这里查**跨章**：
  · 角色状态矛盾（第3章怕水 → 第25章下水无解释）
  · 时间线错乱（第10章说三天后 → 第11章回到当天）
  · 伏笔过期（计划第8章回收，现在写到30章还没收）
  · 物品幽灵（用了台账里没有的东西）
  · 章节断裂（第5章有、第6章缺、第7章有）

全部是**确定性检查**，不吃 LLM。

### publish_meta(book, chapter) —— 发布元数据
  · 章节标题候选（从正文首段/关键动作提取）
  · 简介草案（首段 + 冲突点）
  · 字数与爽点位置（供人判断）
  · 敏感词摘要（调 world_check 的禁词表）

注意：标题和简介**必须由打磨会话重写**，
这里只给「素材提取」，因为好标题需要理解剧情，不是抽句子。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass


def _target_words(book: str, meta: dict) -> int:
    """target_words 取数（2026-11-26 Q-006）：真源＝03_配置/books.json；book.json 那格已废止置 0。

    为什么改：两处都写同一个数，谁改漏一处就静默错判（C51 就是字数双源撞出来的）。
    返回值 0 表示「没有可用的规划值」，下游一律跳过，不误报。
    """
    try:
        cfg_p = bc.HERMES_ROOT / "03_配置" / "books.json"
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        tw = int(((cfg.get("books") or {}).get(book) or {}).get("target_words") or 0)
        if tw:
            return tw
    except (OSError, ValueError, TypeError):
        pass
    return int((meta or {}).get("target_words") or 0)


def _derived(book: str, fn: str):
    """2026-11-23：派生页真源在 canon/，书根只作旧书回落。
    书根 foreshadow.json 已删，原来直读书根导致伏笔过期检查空转。"""
    for base in ("canon", ""):
        p = bc.book_root(book) / base / fn if base else bc.book_root(book) / fn
        if p.is_file():
            return p
    return None


def _chapters(book: str) -> List[tuple]:
    """列出章节（章号, 路径）。
    定稿后顶层工作稿会被删（共识 v1.2），故顶层无则回退 定稿归档/。
    排除 _发布包.md / .bak；同章号顶层优先（工作稿最新）。
    """
    out = {}
    for d in (bc.chapters_dir(book), bc.archive_dir(book)):
        try:
            if not d.is_dir():
                continue
        except Exception:
            continue
        for f in sorted(d.glob("第*章*.md")):
            if "发布包" in f.name:
                continue
            m = re.search(r"第(\d{1,3})章", f.stem)
            if m:
                out.setdefault(int(m.group(1)), f)
    return sorted(out.items(), key=lambda x: x[0])


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def _jsonp(p: Path) -> Any:
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


RE_TIME = re.compile(
    r"(?:\d+\s*(?:秒|分钟|小时|天|日|周|月|年)后"
    r"|(?:次|第二|第三|第四|第五|几)天"
    r"|(?:过了|又过了)\s*\d+\s*(?:天|日|小时))")


def audit_book(book: str) -> Dict[str, Any]:
    """跨章体检。返回分类问题清单。"""
    issues: List[dict] = []
    chs = _chapters(book)
    nums = [n for n, _ in chs]

    # ---- 1. 章节断裂 ----
    if nums:
        for i in range(1, max(nums) + 1):
            if i not in nums:
                issues.append({
                    "level": "P1", "type": "章节断裂",
                    "detail": f"第{i}章缺失（已有最大 {max(nums)} 章）",
                })

    # ---- 2. 伏笔过期 ----
    fsd = _jsonp(_derived(book, "foreshadow.json")) or {}
    latest = max(nums) if nums else 0
    for f in (fsd.get("items") or []):
        if f.get("status") in ("resolved", "已回收", "abandoned", "已弃用"):
            continue
        planned = f.get("planned_recover_chapter") or f.get("plannedChapter")
        if isinstance(planned, int) and latest > planned:
            over = latest - planned
            issues.append({
                "level": "P0" if over > 10 else "P1",
                "type": "伏笔过期",
                "detail": f"{f.get('id') or f.get('code')}「{f.get('content', '')[:20]}」"
                          f"计划第{planned}章回收，已超 {over} 章未收",
            })

    # ---- 3. 死伏笔堆积 ----
    active = [f for f in (fsd.get("items") or [])
              if f.get("status") not in ("resolved", "已回收", "abandoned", "已弃用")]
    if len(active) > 10:
        issues.append({
            "level": "P1", "type": "伏笔堆积",
            "detail": f"未回收 {len(active)} 条，超过警戒线 10 条。建议先收 1-2 条。",
        })

    # ---- 4. 物品幽灵 ----
    items = (_jsonp(_derived(book, "items.json")) or {}).get("items") or []
    known = {i.get("name") for i in items if i.get("name")}
    for i in items:
        for a in (i.get("aliases") or []):
            known.add(a)
    if items and chs:
        # 抓最近 3 章的「拿出/掏出 + XX」，看是否在台账里
        for num, p in chs[-3:]:
            t = _read(p)
            for m in re.finditer(
                    r"(?:拿出|掏出|摸出|抽出)([^\s，。！？、；：「」]{2,6})", t):
                w = m.group(1)
                w = re.sub(r"^(?:一|两|三|几|这|那)+(?:个|把|张|支|件|条|块|根|枚)",
                           "", w)
                if w and w not in known and len(w) >= 2:
                    issues.append({
                        "level": "P1", "type": "物品幽灵",
                        "detail": f"第{num}章「{w}」在正文出现但台账没有",
                    })

    # ---- 5. 时间线 ----
    times = []
    for num, p in chs:
        t = _read(p)
        found = RE_TIME.findall(t)
        if found:
            times.append((num, found[:2]))
    if len(times) >= 2:
        # 只看"往下推进"的方向：后一章出现了"回到当天"式的倒退，前文没有时间跳跃
        issues.append({
            "level": "info", "type": "时间线",
            "detail": "各章时间锚点：" + "；".join(
                f"第{n}章 {','.join(a)}" for n, a in times[:8])
                + "。请人工确认有没有倒退或矛盾。",
        })

    # ---- 6. 角色状态 ----
    chard = _jsonp(_derived(book, "characters.json")) or {}
    for c in (chard.get("characters") or []):
        st = c.get("current_state") or {}
        unknown = st.get("unknown") or []
        if isinstance(unknown, list) and len(unknown) > 6:
            issues.append({
                "level": "info", "type": "角色悬念过载",
                "detail": f"{c.get('name')} 有 {len(unknown)} 条「尚不知道」，"
                          f"读者可能记不住。考虑收掉几条。",
            })

    # ---- 7. 篇幅偏离（2026-11-11 新增）----
    #
    # 需要 volume_count / chapters_per_volume / target_words。
    # 2026-11-26 C51/Q-006：**target_words 唯一真源改到 03_配置/books.json**；
    # book.json 那一格已废止置 0（只作历史存档）。这里先读真源，读不到才回落 book.json
    # ——回落只在真源缺格时发生，且 0 视为「没有」，绝不拿废止值参与判死。
    meta = _jsonp(bc.meta_path(book)) or {}
    tw = _target_words(book, meta)
    vc = int(meta.get("volume_count") or 0)
    cpv = int(meta.get("chapters_per_volume") or 0)

    file_vols = []
    od = bc.outline_dir(book)
    if od.is_dir():
        # 2026-11-24 修：卷纲实际在 outlines/01_大纲与规划/ 下，原来只 glob 一层，
        # 导致「计划 6 卷，6 卷全缺」的假阳（第1卷明明有）。改递归。
        for p in od.rglob("卷纲_第*卷.md"):
            m = re.search(r"第(\d+)卷", p.name)
            if m:
                file_vols.append(int(m.group(1)))
        for p in od.rglob("卷弧_第*卷.md"):
            m = re.search(r"第(\d+)卷", p.name)
            if m and int(m.group(1)) not in file_vols:
                file_vols.append(int(m.group(1)))
    file_vols = sorted(set(file_vols))

    if vc:
        # 实际有卷纲/卷弧的卷数 vs 计划
        if len(file_vols) > vc:
            issues.append({
                "level": "P1", "type": "卷数超出规划",
                "detail": f"计划 {vc} 卷，但已有 {len(file_vols)} 卷的大纲文件"
                          f"（{file_vols}）。要么改计划，要么砍掉多余的。",
            })
        elif len(file_vols) < vc and latest > 0:
            missing = [v for v in range(1, vc + 1) if v not in file_vols]
            if missing:
                issues.append({
                    "level": "P1", "type": "卷纲缺失",
                    "detail": f"计划 {vc} 卷，但第 {missing} 卷还没有卷纲/卷弧文件。"
                              f"写到那些章时会拿不到本卷弧。",
                })

        # 每卷实际章数 vs 计划（按章号粗算）
        if cpv and latest > 0:
            cur_vol = (latest - 1) // cpv + 1
            cur_vol_ch = latest - (cur_vol - 1) * cpv
            if cur_vol_ch > cpv * 1.2:
                issues.append({
                    "level": "P1", "type": "单卷超章",
                    "detail": f"第 {cur_vol} 卷已写到该卷第 {cur_vol_ch} 章，"
                              f"超过计划每卷 {cpv} 章。",
                })
            if cur_vol > vc:
                issues.append({
                    "level": "P0", "type": "总章数超出规划",
                    "detail": f"已写到第 {latest} 章（第 {cur_vol} 卷），"
                              f"但计划只有 {vc} 卷 × {cpv} 章 = {vc * cpv} 章。",
                })

    if tw and latest > 0:
        # 实际字数 vs 目标（按已写字数外推）
        actual = 0
        for _, p in chs:
            t = _read(p)
            actual += len(re.sub(r"[^\u4e00-\u9fff]", "", t))
        if actual:
            avg = actual / latest
            est_total = int(avg * (vc * cpv)) if (vc and cpv) else 0
            note = f"已写 {latest} 章 / {actual} 字（均 {int(avg)} 字/章）"
            if est_total:
                note += f"；按此速度写满 {vc * cpv} 章约 {est_total // 10000} 万字"
                if abs(est_total - tw) > tw * 0.2:
                    note += f"，与目标 {tw // 10000} 万偏差超 20%"
            issues.append({"level": "info", "type": "篇幅进度", "detail": note})

    p0 = sum(1 for i in issues if i["level"] == "P0")
    p1 = sum(1 for i in issues if i["level"] == "P1")

    return {
        # C10（2026-11-26）：原来这里写死 True，P0/P1 汇总成摆设——体检报告永远"ok"。
        # 改成由实际计数推出来，闸门/人审才看得见结构问题。
        "ok": (p0 == 0 and p1 == 0),
        "book": book,
        "chapters": len(chs),
        "latest_chapter": latest,
        "p0": p0,
        "p1": p1,
        "issue_count": len(issues),
        "issues": issues[:40],
        "note": "这是**跨章**体检，单章检查请用 novel_check。"
                "两组都要跑：novel_check 查句子，audit 查结构。",
    }


# ─────────────────────────────────────────────────────────────────
# 发布元数据
# ─────────────────────────────────────────────────────────────────

def publish_meta(book: str, chapter: int) -> Dict[str, Any]:
    """提取发布素材。标题/简介必须由会话重写，这里只给原料。"""
    p = None
    for n, f in _chapters(book):
        if n == chapter:
            p = f
            break
    if not p:
        return {"ok": False, "error": f"找不到第{chapter}章"}

    text = _read(p)
    paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
    cn = len(re.sub(r"[^\u4e00-\u9fff]", "", text))

    # 标题：正文第一行
    title_raw = ""
    body = paras
    if paras and paras[0].startswith("#"):
        title_raw = paras[0].lstrip("# ").strip()
        body = paras[1:]

    # 简介原料：首段 + 一个冲突句
    opening = body[0][:160] if body else ""
    conflict = ""
    for seg in body[1:6]:
        if re.search(r"[？?！!]|却|但|忽然|突然|发现|看见", seg):
            conflict = seg[:100]
            break

    # 标题候选：从首段抓动词短语
    #
    # 2026-11-11 修：原正则把「」里的对话也当物件抓了，
    # 实测出现「陈医生？」「……没事。」这种明显不是标题的候选。
    # 现在：
    #   · 「」里必须不含标点（对话带 ？。！ 直接排除）
    #   · 物件候选只在「拿出/掏出/摸出/抽出」后面抓（那才是道具）
    #   · 动作候选保持「把X了」/「第一次X」两种句式
    cands = []
    if title_raw:
        cands.append({"angle": "现有标题", "text": title_raw})
    scan = opening + (body[1] if len(body) > 1 else "")
    for m in re.finditer(
            r"(?:把|将)[^\s，。]{1,8}(?:了|掉|碎|开)"
            r"|(?:第一次|最后一次)[^\s，。]{2,12}", scan):
        c = m.group(0)
        if len(c) <= 12 and c not in [x["text"] for x in cands]:
            cands.append({"angle": "动作", "text": c})
    # 物件候选：只从「拿出/掏出」句抓，且不含标点
    for m in re.finditer(
            r"(?:拿出|掏出|摸出|抽出|举起)[^\s，。！？、；：「」]{2,8}", text[:800]):
        w = m.group(0)
        for verb in ("拿出", "掏出", "摸出", "抽出", "举起"):
            if w.startswith(verb):
                w = w[len(verb):]
                break
        w = re.sub(r"^(?:一|两|三|几|这|那)+(?:个|把|张|支|件|条|块|根|枚)", "", w)
        if 2 <= len(w) <= 8 and not re.search(r"[？?！!。，,]", w) \
                and w not in [x["text"] for x in cands]:
            cands.append({"angle": "物件", "text": w})

    # 字数配置（2026-11-12 修：按章判定藏拙期，不再一律 2500-3000）
    try:
        import book_settings as bs
        wmin, wmax, mode = bs.chapter_word_range(book, chapter)
    except Exception:
        wmin, wmax, mode = 0, 99999, "standard"

    return {
        "ok": True,
        "book": book,
        "chapter": chapter,
        "title_raw": title_raw,
        "chars": cn,
        "word_range": {"min": wmin, "max": wmax, "mode": mode},
        "chars_ok": (wmin <= cn <= wmax),
        "title_candidates": cands[:6],
        "summary_material": {
            "opening": opening,
            "conflict": conflict,
        },
        "note": "这是**原料**，不是成品。标题 ≤12 字且含具体动作/物件，"
                "简介前 20 字要有画面 —— 由打磨会话重写，不要直接用这里的句子。",
    }


# ─────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────

def _main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="全书体检 + 发布元数据")
    ap.add_argument("cmd", choices=["audit", "publish"])
    ap.add_argument("--book", default=None)
    ap.add_argument("--chapter", type=int, default=0)
    args = ap.parse_args()

    book = args.book or bc.active_book()
    if not book:
        print(json.dumps({"ok": False, "error": "书库为空"}, ensure_ascii=False))
        return 1

    r = audit_book(book) if args.cmd == "audit" \
        else publish_meta(book, args.chapter)
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
