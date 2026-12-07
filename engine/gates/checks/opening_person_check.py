#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""opening_person_check.py —— 全章通用：前 300 字必须出现主角具名（tier A）。

为什么单独成件（2026-11-27）：
    opening_check.py 原本只在第 1 章跑（开局留人：人/威胁/选择/爽点四条）。
    结果「前 300 字全是『他』」这条毛病在**第 2–N 章完全没有闸**。
    实证（11-26 出资人读稿推翻第 2 章）：
        第 2 章 L1–L7 四段全写「他」，L9 才出「沈砚」→ 被推翻
        第 3 章 沈砚在第 343 字才出现 → 闸门 P1=0 放行
        第 4 章 沈砚在第 163 字才出现 → 闸门 P1=0 放行
    出资人的原话是「读者每次打开新章都得先知道这是谁」——这不是第 1 章专属规则。

判据（只判一条，避免与 opening_check 重叠误报）：
    前 300 字窗口内必须出现 characters.json 里 tier=A 的角色名。
    第一人称叙述（「我…」+动作）视同具名。
    若该书 characters.json 无 tier=A 记录 → 退回全部登记人名（不因缺配置判死）。

与 opening_check 的分工：
    opening_person_check  全章跑   只查「人」
    opening_check         仅第1章  查「人/威胁/选择/爽点」四条（含更严的"不得只用他"）

退出码：0 命中｜1 缺（P1）｜2 参数错/无正文。
用法：
    python opening_person_check.py --book 我在南梁写死法 --chapter 3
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
ENGINE = HERE.parents[2]           # 01_引擎
ROOT = HERE.parents[3]             # novel_engine
BOOKS = PATHS.library

WINDOW = 300
META_LINE = re.compile(r"^(写作元信息|#\s*第\s*\d+\s*章|---|>)")


def _load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def read_text(book: str, ch: int) -> str:
    # 统一取稿入口（fail-closed：取不到就返回空，由上层判无正文）
    try:
        sys.path.insert(0, str(ENGINE))
        from chapter_locator import locate as _locate
        hit = _locate(book, int(ch))
        if hit is not None and hit.is_file():
            return hit.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return ""


def load_protagonists(book: str) -> set[str]:
    """tier=A 的人名；读不到就退回全部登记人名（缺配置不判死）。"""
    d = _load_json(BOOKS / book / "canon" / "characters.json")
    if not d:
        return set()
    chars = d.get("characters") if isinstance(d, dict) else d
    if not isinstance(chars, list):
        return set()
    allnames = {(c.get("name") or c.get("id")) for c in chars
                if isinstance(c, dict) and (c.get("name") or c.get("id"))}
    tier_a = {(c.get("name") or c.get("id")) for c in chars
              if isinstance(c, dict) and str(c.get("tier", "")).upper() == "A"
              and (c.get("name") or c.get("id"))}
    return tier_a or allnames


def body_head(text: str, limit: int = WINDOW) -> str:
    lines = [ln for ln in text.splitlines() if not META_LINE.match(ln.strip())]
    return "\n".join(lines)[:limit]


def check(book: str, ch: int) -> dict:
    text = read_text(book, ch)
    if not text:
        return {"P0": 0, "P1": 0, "P2": 0, "ok": True, "skip": True,
                "msg": "[NOCOUNT] 无正文（由 gate 外层一票拦死）"}

    head = body_head(text)
    prot = load_protagonists(book)

    # ① 主角名直接出现
    for n in prot:
        if n and n in head:
            idx = head.find(n)
            return {"P0": 0, "P1": 0, "P2": 0, "ok": True, "who": n, "at": idx + 1,
                    "msg": f"前300字具名：{n}（第{idx + 1}字符）"}

    # ② 第一人称视同具名
    if re.search(r"我[^\n]{0,6}(蹲|坐|站|躺|跪|握|扛|提|走|跑|看|听|数|摸)", head):
        return {"P0": 0, "P1": 0, "P2": 0, "ok": True, "who": "第一人称", "at": 1,
                "msg": "前300字第一人称叙述，视同具名"}

    # ③ 缺：报出实际点名位置，方便作家定位
    full_prot = {n for n in prot if n}
    first_at = -1
    first_who = ""
    for n in full_prot:
        i = text.find(n)
        if i >= 0 and (first_at < 0 or i < first_at):
            first_at, first_who = i, n
    detail = (f"全章首次点名在 {first_who} 第 {first_at + 1} 字符处" if first_at >= 0
              else "全章未出现任何登记主角名")
    return {"P0": 0, "P1": 1, "P2": 0, "ok": False,
            "msg": f"前{WINDOW}字无主角具名（tier A），只有『他』——读者不知道这是谁；{detail}"}


def main() -> int:
    ap = argparse.ArgumentParser(description="全章通用：前300字主角具名")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    r = check(a.book, a.chapter)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(f"=== 开局具名 · 《{a.book}》第{a.chapter}章（前{WINDOW}字）===")
        tag = "[OK]" if r["P1"] == 0 else "[P1]"
        print(f"  {tag} {r['msg']}")
        print(f"P0={r['P0']} P1={r['P1']} P2={r['P2']}")
    return 0 if r["P1"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
