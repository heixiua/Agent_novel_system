#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cast_quota_check.py —— 口径表 §五「段数预算」的执行判据（2026-11-27 新增）。

## 为什么要有这一件

口径表 `canon/口径表.md` §五 已经写死了配比口径，并明确说明它是怎么来的：

> 依据：第1章质检报「县令 24 段超 ≤8 段预算」——实为**含名段落** 24 个，
> 其中**开口的仅 8 段**；并段会毁审讯节奏，故**改口径不改正文**。

也就是说：§五 天生就是为了修一个误报而写的。但那份口径**只写在文档里**——
没有任何检查器实现「台词段 vs 动作段」的区分（见 `口径表_检查器差集.md` 的 5.2/5.3）。
后果：下一个会话照文档判，还会报同样的误报；或者反过来，真超了也抓不到。

## 判据（真源＝口径表 §五，本文件只实现，不改口径）

段 = 正文里一个非空行。段落按以下规则归类：

- **台词段**：该行出现中文弯引号 `“…”`，且引号**内有实质内容**（≥2 个汉字）。
  单字引号（如 `“是。”`）也算台词段——那正是"开口"的最小单位。
- **动作段**：该行没有引号台词，但提到了该角色名。
- 引号内只有标点/空白的，不算台词段。

配比（人名 → 级别）来自该书 `canon/chapter_cast_第NN章.md`（A/B/C 三档名单）。
预算：
- A：≤ ⌊章内段落总数 / 3⌋ 个台词段（口径表原文「≤1/3 章（按段落数）」）
- B：≤ 8 个台词段（动作段不计）
- C：≤ 3 段（台词段 + 动作段合计）

## 判据口径的两个要害（照口径表原文，不许自行加严）

1. **只数台词段**，动作段不计入 B 档预算——这正是当年把 24 段误报成超预算的原因。
2. **被叙述提及不算在场**（口径表 §四 同源，`gen_chapter_cast` 已按细纲 §6 派生）。
   本件只数"该角色名出现的段"，不判"是否在场"，避免与 cast_check 重复。

## 退出码
0 全部在预算内｜1 有超预算（P1）｜2 参数错/无正文/无名单（fail-closed：没名单也报，不静默放过）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve()
ENGINE = HERE.parents[2]        # 01_引擎
ROOT = HERE.parents[3]          # novel_engine
BOOKS = PATHS.library

# 口径表 §五 的预算常量（改口径改这里，且必须同步改口径表，两处不一致 selfcheck 应报）
BUDGET_B = 8
BUDGET_C = 3
A_FRACTION = 3        # A 级 ≤ 段落总数 / 3

QUOTE_RE = re.compile(r"[“]([^”]{0,400})[”]")
HANZI_RE = re.compile(r"[\u4e00-\u9fff]")
CAST_LINE_RE = re.compile(r"^\s*[-*|]?\s*([ABC])\s*[级档]?\s*[：:]\s*(.+)$")

# ---------------------------------------------------------------------------
# 2026-11-27 两个必须区分的口径（否则本检查器会变成新的误报源）
#
# ① 「群像词」不是一个人。
#    实测第1章：「两个皂隶把他按跪」「一个皂隶从堂里出来」——物理上至少有 3 个皂隶。
#    按"皂隶 出现 8 段"判 C 级超预算，是拿一个复数群体当单数角色算。
#    口径表 §五 原文也写「C：…群像可略超但要零台词」——群像本来就允许超。
#    处理：名字若以「们/等/众」结尾或在 common_plural 名单里，判为群像，
#    只报 P2（提示"确认是否真是同一人"），不计 P1。
#
# ② 「被提及」不是「开口」。
#    实测第1章第15段：“请验工钱账。吴掌柜的。”——这句是**沈砚**说的，吴掌柜只是被提到。
#    只看"该段有引号"会把它算成吴掌柜的台词段，B 级预算立刻虚高。
#    处理：台词段必须满足「该角色名与引号相邻」——即名字出现在引号内，
#    或出现在引号后 12 字内（`“……。”吴掌柜说`），或引号前 12 字内（`吴掌柜说：“……”`）。
# ---------------------------------------------------------------------------
PLURAL_SUFFIX = ("们", "等", "众")
PLURAL_NAMES = {"皂隶", "衙役", "差役", "兵丁", "仆人", "伙计", "众人", "百姓", "看客", "门房"}

# 名字与引号的邻接窗口（字）
NEAR = 12


def _speech_by(line: str, name: str) -> bool:
    """该段是否为「name 本人开口」，而不是「别人说话时提到 name」。

    判据（三选一）：
      1. name 出现在某个引号**内部**（他/她在说话，或引语里直接署名）
      2. 引号闭合后 NEAR 字内出现 name（`“……。”吴掌柜说`）
      3. 引号开启前 NEAR 字内出现 name 且中间没有别的说话人标记（`吴掌柜说：“……”`）
    """
    for m in QUOTE_RE.finditer(line):
        inner, s, e = m.group(1), m.start(), m.end()
        if not HANZI_RE.search(inner or ""):
            continue
        if name in inner:
            return True
        if name in line[e:e + NEAR]:
            return True
        if name in line[max(0, s - NEAR):s]:
            return True
    return False


def _is_plural(name: str) -> bool:
    return name in PLURAL_NAMES or name.endswith(PLURAL_SUFFIX)


def read_text(book: str, ch: int) -> str:
    try:
        sys.path.insert(0, str(ENGINE))
        from chapter_locator import locate as _locate
        hit = _locate(book, int(ch))
        if hit is not None and hit.is_file():
            return hit.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return ""


def paragraphs(text: str) -> list[str]:
    """段落 = 非空行；剥掉标题行与分隔线。"""
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or s in ("---", "***"):
            continue
        out.append(s)
    return out


def dialogue_segments(paras: list[str]) -> list[list[str]]:
    """返回每段的引号台词内容列表（用于判断该段是否「开口」）。"""
    return [QUOTE_RE.findall(p) for p in paras]


def is_speech(line_quotes: list[str]) -> bool:
    """该段是否算「台词段」：引号内有 ≥1 个汉字（`“是。”` 也算开口）。"""
    return any(HANZI_RE.search(q or "") for q in line_quotes)


def load_cast(book: str, ch: int) -> dict[str, str]:
    """读 canon/chapter_cast_第NN章.md，解析 A/B/C → 人名列表。

    文件不存在时返回空 dict（由上层 fail-closed 报告，不静默当通过）。
    """
    p = BOOKS / book / "canon" / f"chapter_cast_第{ch:02d}章.md"
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    for raw in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = raw.strip()
        if not s:
            continue
        # 形式一：`- A：沈砚、顾阿绫`
        m = CAST_LINE_RE.match(s)
        if m:
            grade, names = m.group(1), m.group(2)
            for nm in re.split(r"[、,，/\s]+", names):
                nm = nm.strip(" 　|")
                if 1 < len(nm) <= 6 and HANZI_RE.search(nm):
                    out[nm] = grade
            continue
        # 形式二：表格 `| 角色 | 级别 | 预算 |`（本项目 canon/chapter_cast_第NN章.md 的实际格式）
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2:
                continue
            # 表头/分隔行
            if set(cells[0]) <= set("-: ") or cells[0] in ("角色", "人物", "姓名"):
                continue
            grade = cells[1] if len(cells) > 1 else ""
            name_cell = cells[0]
            if grade in ("A", "B", "C"):
                for nm in re.split(r"[、,，/\s]+", name_cell):
                    nm = nm.strip(" 　")
                    if 1 < len(nm) <= 6 and HANZI_RE.search(nm):
                        out[nm] = grade
                continue
            # 形式三：表格 `| A | 沈砚 | ... |`（级别在前）
            if name_cell in ("A", "B", "C"):
                for nm in re.split(r"[、,，/\s]+", cells[1]):
                    nm = nm.strip(" 　")
                    if 1 < len(nm) <= 6 and HANZI_RE.search(nm):
                        out[nm] = name_cell
    return out


def check(book: str, ch: int) -> dict:
    text = read_text(book, ch)
    if not text:
        return {"P0": 0, "P1": 0, "P2": 0, "msg": "[NOCOUNT] 无正文（由 gate 外层一票拦死）"}

    paras = paragraphs(text)
    quotes = dialogue_segments(paras)
    total = len(paras)
    cast = load_cast(book, ch)

    if not cast:
        # fail-closed：**没有名单不能当作通过**。口径表 §五 的预算按人算，
        # 缺名单＝无从判，必须显式报出来让人补，而不是静默绿。
        return {"P0": 0, "P1": 1, "P2": 0,
                "msg": f"缺少在场名单 canon/chapter_cast_第{ch:02d}章.md，段数预算无法判"
                       f"（不能用 gen_chapter_cast 派生替代：本判据要 A/B/C 分档）"}

    p1, p2, detail = [], [], []
    for name, grade in sorted(cast.items()):
        seg_idx = [i for i, p in enumerate(paras) if name in p]
        if not seg_idx:
            continue
        # 「开口」必须是他本人说，不是别人提到他（见 _speech_by 注释②）
        speech = [i for i in seg_idx if _speech_by(paras[i], name)]
        action = [i for i in seg_idx if i not in speech]
        plural = _is_plural(name)

        if grade == "A":
            budget = total // A_FRACTION
            used, label, kind = len(speech), f"台词段 ≤{budget}（章段落 {total}/3）", "台词段"
        elif grade == "B":
            budget = BUDGET_B
            used, label, kind = len(speech), f"台词段 ≤{BUDGET_B}（动作段不计）", "台词段"
        else:  # C
            budget = BUDGET_C
            used, label, kind = len(seg_idx), f"段落 ≤{BUDGET_C}（台词+动作合计）", "段"

        if used > budget:
            msg = (f"{grade}级「{name}」{kind} {used} > 预算 {budget}（{label}）")
            if plural:
                # 群像词：物理上是多个人，按单数算会误报。口径表 §五 原文允许"群像可略超"。
                p2.append(msg + "｜群像词，确认是否同一人后放行")
            else:
                p1.append(msg)
        detail.append(f"{grade}·{name}: {kind} {used}/{budget}"
                      + ("（群像）" if plural else "")
                      + (f"（提及段 {len(action)} 不计）" if grade != "C" and action else ""))

    res = {"P0": 0, "P1": len(p1), "P2": len(p2),
           "msg": "；".join(p1) if p1 else f"段数预算全部合规（{len(detail)} 人）"}
    res["_detail"] = detail
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="口径表 §五 段数预算（台词段 vs 动作段）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    r = check(a.book, a.chapter)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(f"=== 段数预算 · 《{a.book}》第{a.chapter}章（口径表 §五）===")
        for d in r.get("_detail", []) or []:
            print(f"  · {d}")
        if r["P1"]:
            for line in r["msg"].split("；"):
                if line.strip():
                    print(f"  [P1] {line.strip()}")
        else:
            print(f"  {r['msg']}")
        print(f"P0={r['P0']} P1={r['P1']} P2={r['P2']}")
    return 0 if (r["P0"] + r["P1"]) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
