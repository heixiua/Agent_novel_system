#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""reject.py —— 人审判不过 → 结构化驳回单（approve.py 的镜像）。

为什么要有它（2026-11-25 深盘）：
approve 只管"过"，不过的时候没有任何工具落"哪几项不过、退给谁、依据哪份证据"，
只能口头说或写一篇 md，返修岗得靠 AI 从 md 里猜该改哪一行。

设计上有一条关键约束（常驻契约第 0 节）：五岗之间**不能自动通信，派单靠人手工转**。
所以本工具只产出可整段贴给岗位会话的驳回单，**不替你派单、不替你开新会话**。

但它会写状态（2026-11-26 补）：驳回即 `pipeline=REWORK`。原先只写日志不写状态，
状态会一直停在 DISPATCHED/ACCEPTED，next_step 读到的还是"已交付待封版"——账与事实对不上。
"不自动派人"和"账要准"是两件事，前者守住，后者补上。

用法：
  python reject.py --book 我在南梁写死法 --chapter 1 --by 出资人 \
      --item "第12行|翻案腔|「此案另有隐情」像现代侦探台词" \
      --item "第40行|对答墙|连续 6 句一问一答，压成一段" \
      --note "整体节奏可以，这两处必须改" --dry
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ENGINE = Path(__file__).resolve().parent
BOOKS = ENGINE.parent / "02_书库"
FEEDBACK = ENGINE.parent / "05_审核台" / "feedback"   # 统一：与人审台同目录
DISPATCH_LOG = ENGINE.parent / "05_审核台" / "dispatch_log.jsonl"


def card_md5(book: str, ch: int) -> str:
    """任务卡指纹：卡体一改，这个值就变，回执必须声明同一值。"""
    cp = BOOKS / book / "chapters" / f"第{ch:02d}章" / "任务卡.md"
    return hashlib.md5(cp.read_bytes()).hexdigest().upper()[:12] if cp.is_file() else ""


def log_event(ev: dict) -> None:
    """派收台账（jsonl 事件流，只追加不重写）：派单/驳回/收单都在这里留机器痕迹。"""
    DISPATCH_LOG.parent.mkdir(parents=True, exist_ok=True)
    with DISPATCH_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def md5_of(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]   # 与 gate 同口径


def body_path(book: str, ch: int) -> Path | None:
    for n in (f"第{ch:02d}章.md", f"第{ch}章.md"):
        p = BOOKS / book / "chapters" / n
        if p.is_file() and p.stat().st_size > 500:
            return p
    return None


def evidence_for(book: str, ch: int, md5: str):
    ev = BOOKS / book / "evidence"
    if not ev.is_dir():
        return None, None
    for f in sorted(ev.glob(f"{book}_第{ch:02d}章_*.json"), reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if str(d.get("md5", "")).upper()[:12] == md5[:12]:
            return f, d
    return None, None


def parse_item(s: str) -> dict:
    parts = [x.strip() for x in s.split("|")]
    if len(parts) < 3:
        raise ValueError(f"驳回项格式应为 行号|错误码|说明，收到：{s}")
    return {"line": parts[0], "code": parts[1], "desc": parts[2]}


def main() -> int:
    ap = argparse.ArgumentParser(description="人审判不过 → 结构化驳回单")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--by", required=True, help="谁判的（必填）")
    ap.add_argument("--item", action="append", required=True,
                    help="驳回项，格式 行号|错误码|说明；可重复，至少一条")
    ap.add_argument("--to", default="writer", choices=["writer", "reviser"], help="退回给谁")
    ap.add_argument("--source", default="gate", choices=["gate", "qc", "human", "control"],
                    help="驳回依据：gate=闸门证据（机器判不过），qc=质检报告（人岗判不过），"
                         "human=人审细读裁定（闸门绿但人读过不了关），"
                         "control=总控收单不合格（稿与卡内条目不符/声称做到实则未做到，须逐条指到卡项）")
    ap.add_argument("--qc-report", default="", help="source=qc 必填：evidence/qc_第NN章_*.md 路径")
    ap.add_argument("--note", default="")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    p = body_path(a.book, a.chapter)
    if not p:
        print(f"[拒绝] {a.book} 第{a.chapter}章没有正文（>500B）：没有稿，不能出驳回单")
        return 2
    md5 = md5_of(p)

    items = []
    for s in a.item:
        try:
            items.append(parse_item(s))
        except ValueError as e:
            print(f"[拒绝] {e}")
            return 2

    # 驳回不要求 P1=0（人可能因审美/叙事不过）。但若存在该 md5 的闸门证据，挂上便于追。
    ev_p, ev = evidence_for(a.book, a.chapter, md5)

    # 2026-11-25 补（出资人点出「自己跑了质检、没发卡给质检岗位」）：
    # 驳回必须有据，且依据来源必须诚实 —— 机器只能拿闸门证据驳，人岗只能拿质检报告驳。
    # 2026-11-26：人审源 —— 闸门全绿但人细读判不过关，这是最高裁判权，须留裁定理由
    if a.source in ("human", "control") and not a.note.strip():
        print(f"[拒绝] source={a.source} 必须写 --note 裁定理由（谁判、判什么不过关），否则事后无法追")
        return 2
    if a.source == "qc":
        qp = Path(a.qc_report) if a.qc_report else None
        if not qp or not qp.is_file():
            print("[拒绝] source=qc 必须给 --qc-report 且文件存在（质检报告才是驳回真源）")
            return 2
        if (not re.match(rf"qc_第{a.chapter:02d}章_", qp.name)
                and qp.name != f"质检报告_第{a.chapter}章.md"):
            print(f"[拒绝] 报告名不符：{qp.name}，应为 质检报告_第{a.chapter}章.md"
                  f" 或 qc_第{a.chapter:02d}章_*.md")
            return 2
        body = qp.read_text(encoding="utf-8", errors="ignore")
        if "读包｜必改必须指到行" not in body:
            print("[拒绝] 质检报告缺探针行「读包｜必改必须指到行」→ 视为未注入，不能当驳回依据")
            return 2
    elif a.source in ("human", "control"):
        pass  # 人裁 / 总控收单不合格：已校验必附裁定理由（--note），不要求 P1>0
    else:
        if not ev_p or not ev or int(ev.get("effective_p1") or 0) <= 0:
            print("[拒绝] source=gate 但本稿没有「P1>0」的闸门证据 → 机器没判不过，不得出驳回单")
            return 2

    # 目标岗必须在岗（未上岗不许派活：返修没开就不能 --to reviser）
    try:
        import duty as _duty
        _on, _dmsg = _duty.is_on(a.book, a.to)
    except Exception as e:
        _on, _dmsg = False, f"在岗校验失败：{e}"
    if not _on:
        print(f"[拒绝] 目标岗未上岗：{_dmsg} —— 不出驳回单；改回 writer，或先登记该岗在岗")
        return 2

    rec = {
        "book": a.book, "chapter": a.chapter, "md5": md5,
        "verdict": "reject",
        "items": items,
        "to": a.to,
        "source": a.source,
        "qc_report": (Path(a.qc_report).name if a.qc_report else ""),
        "reviewer": a.by,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": a.note,
        "gate_evidence": ev_p.name if ev_p else "",
        "gate_p1": int((ev or {}).get("effective_p1") or 0) if ev else None,
        "body_file": p.name,
    }
    if a.dry:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
        print("[dry] 未落盘")
        return 0

    FEEDBACK.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = FEEDBACK / f"reject_{a.book}_第{a.chapter:02d}章_{md5[:8]}_{ts}.json"
    out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    log_event({"ev": "reject", "ts": rec["at"], "book": a.book, "chapter": a.chapter,
               "role": a.to, "source": a.source, "card_md5": card_md5(a.book, a.chapter),
               "body_md5": md5, "items": len(items), "file": out.name, "by": a.by})
    print(f"[写入] {out}")
    print(f"  驳回 {len(items)} 项 → 退回 {a.to}｜md5 {md5[:8]}")
    # 2026-11-26 补：驳回即进状态。原先驳回只写日志不写 pipeline，状态会一直停在
    # DISPATCHED/ACCEPTED，next_step 读到的还是「已交付待封版」——账与事实对不上。
    try:
        import scheduler as _sch
        _sch.set_ch_state(a.book, a.chapter, "REWORK",
                          f"驳回 {len(items)} 项 → {a.to}（{a.source}）")
        print("  ✓ 状态已写 pipeline：REWORK")
    except Exception as e:  # noqa: BLE001
        print(f"  [state] 写 pipeline 失败（{type(e).__name__}: {e}）—— 须人核")
    for it in items:
        print(f"  - {it['line']}｜{it['code']}｜{it['desc']}")
    _who = "作家" if a.to == "writer" else "返修"
    _tail = ("并注明「受风格锁死：字数不降、文白比/视角/声纹不动、伏笔钩子不碰」"
             if a.to == "reviser"
             else "并注明「重写不是打补丁：问题在场面结构、对话逻辑与因果，按清单重做」")
    print(f"\n下一步（契约：派单靠人手工转）：把这张驳回单整段贴给{_who}会话，{_tail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
