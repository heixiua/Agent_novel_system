#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""数字门禁（MiroFish 方案 P1，2026-12-10 落地）。

判什么（只做机械可判的，不判"账通不通"）：
  P1 ① 正文出现的**受管金额/期限/日期**，找不到 canon/numbers.json 里的同值或 alias
        —— 典型："欠条"出处不明的数字、"四两七"这类幻觉数
  P1 ② forbidden 列表里的值出现（已知错数/错日期）
  P2 ③ 受管事实在正文出现但只出现一次且无上下文（提示挂空，交人判）

不判（交给 ledger_check / 质检）：
  - 换算是否成立（两/钱/文）
  - 账是不是同一条账、能不能算平
  - 数字复读密度（那是文风量化）

只用 stdlib，不引入依赖；传入 numbers dict 与 text，纯函数好测。
"""
from __future__ import annotations

import re
from typing import Any


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).strip()


def _collect_tokens(numbers: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """从 numbers.json 收集所有合法字面 → 规范 key；返回 (tokens, token→key)。"""
    token_key: dict[str, str] = {}
    for fact in numbers.get("facts") or []:
        if not isinstance(fact, dict):
            continue
        key = str(fact.get("key") or "")
        for v in [fact.get("value") or ""] + list(fact.get("aliases") or []):
            v = _norm(v)
            if len(v) >= 2:                      # 单字不收（"三"会满屏命中）
                token_key.setdefault(v, key)
    # 长串优先匹配，避免"二钱"先于"二钱一分"命中
    tokens = sorted(token_key, key=len, reverse=True)
    return tokens, token_key


def check_numbers(text: str, numbers: dict[str, Any]) -> dict[str, Any]:
    """跑数字门禁。返回 {ok, issues:[{level,kind,detail,hint}], stats}。"""
    issues: list[dict[str, str]] = []
    if not (text or "").strip():
        return {"ok": True, "issues": [], "stats": {"skipped": "empty_text"}}
    if not numbers or not (numbers.get("facts") or []):
        return {"ok": True, "issues": [], "stats": {"skipped": "no_numbers_json"}}

    tokens, token_key = _collect_tokens(numbers)
    if not tokens:
        return {"ok": True, "issues": [], "stats": {"skipped": "no_tokens"}}

    body = _norm(text)

    # ① forbidden：禁值若是某个合法值的子串（如「一钱五」⊂「一钱五分」），不算命中
    hits_forbidden: list[str] = []
    for bad in numbers.get("forbidden") or []:
        bad = _norm(bad)
        if not bad or bad not in body:
            continue
        # 检查禁值出现的位置是否处于更长的合法 token 内部
        covered = False
        for m in re.finditer(re.escape(bad), body):
            seg = body[max(0, m.start() - 3): m.end() + 3]
            if any(bad in t and len(t) > len(bad) and t in seg for t in tokens):
                continue           # 这一处属于合法更长值，跳过
            covered = True
            break
        if covered:
            hits_forbidden.append(bad)
    for bad in hits_forbidden:
        issues.append({
            "level": "P1", "kind": "数字-禁值",
            "detail": f"出现禁用数「{bad}」（canon/numbers.json forbidden）",
            "hint": "改成 numbers.json facts 里登记的同值；不许自造金额/日期",
        })

    # ② 受管"形态"出现的数字：扫中文金额/日期/期限字面，
    #    只要长得像受管值（含 两/钱/分/日/月/章 期限）却不在合法表里 → P1
    managed_pat = re.compile(
        r"[〇零一二三四五六七八九十百千万]{1,6}(?:两|钱|分|斗|文|日|月)|"
        r"(?:限|到期|前)[〇零一二三四五六七八九十百千万]{1,4}日"
    )
    raw_hits = managed_pat.findall(body)
    seen: set[str] = set()
    unknown: list[str] = []
    for h in raw_hits:
        h = _norm(h)
        if not h or h in seen:
            continue
        seen.add(h)
        # 命中合法 token（完整或作为子串）就放行
        if any(h in t or t in h for t in tokens):
            continue
        unknown.append(h)

    # 只报"明确是金额/期限"的；"三斗"这类词本身已在 facts 的会放行
    for h in unknown[:12]:
        issues.append({
            "level": "P1", "kind": "数字-未登记",
            "detail": f"正文数字「{h}」不在 canon/numbers.json 的 facts/aliases 里",
            "hint": "要么改用登记过的数，要么先把这个数登记进 facts（并写明出处）",
        })

    # ③ 受管事实出现次数（提示挂空，不阻断）
    single: list[str] = []
    for t in tokens:
        c = body.count(t)
        if c == 1:
            single.append(f"{t}({token_key[t]})")
    for s in single[:8]:
        issues.append({
            "level": "P2", "kind": "数字-单次",
            "detail": f"受管数 {s} 全章只出现 1 次——挂空了吗？",
            "hint": "要么补它的来路/用途，要么确认它只是背景数",
        })

    return {
        "ok": True,
        "issues": issues,
        "stats": {
            "facts": len(numbers.get("facts") or []),
            "tokens": len(tokens),
            "forbidden_hits": len(hits_forbidden),
            "unknown_numbers": len(unknown),
            "single_use": len(single),
            "body_han": len(re.findall(r"[\u4e00-\u9fff]", text)),
        },
    }


def main() -> int:
    import argparse
    import json
    from pathlib import Path

    ap = argparse.ArgumentParser(description="数字门禁：正文数字必须在 numbers.json 登记")
    ap.add_argument("--text", required=True, help="正文文件")
    ap.add_argument("--numbers", required=True, help="canon/numbers.json")
    a = ap.parse_args()
    text = Path(a.text).read_text(encoding="utf-8-sig")
    numbers = json.loads(Path(a.numbers).read_text(encoding="utf-8-sig"))
    r = check_numbers(text, numbers)
    for i in r["issues"]:
        print(f"  [{i['level']}] {i['kind']}: {i['detail']}")
    print("stats:", r["stats"])
    return 1 if any(i["level"] == "P1" for i in r["issues"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
