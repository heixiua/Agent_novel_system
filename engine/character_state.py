#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""character_state.py —— 人物状态按章取（C32 跨章倒灌的止血层）。

病：characters.json 的 current_state 是「最近一次写作时的快照」，带 chapter 号（第6/5/4章），
但注入给第 N 章作家时是整份塞进去的 —— 第 2 章就会拿到第 6 章才该知道的事（"他知道得太早"）。

修法（不靠人自觉，靠取数函数）：
  · characters.json  只留**静态层**（声纹/分级/debut/欲望/恐惧/底线/抉择），不含任何"第几章"状态
  · character_state.json 存**滚动层**：{人名: [{chapter, state, source}]}
  · 注入一律走 state_at(book, name, n)：取 chapter <= n 的**最新一条**；没有就返回 None，
    调用方必须降级为「未记录，只可按 debut 写，禁止引用后果」，不许回落到未来条目。

判据（可机器核）：
  · rolling 章号必须正整数、严格递增、不重复
  · state_at 返回条目的 chapter 永远 <= 请求的 n（逻辑兜底）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"

STATIC_KEYS = ("id", "tier", "voice", "syntax_ban", "span", "trigger", "debut",
               "aliases", "address", "static")
STATE_FIELDS = ("identity", "condition", "knows", "unknown", "hiding", "notes")


def _jp(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def chars_path(book: str) -> Path:
    return BOOKS / book / "canon" / "characters.json"


def state_path(book: str) -> Path:
    return BOOKS / book / "canon" / "character_state.json"


def load_static(book: str) -> list[dict]:
    d = _jp(chars_path(book))
    return d.get("characters") or []


def load_rolling(book: str) -> dict:
    d = _jp(state_path(book))
    return d.get("characters") or {}


def rolling_for(book: str, name: str, include_legacy: bool = False) -> list[dict]:
    lst = load_rolling(book).get(name) or []
    if include_legacy:
        return lst
    # legacy = 旧稿迁来的，未经已收单定稿核对；不许参与注入取数（否则旧稿事实当基线）
    return [e for e in lst if not e.get("legacy")]


def state_at(book: str, name: str, n: int) -> dict | None:
    """写第 n 章时该角色**可信**的状态 = 第 n-1 章末（含更早）。

    关键语义：rolling 的 chapter 是「该状态成立于第几章末」。
    写第 n 章时，第 n 章自己的末状态还没发生 —— 拿它＝剧透（第2章记录写着「本章宣判杖一百」，
    塞给正在写第2章的人就是预告结局）。所以只取 chapter <= n-1。
    没有就 None，绝不回落到未来条目。
    """
    limit = n - 1
    best = None
    for e in rolling_for(book, name):
        ch = e.get("chapter")
        if not isinstance(ch, int):
            continue
        if ch <= limit and (best is None or ch >= best.get("chapter", 0)):
            best = e
    if best is not None and best.get("chapter", 0) > limit:  # 逻辑兜底
        return None
    return best


def future_entries(book: str, name: str, n: int) -> list[dict]:
    """写第 n 章时**不可见**的条目（第 n 章末及以后）。"""
    return [e for e in rolling_for(book, name)
            if isinstance(e.get("chapter"), int) and e["chapter"] > n - 1]


def validate(book: str) -> list[str]:
    """返回问题清单（空=合法）。state_check.py 直接用它。"""
    out = []
    for name, lst in load_rolling(book).items():
        if not isinstance(lst, list):
            out.append(f"{name}: rolling 不是数组")
            continue
        last = -1
        seen = set()
        for e in lst:
            ch = e.get("chapter")
            if not isinstance(ch, int) or ch < 1:
                out.append(f"{name}: chapter 不是正整数（{ch!r}）")
                continue
            if e.get("legacy"):
                continue          # 旧稿档案：只核章号类型，不参与取数，允许与现行同章号
            if ch in seen:
                out.append(f"{name}: 第{ch}章 重复登记")
            if ch < last:
                out.append(f"{name}: 章号倒退（{last}→{ch}）")
            seen.add(ch)
            last = max(last, ch)
            st = e.get("state")
            if not isinstance(st, dict) or not st:
                out.append(f"{name}: 第{ch}章 state 为空")
    # 旧字段未清＝旧读端仍可能直读
    for c in load_static(book):
        cs = c.get("current_state")
        if isinstance(cs, dict) and cs:
            out.append(f"{c.get('id')}: characters.json 仍存 current_state（应迁入 character_state.json，否则旧读端会直读）")
    return out


def view_text(book: str, n: int, names: list[str] | None = None) -> str:
    """注入用视图：静态层 + 第 n 章状态（缺失显式标明，不静默回落）。"""
    rows = []
    cast = load_static(book)
    if names:
        cast = [c for c in cast if c.get("id") in names]
    for c in cast:
        nm = c.get("id")
        head = f"【{nm}】tier={c.get('tier') or '?'}"
        st = c.get("static") or {}
        line2 = []
        for k, label in (("core_desire", "欲望"), ("core_fear", "恐惧"), ("bottom_line", "底线")):
            v = st.get(k) or "UNVERIFIED"
            line2.append(f"{label}={v}")
        dec = st.get("decision_pattern") or "UNVERIFIED"
        rows.append(head + "｜" + "／".join(line2) + f"｜压力下第一反应={dec}")
        v = c.get("voice")
        if v:
            rows.append(f"  声纹：{v}")
        e = state_at(book, nm, n)
        if e:
            s = e.get("state") or {}
            rows.append(f"  第{n}章时状态（记录于第{e.get('chapter')}章末）：")
            for k in STATE_FIELDS:
                if s.get(k):
                    val = s[k]
                    if isinstance(val, list):
                        val = "；".join(str(x) for x in val)
                    rows.append(f"    {k}: {val}")
        else:
            fut = future_entries(book, nm, n)
            tag = (f"（有 {len(fut)} 条第{n}章末及以后的记录，已按章屏蔽）" if fut else "")
            rows.append(f"  第{n}章开工状态（截至第{n-1}章末）：**未记录**{tag}｜"
                        f"只可按 debut/已交正文写，禁止引用本章及后续章的知情、后果、结局。")
        rows.append("")
    return "\n".join(rows).strip()


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="人物状态按章取（C32）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, default=0)
    ap.add_argument("--names", default="", help="逗号分隔；空=全部")
    ap.add_argument("--validate", action="store_true")
    a = ap.parse_args()
    book_dir = BOOKS / a.book
    if not book_dir.is_dir():
        print(f"✗ 无书库: {book_dir}")
        return 2
    if a.validate:
        probs = validate(a.book)
        for p in probs:
            print("✗ " + p)
        print(f"[character_state] 问题 {len(probs)} 条")
        return 2 if probs else 0
    if not a.chapter:
        print("需要 --chapter")
        return 2
    names = [x.strip() for x in a.names.split(",") if x.strip()] or None
    print(view_text(a.book, a.chapter, names))
    return 0


if __name__ == "__main__":
    sys.exit(main())
