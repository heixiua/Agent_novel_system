#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""qc_round.py —— 复检轮次机记（C23 / A2 残留）

问题（2026-11-26 盘点）：
  质检报告固定写 evidence/质检报告_第N章.md，每轮**覆盖同一个文件** →
  ① 轮次永远显示「第1轮」，第2次复检还是第1轮，历史轮次全丢；
  ② 「上次必改核对」只能靠人记上一轮改了哪 10 条，报告里缺条也没人拦。
结果：复检门只能粗判「含复检且不是第0轮」，等于没门。

本工具把轮次做成真源 + 文件版本化：
  真源 05_审核台/qc_rounds.json ← 驳回单 pending_fixes + 已完成轮次
  报告 evidence/质检报告_第N章_r<轮>.md（不覆盖）

用法：
  python qc_round.py --book <书> --chapter N next                 # 本轮该写第几轮
  python qc_round.py --book <书> --chapter N record --report <md> [--dry]
  python qc_round.py --book <书> --chapter N check                # approve 用，rc0/2
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
BOOKS = ENGINE / "02_书库"
REVIEW = ENGINE / "05_审核台"
FEEDBACK = REVIEW / "feedback"
ROUNDS = REVIEW / "qc_rounds.json"


def _body_md5(book: str, ch: int) -> str:
    """本章当前稿 md5（工作位优先、归档兜底），与 gate/approve 同口径 12 位。"""
    bd = BOOKS / book / "chapters"
    for p in (bd / f"第{ch:02d}章.md", bd / "定稿归档" / f"第{ch:02d}章.md",
              bd / "定稿归档" / f"第{ch:02d}章_最终定稿.md"):
        if p.is_file():
            return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]
    return ""


def key(book: str, ch: int) -> str:
    return f"{book}::第{ch}章"


def load() -> dict:
    if ROUNDS.is_file():
        try:
            return json.loads(ROUNDS.read_text(encoding="utf-8"))
        except Exception:
            return {"_note": "复检轮次真源；损坏时按空处理，须人核"}
    return {"_note": "复检轮次真源（qc_round.py 维护）"}


def save(d: dict) -> None:
    REVIEW.mkdir(parents=True, exist_ok=True)
    ROUNDS.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def latest_reject(book: str, ch: int) -> tuple[Path | None, dict]:
    """最近一张未作废的驳回单（void=true 的不算）。"""
    pat = f"reject_{book}_第{ch:02d}章_*.json"
    for p in sorted(FEEDBACK.glob(pat), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("void"):
            continue
        return p, d
    return None, {}


def sync(book: str, ch: int) -> dict:
    rp, rd = latest_reject(book, ch)
    d = load()
    rec = d.setdefault(key(book, ch), {})
    if rp is None:
        rec.setdefault("pending_fixes", [])
        return rec
    if rec.get("pending_from") != rp.name:
        rec["pending_fixes"] = rd.get("items") or []
        rec["pending_from"] = rp.name
        rec["pending_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save(d)
    return rec


def next_round(book: str, ch: int) -> int:
    rec = sync(book, ch)
    return max([int(r.get("n") or 0) for r in rec.get("rounds") or []] or [0]) + 1


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).upper()


def coverage(report_text: str, fixes: list[dict]) -> list[dict]:
    """逐条核「上次必改」是否在报告里被提到（按原行号 L 串为准，code 兜底）。"""
    nt = _norm(report_text)
    miss = []
    for it in fixes:
        ln = it.get("line") or ""
        code = it.get("code") or ""
        hit = (ln and _norm(ln) in nt) or (code and _norm(code) in nt)
        if not hit:
            miss.append({"line": ln, "code": code, "desc": (it.get("desc") or "")[:40]})
    return miss


def main() -> int:
    ap = argparse.ArgumentParser(description="复检轮次机记")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("next")
    sub.add_parser("check")
    p_r = sub.add_parser("record")
    p_r.add_argument("--report", required=True)
    p_r.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    rec = sync(a.book, a.chapter)
    fixes = rec.get("pending_fixes") or []
    rounds = rec.get("rounds") or []

    if a.cmd == "next":
        n = max([int(r.get("n") or 0) for r in rounds] or [0]) + 1
        print(f"本轮应写：复检｜第{n}轮")
        print(f"上轮必改待核：{len(fixes)} 条" + (f"（来源 {rec.get('pending_from')}）" if fixes else ""))
        for i, it in enumerate(fixes, 1):
            print(f"  {i}. {it.get('line')} {it.get('code')}")
        return 0

    if a.cmd == "record":
        rp = Path(a.report)
        if not rp.is_file():
            print(f"[拒绝] 报告不存在：{rp}")
            return 2
        text = rp.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"复检\s*[｜|]\s*第\s*([0-9]+)\s*轮", text)
        if not m:
            print("[拒绝] 报告缺「复检｜第 n 轮」声明 —— 没法判它是第几轮，不许覆盖同名文件")
            return 2
        n = int(m.group(1))
        exp = max([int(r.get("n") or 0) for r in rounds] or [0]) + 1
        if n != exp:
            print(f"[拒绝] 报告写「第{n}轮」，但本轮应为第{exp}轮（已完成：{[r.get('n') for r in rounds] or '无'}）")
            return 2
        if "上次必改核对" not in text:
            print("[拒绝] 报告缺「## 上次必改核对」节 —— 复检必须逐条对上次必改项")
            return 2
        # 2026-11-26：报告自己声明的稿 md5 必须等于当前稿——否则「我核的是旧稿」也能记成一轮。
        _decl = (re.search(r"稿\s*[：:｜|]\s*([0-9A-Fa-f]{8,12})", text)
                 or re.search(r"md5\s*[：:＝=]\s*([0-9A-Fa-f]{8,12})", text))
        _bm = _body_md5(a.book, a.chapter)
        if _decl and _bm:
            _rm = _decl.group(1).upper()
            if not (_bm.startswith(_rm) or _rm.startswith(_bm)):
                print(f"[拒绝] 报告声明稿 md5={_rm}，当前稿是 {_bm}——这份报告核的不是现稿，重出")
                return 2
        miss = coverage(text, fixes)
        ver = BOOKS / a.book / "evidence" / f"质检报告_第{a.chapter}章_r{n}.md"
        if a.dry:
            print(f"[dry] 轮次 {n} OK｜必改 {len(fixes)} 条，未覆盖 {len(miss)} 条")
            for x in miss:
                print(f"  ✗ 漏核：{x['line']} {x['code']}")
            print(f"[dry] 将归档为 {ver.name}，未落盘")
            return 0 if not miss else 2
        ver.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rp, ver)          # 版本化保留，不再覆盖同一份
        rec.setdefault("rounds", []).append({
            "n": n, "report": ver.name,
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "checked": len(fixes), "missing": miss,
            # 2026-11-26：复检必须绑稿。不绑的话，旧稿那轮的复检记录能给新稿背书，
            # 返修稿一次没复检也能签——这是"验收对象冻结"在质检侧的缺口。
            "body_md5": _body_md5(a.book, a.chapter),
        })
        if not miss:
            rec["pending_fixes"] = []      # 上一轮必改全部核过才清账
        save(_merge(a.book, a.chapter, rec))
        print(f"[记录] 第{n}轮 → {ver.name}｜必改 {len(fixes)} 条，漏核 {len(miss)} 条")
        for x in miss:
            print(f"  ✗ 漏核：{x['line']} {x['code']}")
        return 0 if not miss else 2

    # check（approve 用）
    ok, msg = check_ok(a.book, a.chapter, _body_md5(a.book, a.chapter))
    print(("[OK] " if ok else "[拒绝] ") + msg)
    return 0 if ok else 2


def check_ok(book: str, ch: int, expect_md5: str = "") -> tuple[bool, str]:
    """供 approve 直接调用：本章复检是否已机记、上轮必改是否已核清、是否针对现稿。"""
    rec = (load().get(key(book, ch)) or {})
    rounds = rec.get("rounds") or []
    fixes = rec.get("pending_fixes") or []
    if not rounds:
        return False, "本章无复检轮次记录（出过驳回单却没机记复检），不许签"
    last = rounds[-1]
    ver = BOOKS / book / "evidence" / last["report"]
    if not ver.is_file():
        return False, f"复检报告文件缺：{last['report']}"
    if fixes:
        return False, f"上轮必改仍有 {len(fixes)} 条未核（先 qc_round.py record 清账）"
    if expect_md5:
        bm = str(last.get("body_md5") or "").upper()[:12]
        if not bm:
            return False, (f"复检第{last['n']}轮未绑稿 md5（旧记录），无法证明是针对现稿 "
                           f"{expect_md5}——须对新稿复检并重记")
        if bm != expect_md5.upper()[:12]:
            return False, (f"复检第{last['n']}轮绑的是 {bm}，现稿是 {expect_md5}——"
                           f"那轮复检不是针对这份稿，返修稿必须重新复检")
    return True, f"复检第{last['n']}轮已机记：{last['report']}（核 {last.get('checked')} 条｜绑 {last.get('body_md5') or '未绑稿'}）"


def _merge(book: str, ch: int, rec: dict) -> dict:
    d = load()
    d[key(book, ch)] = rec
    return d


if __name__ == "__main__":
    raise SystemExit(main())
