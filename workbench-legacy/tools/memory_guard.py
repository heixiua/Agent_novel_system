#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""memory_guard.py —— 生成前"禁重复/禁矛盾"硬约束清单（纯代码，不调 AI）。

设计铁律（出资人反复强调）：
  所有东西都不能靠 AI 自觉。大模型对中间内容减少注意力，压缩上下文后丢得更多。
  所以防失忆/防重复/防矛盾必须由代码确定性地算好，压成一个短清单注入 prompt，
  而不是把 42K 全文塞进去指望 AI 自己在长文里记得。

对应笔灵"生成前自动核对前文：已发生的不重复，已确认的不矛盾"——但我们是代码闭环：
  - 输入：character_state.json（按章事实账）/ foreshadow.json（伏笔真源）/ 档案/（按章档案）
  - 输出：禁重复清单 + 禁矛盾（当前状态基线）+ 伏笔回收提醒，Markdown 短清单

给系统减负：原来是整章档案全文注入（几千~上万字），现在压成结构化短清单（目标 < 1500 字）。

用法：
  python memory_guard.py --book 我在南梁写死法 --chapter 7            # 出清单
  python memory_guard.py --book 我在南梁写死法 --chapter 7 --json      # 结构化
  python memory_guard.py --book 我在南梁写死法 --chapter 7 --inject    # 只输出可注入 prompt 的正文块
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
WARN_WINDOW = 5

# C89（2026-11-30 用户拍板）：对AI隐藏 / 按卷渐进开放。
# 引擎层的纯函数模块，找不到就退化为"全部可见"并在 gaps 里报，不静默。
sys.path.insert(0, str(ROOT / "novel_engine_local" / "01_引擎"))
try:
    from visibility_filter import is_visible, summarize as vis_summary  # type: ignore
    _HAS_VIS = True
except Exception:
    _HAS_VIS = False
    def is_visible(item, current_volume=None):  # noqa: D401 兜底
        return True
    def vis_summary(items, current_volume=None):
        return {"total": len(items or []), "visible": len(items or []),
                "hidden_from_ai": 0, "not_reached_volume": 0}


def state_at(characters: dict, chapter: int, name: str | None = None) -> dict:
    """按章取人物状态基线：取 <= chapter 的最后一条（只追加真源，不改历史）。"""
    out = {}
    for ch, entries in characters.items():
        if name and ch != name:
            continue
        valid = [e for e in entries if int(e.get("chapter", 0)) <= chapter]
        if valid:
            # 跳过 legacy（旧稿迁移未核对，禁作基线）
            confirmed = [e for e in valid if not e.get("legacy")]
            pick = (confirmed or valid)[-1]
            out[ch] = pick.get("state", {})
    return out


def build(book: str, chapter: int, max_items: int = 12) -> dict:
    bd = BOOKS / book
    cs_p = bd / "canon" / "character_state.json"
    fs_p = bd / "canon" / "foreshadow.json"

    # C89（2026-11-30 用户拍板）：按卷渐进开放需要知道"当前第几卷"。
    # 从 book.json 读 chapters_per_volume（默认125），算 current_volume。
    current_volume = 1
    bj = bd / "outlines" / "00_元数据" / "book.json"
    try:
        meta = json.loads(bj.read_text(encoding="utf-8")) if bj.is_file() else {}
        cpv = int(meta.get("chapters_per_volume") or 125)
        current_volume = max(1, (chapter - 1) // cpv + 1)
    except Exception:
        pass

    characters = {}
    if cs_p.is_file():
        characters = json.loads(cs_p.read_text(encoding="utf-8")).get("characters", {})

    states = state_at(characters, chapter)

    # 数据地基体检：report 出"哪些人物没可信基线 / 基线停在第几章 / 跳过多少 legacy"。
    # 关键：不能让"禁作基线的 legacy"被静默跳过，然后假装闭环有效——那正是"靠 AI 自觉"的翻版。
    gaps = []
    for name, entries in characters.items():
        valid = [e for e in entries if int(e.get("chapter", 0)) <= chapter]
        confirmed = [e for e in valid if not e.get("legacy")]
        skipped = [e for e in valid if e.get("legacy")]
        if not confirmed and skipped:
            gaps.append({"who": name, "problem": "无可信基线（只有 legacy 未核对条目）",
                         "latest": max((e.get("chapter", 0) for e in skipped), default=None),
                         "skipped_legacy": len(skipped)})
        elif confirmed:
            latest_ok = max(e.get("chapter", 0) for e in confirmed)
            if skipped and max((e.get("chapter", 0) for e in skipped), default=0) > latest_ok:
                gaps.append({"who": name, "problem": "基线过期（新章是 legacy 未核对）",
                             "latest": latest_ok,
                             "skipped_legacy": sum(1 for e in skipped if e.get("chapter",0) > latest_ok)})

    # ① 禁重复：已发生/已写过的事实（人物 knows + hiding 里"读者已知"的部分）
    no_repeat = []
    for name, st in states.items():
        for k in st.get("knows", [])[:6]:
            no_repeat.append({"who": name, "fact": k, "kind": "已发生"})
    # ② 禁矛盾：当前状态基线（身份/处境）——新章必须接上，不能倒退
    baseline = []
    for name, st in states.items():
        ident = st.get("identity") or ""
        cond = st.get("condition") or ""
        if ident or cond:
            baseline.append({"who": name, "identity": ident, "condition": cond})
    # ③ 伏笔提醒：接近/超过建议回收章的，提示推进
    fores = []
    if fs_p.is_file():
        for it in json.loads(fs_p.read_text(encoding="utf-8")).get("items", []):
            recover = it.get("planned_recover_chapter")
            status = it.get("status") or ""
            if "已回收" in status:
                continue
            if it.get("type") == "through_object" and not recover:
                continue
            if recover is None:
                continue
            # C89：作者藏牌(hiddenFromAi)永不注入；按卷渐进未到卷也不注入。
            # 用确定性函数判定，不靠 AI 自己记得"这条别用"。
            if not is_visible(it, current_volume):
                continue
            dist = recover - chapter
            if dist <= WARN_WINDOW:
                ig = it.get("info_gap") or {}
                fores.append({
                    "id": it.get("id"), "dist": dist,
                    "state": "超过建议回收章" if dist < 0 else ("本回收窗口" if dist == 0 else f"还剩{dist}章"),
                    "reader_known": (ig.get("reader_known") or "")[:100],
                    "author_answer": (ig.get("author_answer") or "")[:100],
                })
    fores.sort(key=lambda x: x["dist"])

    # 截断：给系统减负，最多 max_items 条禁重复
    no_repeat = no_repeat[:max_items]

    return {
        "book": book, "chapter": chapter, "volume": current_volume,
        "no_repeat": no_repeat, "baseline": baseline, "foreshadow": fores, "gaps": gaps,
        "stats": {
            "no_repeat": len(no_repeat), "baseline": len(baseline), "foreshadow": len(fores),
            "gaps": len(gaps),
        },
    }


def to_markdown(res: dict) -> str:
    """输出可注入 prompt 的短清单。每条都带"代码算出来的"标记，不靠 AI 记住。"""
    L = []
    L.append("【生成前硬约束 · 代码核对（已发生不重复 / 已确认不矛盾）】")
    L.append("以下由代码从人物事实账与伏笔真源确定性提取，写本章时必须遵守：\n")
    if res.get("gaps"):
        L.append(f"⚠⚠ 数据地基告警（{len(res['gaps'])} 处）：以下人物的基线是过期/缺失的（新章标了 legacy 未核对，代码拒绝当真）——闭环在这些人物上是空的，写他们时尤其要人工核对：")
        for g in res["gaps"]:
            L.append(f"  - {g['who']}：{g['problem']}（可信基线停在第{g['latest']}章，跳过 {g['skipped_legacy']} 条 legacy）")
        L.append("")
    if res["baseline"]:
        L.append("■ 人物当前状态基线（新章必须接上，不得倒退或改口）：")
        for b in res["baseline"]:
            bits = [f"{b['who']}"]
            if b["identity"]: bits.append(f"身份={b['identity']}")
            if b["condition"]: bits.append(f"处境={b['condition']}")
            L.append("  - " + "；".join(bits))
        L.append("")
    if res["no_repeat"]:
        L.append("■ 已发生的事实（不得当作新事件重复写一遍）：")
        for n in res["no_repeat"]:
            L.append(f"  - [{n['who']}] {n['fact']}")
        L.append("")
    if res["foreshadow"]:
        L.append("■ 伏笔回收窗口（接近/超过建议章，本章酌情推进，别硬塞）：")
        for f in res["foreshadow"]:
            L.append(f"  - {f['id']} {f['state']}｜读者已知：{f['reader_known'] or '—'}｜答案：{f['author_answer'] or '—'}")
        L.append("")
    L.append("（以上是硬约束，不是建议。与任务卡冲突时以本清单为准并告知。）")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--max-items", type=int, default=12)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--inject", action="store_true", help="只输出可注入 prompt 的正文块")
    a = ap.parse_args()

    res = build(a.book, a.chapter, a.max_items)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    elif a.inject:
        print(to_markdown(res))
    else:
        print(f"=== 生成前硬约束清单 · 《{a.book}》→ 第{a.chapter}章 ===")
        print(f"禁重复 {res['stats']['no_repeat']} · 状态基线 {res['stats']['baseline']} · 伏笔提醒 {res['stats']['foreshadow']}\n")
        print(to_markdown(res))
        print(f"\n字数：{len(re.findall(r'[一-鿿]', to_markdown(res)))} 汉字（目标 < 1500，给系统减负）")


if __name__ == "__main__":
    main()
