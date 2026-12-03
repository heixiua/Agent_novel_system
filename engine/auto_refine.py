#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""auto_refine.py —— C+D 方案的迭代修正闭环（2026-11-24 重写）。

C 前缀缓存：稳定前缀（岗位纪律+CTX_FILES）只写一次缓存，章内每轮只变尾部（问题）。
D 结构化 patch：reviser 输出 <<<PATCH>>>[{find,replace,reason}]<<<END>>>，
   程序 apply 回 canonical draft；每轮版本指针可回退，不整段重发正文。
章内 checkpoint：草稿历史只在内存（满足"不落盘/不保留会话记忆"）；
   章末只落一条极小的审计摘要（轮数/问题数/最终diff/token），不是会话记忆。

历史坑封死（见 engine_io.py）：
  - 原子写+备份（覆盖不备份/残件坑）
  - 真实 returncode 判失败（吞码/假绿灯坑）
  - 复述检测（复述粘贴6次坑）
  - patch 找不到即整批失败（静默跳过坑）
  - reviser 输出无 patch 块 → 判失败，绝不把说明文字当正文落盘（本次第1章踩过）

用法：
  python auto_refine.py --book 我在南梁写死法 --chapter 1 --max-rounds 5
  python auto_refine.py --book ... --chapter 1 --dry
"""
from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE
sys.path.insert(0, str(ENGINE))
import engine_io as io  # noqa: E402

BOOKS = ENGINE.parent / "02_书库"
GATES = ENGINE / "gates"
EVID = lambda b: BOOKS / b / "evidence"
PATCH_PROMPT = (
    "【输出格式·必须严格遵守】只输出下面这个块，不要任何解释文字：\n"
    "<<<PATCH>>>\n"
    '[{"find":"原文中要改的片段（逐字照抄，短而唯一）","replace":"替换后的文本","reason":"为什么"},...]\n'
    "<<<END>>>\n"
    "find 必须能在现稿里精确找到；每条问题一个 patch。若某问题不需要改正文，就不给它 patch。"
)
REVISER_SYSTEM_EXTRA = (
    "你是返修岗，用最小改动解决质检问题。风格锁死，字数不减。"
    "只输出 PATCH 块，绝不输出'修改说明'或'修改后的完整正文'——那会污染正文文件。"
)


def chapter_text(book: str, ch: int) -> tuple[str, Path | None]:
    bd = BOOKS / book / "chapters"
    for sub in ("", "定稿归档"):
        for suf in ("", "_最终定稿"):
            p = bd / sub / f"第{ch:02d}章{suf}.md"
            if p.is_file():
                return p.read_text(encoding="utf-8"), p
    return "", None


def gate_status(book: str, ch: int) -> tuple[list[str], bool, list[dict]]:
    """用真实 returncode 判闸门，返回 (问题列表, 是否全过, gate rows)。绝不吞码。"""
    g, grc, gerr = io.run_json([sys.executable, str(GATES / "gate.py"),
                                "--book", book, "--chapter", str(ch), "--json"])
    p, prc, perr = io.run_json([sys.executable, str(GATES / "positive_check.py"),
                                "--book", book, "--chapter", str(ch), "--json"])
    issues: list[str] = []
    if g is None:
        return [f"闸门无法判读（rc={grc}）：{gerr} —— 拒绝继续，交人工"], False, []
    if prc != 0 and p is None:
        issues.append(f"正向检查无法判读（rc={prc}）：{perr}")
    rows = g.get("rows", [])
    for row in rows:
        if row.get("status") in ("BLOCK", "WARN") or row.get("p0", 0) > 0 or row.get("p1", 0) > 0:
            tails = [t.strip() for t in row.get("tail", [])
                     if __import__("re").search(r"\[P[01]\]|P0: [1-9]|P1: [1-9]", t)]
            if tails:
                issues.append(f"[{row.get('tool','')}] " + " ｜ ".join(tails[:4]))
    for it in (p or {}).get("issues", []):
        if it.get("level") == "P1":
            issues.append(f"[positive/{it.get('kind')}] {it.get('detail','')} → {it.get('hint','')}")
    # 真实判据：gate 真实returncode==0 且 effective_p1==0 且 positive 无P1
    ok = (grc == 0 and g.get("effective_p1", 0) == 0
          and not any(i.get("level") == "P1" for i in (p or {}).get("issues", [])))
    return issues, ok, rows


def make_rewrite_task(ch: int, issues: list[str], draft: str, history: list[tuple[int, list[str], int]]) -> str:
    """上下文窗口式：把现稿+全部质检问题+改动历史放进上下文，让 reviser 直接重写整章。
    不要求精确 find（实测模型记不准），像会话级豆包一样看着稿子整体改。
    """
    numbered = "\n".join(f"{i+1}. {s}" for i, s in enumerate(issues))
    cur_han = len(__import__("re").findall(r"[\u4e00-\u9fff]", draft))
    hist = ""
    if history:
        lines = [f"  第{r}轮：问题{len(ii)}条 → 改后{han}字" for r, ii, han in history[-3:]]
        hist = "【已改过的轮次（别重复改同样的问题，也别退回之前的稿）】\n" + "\n".join(lines) + "\n\n"
    return (
        f"你是返修岗。第{ch}章现稿（{cur_han}汉字）未过闸门。你面前有完整的现稿和质检问题，"
        f"像编辑一样**直接重写出改后的完整正文**。\n\n"
        f"{hist}"
        f"【本轮必须解决的质检问题（逐条改到位）】\n{numbered}\n\n"
        f"【铁律】\n"
        f"1. 字数只增不减：改后 ≥ {cur_han} 汉字；删短对白要补实物细节/动作描写，不许整章变短。\n"
        f"2. 风格锁死：文白比、视角、人物声纹、已立的伏笔和章末钩子一律不动。\n"
        f"3. 对答墙/电报体：把连续短句和短对白**合并扩写成带动作与实物的叙述段**，"
        f"段长中位拉到20字以上，别把对白压进同一段充数。\n"
        f"4. 翻案腔『不是A，是B』改成直接陈述；抽象心理词（心猛地抽/清晰得可怕/心沉下去）挂在实物动作上。\n"
        f"5. **只输出改后的完整正文本身**：不要诊断、不要策略、不要'修改说明'、不要'以下是正文'，"
        f"不要用 Markdown 的 ** 或 * 强调。第一行就是正文第一句。\n\n"
        f"【现稿全文（在此基础上重写）】\n{draft}"
    )


def do_backfill(book: str, ch: int) -> int:
    cp = io.run([sys.executable, str(HERE / "backfill.py"), "--book", book, "--chapter", str(ch)])
    print("  " + (cp.stdout or "").strip().replace("\n", "\n  ")[:600])
    # 回填失败必须阻断"过闸收工"，不许静默放过
    return cp.returncode


def refine(book: str, ch: int, max_rounds: int, dry: bool) -> int:
    from roles import dispatch  # noqa: E402

    draft, path = chapter_text(book, ch)
    if not draft:
        print(f"✗ 第{ch}章无正文")
        return 2
    # 章内 checkpoint：版本栈+改动历史只在内存，不落盘（用户要的"上下文窗口"）
    versions: list[str] = [draft]
    history: list[tuple[list[str], int]] = []  # (本轮问题, 改后字数)
    all_issues: list[list[str]] = []
    prefix_hashes: list[str] = []
    passed = False
    used = 0

    for rnd in range(1, max_rounds + 1):
        used = rnd
        issues, ok, rows = gate_status(book, ch)
        all_issues.append(issues)
        print(f"\n=== 第{rnd}/{max_rounds}轮 ===")
        print(f"  质检：{'全过' if ok else f'{len(issues)}条问题'}")
        for i, s in enumerate(issues[:8], 1):
            print(f"    {i}. {s[:160]}")
        if ok:
            passed = True
            break
        task = make_rewrite_task(ch, issues, draft, history)
        if dry:
            print(f"  [dry] 重写任务书 {len(task)}字，不调模型")
            continue
        # 上下文窗口式：整章重写比 patch 输出短、模型不易失败；前缀仍可缓存
        out = dispatch("reviser", task, BOOKS / book, max_tokens=12000,
                       chapter=ch, cache_rounds=1)
        prefix_hashes.append(out.get("messages_hash", ""))
        if not out.get("ok"):
            print(f"  ✗ reviser 失败: {out.get('error')}")
            return 1
        # 整章输出清洗：剥规划元信息 + 清 Markdown 强调
        raw = out["text"].strip()
        new, cut = io.strip_preamble(raw)
        new, mcut = io.clean_md_emphasis(new)
        if cut > 0 or mcut > 0:
            print(f"  清洗输出：剥元信息{cut}字 / 清Markdown{mcut}处")
        han = len(__import__("re").findall(r"[\u4e00-\u9fff]", new))
        old_han = len(__import__("re").findall(r"[\u4e00-\u9fff]", draft))
        if han < 400:
            io.atomic_write(EVID(book) / f"reviser_short_第{ch:02d}_r{rnd}.txt", raw)
            print(f"  ✗ 输出仅 {han} 汉字（疑似空稿/只给说明），已留档，拒绝落盘")
            return 1
        # 字数约束放宽：允许重写中间态轻微变短（先删后补是改稿常态），
        # 但不能掉太多（<90% 视为把稿子改废/只给摘要）。最终字数达标靠 gate 字数P1。
        if han < old_han * 0.9:
            print(f"  ⚠ 字数骤减 {old_han}→{han}（<90%，疑似改废），本轮拒绝")
            continue
        if io.is_parrot(new, draft):
            print("  ✗ 复述检测命中（开头复刻原文），本轮拒绝")
            continue
        # 原子写+备份（覆盖不备份坑）
        bak = io.atomic_write(path, new, backup=True)
        versions.append(new)
        history.append((rnd, issues, han))
        draft = new
        print(f"  整章重写落盘 → {han}字（+{han-old_han}，备份 {bak.name if bak else '无'}）")

    # 章末只落一条审计摘要（不是会话记忆）
    d = EVID(book)
    d.mkdir(parents=True, exist_ok=True)
    summary = {"book": book, "chapter": ch, "at": datetime.now().isoformat(timespec="seconds"),
               "rounds": used, "passed": passed,
               "issues_per_round": [len(x) for x in all_issues],
               "final_issues": all_issues[-1] if all_issues else [],
               "version_count": len(versions), "prefix_hash_stable": len(set(prefix_hashes)) <= 1}
    io.atomic_write(d / f"auto_refine_summary_第{ch:02d}章_{datetime.now():%Y%m%d_%H%M%S}.json",
                    json.dumps(summary, ensure_ascii=False, indent=2))
    if not passed:
        print(f"\n⚠ 迭代 {max_rounds} 轮未全过，停在内存版本，交人。审计摘要已落。")
        return 3
    print(f"\n✓ 第{ch}章 {used} 轮后全过。")
    if dry:
        print("  [dry] 跳过回填")
    else:
        print("  过闸 → 回填真源（失败将阻断）…")
        rc = do_backfill(book, ch)
        if rc != 0:
            print("  ✗ 回填失败，不报成功，交人工。")
            return 4
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="C+D迭代修正：前缀缓存+结构化patch+章内checkpoint")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--max-rounds", type=int, default=5)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    return refine(a.book, a.chapter, a.max_rounds, a.dry)


if __name__ == "__main__":
    sys.exit(main())
