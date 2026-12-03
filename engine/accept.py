#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""accept.py —— 收单验收：一步出验收单，并自动追账。

为什么要有这个
--------------
原来是「我发卡（手写）→ 返修交稿 → 我复跑闸门（记忆里记着）→ 我判断 → 我记一行」。
中间两步靠人，人一忙就断。断的后果是：稿子改了但没验，或者验了但没记账，
下一轮又从头查一遍。

它做的事
--------
1. 跑该书该章的全套闸门
2. 出验收单：md5 变没变、字数、P1 明细、结论
3. 自动往派收登记追加一行「已验证」，带 md5 和结论
4. 退出码跟闸门一致（0/1/2），可直接用于批处理

用法
----
  python accept.py --book 我在南梁写死法 --chapter 4 --card DB-136
  python accept.py --book 我在南梁写死法 --chapter 4 --card DB-136 --expect 1261A459C4D7
        --expect 是发卡时记下的 md5：若交回来的稿 md5 与它相同，说明正文没动过，验收直接判未交。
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
ENGINE = HERE.parent
sys.path.insert(0, str(HERE / "gates"))
sys.path.insert(0, str(HERE))
import gate  # noqa: E402
from reject import card_md5, log_event  # noqa: E402

DISPATCH_LOG = HERE.parent / "05_审核台" / "dispatch_log.jsonl"   # 统一到人审台目录


def last_dispatch(book: str, ch: int) -> dict:
    if not DISPATCH_LOG.is_file():
        return {}
    hit = {}
    for ln in DISPATCH_LOG.read_text(encoding="utf-8").splitlines():
        try:
            ev = json.loads(ln)
        except Exception:
            continue
        if ev.get("book") == book and int(ev.get("chapter") or 0) == ch \
                and ev.get("ev") in ("reject", "dispatch"):
            hit = ev
    return hit

# 派收登记：仍在旧系统（账本最后才迁）。不存在就只在终端输出，不报错。
LEDGER_CANDIDATES = [
    ENGINE / "04_状态" / "派收登记.md",
    ENGINE / "03_配置" / "派收登记.md",
    Path(r"D:\桌面\xdf\novel_2\Agent_novel_system\03_协作\交接\派收登记.md"),
]


def append_ledger(line: str) -> Path | None:
    for p in LEDGER_CANDIDATES:
        if p.is_file():
            with p.open("a", encoding="utf-8") as f:
                f.write("\n" + line + "\n")
            return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--card", default="")
    ap.add_argument("--expect", default="", help="发卡时的 md5，用于判断正文是否真被改过")
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--role", default="writer", choices=["writer", "qc", "reviser", "research"])
    ap.add_argument("--dispatch", action="store_true",
                    help="只记「已派单」事件（不跑闸门）：人把卡贴给岗位后跑一次")
    a = ap.parse_args()

    if a.dispatch:
        # 2026-11-26 出资人令「只发编号」：派单编号必须能在盘上认出同一张卡，
        # 否则岗位收到「任务卡：DB-xx」会找不到卡、或认错卡。这里把编号→卡 的
        # 一致性做成机检，不靠人记得去核。
        if a.card:
            try:
                import card_gate as _cg
                _cid = _cg.check_card_id(a.book, a.chapter, a.card)
            except Exception as e:  # noqa: BLE001
                _cid = {"ok": False, "md5": "", "msg": f"编号校验失败：{e}"}
            if not _cid["ok"]:
                print(f"[拒绝] 派单编号认不出卡：{_cid['msg']}")
                return 2
            print(f"  ✓ 编号可认卡：{a.card}｜md5={_cid['md5']}")
        log_event({"ev": "dispatch", "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "book": a.book, "chapter": a.chapter, "role": a.role,
                   "card": a.card, "card_md5": card_md5(a.book, a.chapter),
                   "file": f"第{a.chapter:02d}章/任务卡.md"})
        # 2026-11-26：派单即进状态（卡发出去了，pipeline 必须看得见），不靠人事后回填
        try:
            import scheduler as _sch
            # 但下游派单（质检/返修）不许把「已收单 ACCEPTED」冲回 DISPATCHED ——
            # 那会让 next_step 以为稿还没交，重复收单、重复派作家。
            _cur = ((_sch.get_state() or {}).get("chapters") or {}).get(
                f"{a.book}::第{a.chapter}章") or {}
            if (_cur.get("status") or "") in ("ACCEPTED", "SEALED", "REWORK"):
                print(f"  · 状态保持 {_cur.get('status')}（{a.role} 派单不覆盖已收单/已封版/已驳回）")
            else:
                _sch.set_ch_state(a.book, a.chapter, "DISPATCHED", f"卡已派给 {a.role}")
                print("  ✓ 状态已写 pipeline：DISPATCHED")
        except Exception as e:  # noqa: BLE001
            print(f"  [state] 写 pipeline 失败（{type(e).__name__}: {e}）—— 须人核")
        print(f"✓ 已记派单：{a.book} 第{a.chapter}章 → {a.role}｜卡 {a.card or '未编号'}"
              f"｜卡指纹 {card_md5(a.book, a.chapter)}")
        return 0

    cfg = gate.load_cfg()["books"][a.book]
    card_now = card_md5(a.book, a.chapter)
    obs = last_dispatch(a.book, a.chapter)
    if obs.get("card_md5") and obs["card_md5"] != card_now:
        print(f"⚠ 卡已改版：派单时卡指纹 {obs['card_md5']} ≠ 当前 {card_now}"
              f"（派单 {obs.get('ts')}）—— 回执对应的是旧卡，须核后再收")
    # 2026-11-26 B12：收单先核该岗回执（在 + 探针行 + 卡指纹）。缺回执不跑闸门、不收单。
    import receipt as _rc
    ok, msg = _rc.check(a.book, a.chapter, a.role)
    if not ok:
        print(f"[拒绝收单] {msg}")
        print(f"  应由 {a.role} 岗落盘：02_书库\\{a.book}\\chapters\\第{a.chapter:02d}章\\回执_{a.role}.md")
        print(f"  骨架：python receipt.py --book {a.book} --chapter {a.chapter} --role {a.role} --tpl")
        return 2
    print(f"[回执] {msg}")
    res = gate.run(a.book, a.chapter, cfg.get("p2_max", 8))

    changed = True if not a.expect else (res["md5"] != a.expect)
    p1_rows = [r for r in res["rows"] if r["p1"] > 0]

    print(f"=== 验收单 · {a.card or '未编号'} · {a.book} 第{a.chapter}章 ===")
    print(f"  md5        {res['md5'] or '（找不到正文）'}"
          f"{'' if not a.expect else ('　未改动（与发卡时相同）' if not changed else '　已改动')}")
    print(f"  结论       {res['verdict']}")
    print(f"  判据       P0={res['tot']['p0']} P1={res['tot']['p1']} P2={res['tot']['p2']}"
          f"（P2 超上限后折 P1：{res['effective_p1']}）")
    print(f"  覆盖       {res['ran']}/{res['declared']}"
          + (f"，未覆盖 {'、'.join(res['uncovered'])}" if res["uncovered"] else ""))
    if p1_rows:
        print("  P1 明细：")
        for r in p1_rows:
            print(f"    - {r['tool']} ×{r['p1']}")
    if res.get("frozen"):
        print("  ⚠ 本章已冻结，此结果只归档")
    if a.expect and not changed:
        print("  ✗ 正文 md5 与发卡时相同 —— 返修没有实际改动，按未交处理")
        return 2

    line = (f"已验证｜{a.card or '未编号'}｜{datetime.now():%Y-%m-%d}｜"
            f"{a.book} 第{a.chapter}章 md5 {res['md5']}｜"
            f"{res['verdict']}｜P1={res['tot']['p1']} P2={res['tot']['p2']}"
            f"（有效P1 {res['effective_p1']}）｜覆盖 {res['ran']}/{res['declared']}")
    if not a.no_ledger:
        p = append_ledger(line)
        print(f"\n已记账：{p}" if p else "\n未找到派收登记，只在终端输出")
    log_event({"ev": "accept", "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "book": a.book, "chapter": a.chapter, "role": a.role, "card": a.card,
               "card_md5": card_now, "body_md5": res["md5"], "p1": res["effective_p1"],
               "exit": res["exit"], "verdict": res["verdict"]})
    # 2026-11-26：收单成功必须把状态推进到 ACCEPTED。原来只记日志、不写状态，
    # 状态永远停在 REWORK → next_step 把「已收过单」读成「稿已回但未收单」，人会反复重跑 accept。
    if res["exit"] == 0:
        try:
            import scheduler as _sch
            _sch.set_ch_state(a.book, a.chapter, "ACCEPTED",
                              f"收单 {a.role}｜md5 {res['md5']}｜{res['verdict']}")
            print(f"  ✓ 状态已写 pipeline：ACCEPTED（md5 {res['md5']}）")
        except Exception as e:  # noqa: BLE001
            print(f"  [state] 写 pipeline 失败（{type(e).__name__}: {e}）—— 须人核 04_状态/pipeline.json")
    else:
        print(f"  · 闸门未放行（exit={res['exit']}），状态不推进 ACCEPTED ⇒ 按驳回/返修处理")
    # 2026-11-26：收单即回填事实账（与 gate main 同口径）。accept 走 gate.run，
    # 不经过 main 里的回填块 —— 原来这条通道根本不回填，continuity 永远空。
    try:
        import backfill as _bf
        p = gate.chapter_path(a.book, a.chapter)
        if p:
            txt = p.read_text(encoding="utf-8")
            r1 = _bf.backfill_continuity(a.book, a.chapter, txt, dry=False)
            r2 = _bf.backfill_db_entities(a.book, a.chapter, txt, dry=False)
            # 2026-11-26：`entities=0` 会被读成「实体没抓到」，实际是「本章实体章号已登记·无变化」
            if r2.get("unverified"):
                _estat = "无db·未回填"
            else:
                _n = len(r2.get("touched", []))
                _estat = (f"更新{_n}条" if _n else "本章实体章号已登记·无变化（不是未抓到）")
            print(f"[backfill] continuity={'已写' if r1.get('changed') else '无变化'}"
                  f"｜entities={_estat}")
    except Exception as e:  # noqa: BLE001
        print(f"[backfill] 跳过（{type(e).__name__}: {e}）")
    print(f"证据：{gate.save_evidence(res)}")
    return res["exit"]


if __name__ == "__main__":
    sys.exit(main())
