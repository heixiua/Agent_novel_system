#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""approve.py —— 人审判定 → 封版批文（全库唯一允许产生 approved_*.json 的入口）。

为什么要它（2026-11-25 端到端实测发现）：
`gates/seal.py` 第五道校验要 `05_审核台/feedback/approved_<书>_第NN章_<md5前8>.json`
且 confirmed=true；`scheduler.has_approval` 也读它。但全库没有任何脚本会写这个文件——
"人审通过"只能手写 json，md5 前 8 位还要人去对。既可伪造、也一定会在某次忘掉。

本工具把这条闭环收死：
  1. 必须真有正文（没正文不能出批文）
  2. 必须真有**当前 md5 对应**的闸门证据（没跑 gate 不能出批文）
  3. 该证据必须 P1=0（闸门没过，人不许签"通过"）
  4. 写盘后用 seal 的同一套判据回读自检，确认"seal 认这张批文"
  5. reviewer / at / note / gate_evidence 全落盘，谁签的、依据哪份证据可追

用法：
  python approve.py --book 我在南梁写死法 --chapter 1 --by 出资人 --note "通读一遍，戏到位" --dry
  python approve.py --book 我在南梁写死法 --chapter 1 --by 出资人 --note "通读一遍，戏到位"
  （不带 --dry 才真写；封版与否仍由人决定，本工具只落"人审已过"这一事实）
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

ENGINE = Path(__file__).resolve().parent          # 01_引擎
BOOKS = ENGINE.parent / "02_书库"
FEEDBACK = ENGINE.parent / "05_审核台" / "feedback"   # 2026-11-26 统一：人审台(review_server)在引擎根 05_审核台


def md5_of(p: Path) -> str:
    # 与 gate.py 的 chapter_md5 同口径：md5 取 12 位（gate/seal/scheduler 三处对齐，
    # 2026-11-25 实测：approve 用 32 位全长比对会永远对不上证据里的 12 位）。
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]


def body_path(book: str, ch: int) -> Path | None:
    bd = BOOKS / book / "chapters"
    for n in (f"第{ch:02d}章.md", f"第{ch}章.md"):
        p = bd / n
        if p.is_file() and p.stat().st_size > 500:
            return p
    return None


def evidence_for(book: str, ch: int, md5: str) -> tuple[Path, dict] | tuple[None, None]:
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


def main() -> int:
    ap = argparse.ArgumentParser(description="人审判定 → 封版批文")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--by", required=True, help="审阅人（谁签的，必填，不许空签）")
    ap.add_argument("--note", default="", help="一句人审判词（为什么可以放行）")
    ap.add_argument("--dry", action="store_true", help="只校验并打印，不落盘")
    ap.add_argument("--accept-unverified", action="store_true",
                    help="明知本章有无跨章基准的 UNVER 项仍签（须在 --note 写明理由）")
    ap.add_argument("--waive", action="append", default=[], metavar="工具名:条数",
                    help="质检判为误报的 P1 逐条豁免（该工具必须出现在报告「误报」节），可重复")
    ap.add_argument("--accept-p2-over", action="store_true",
                    help="P2 超极端量上限仍签（须在 --note 说明为何不是文字失控）")
    a = ap.parse_args()

    p = body_path(a.book, a.chapter)
    if not p:
        print(f"[拒绝] {a.book} 第{a.chapter}章没有正文（>500B）：没有稿，不能出批文")
        return 2
    md5 = md5_of(p)
    print(f"正文：{p.name}｜md5={md5[:8]}｜{p.stat().st_size} B")

    ev_p, ev = evidence_for(a.book, a.chapter, md5)
    if not ev_p:
        print(f"[拒绝] 找不到 md5={md5[:8]} 对应的闸门证据：先跑 gate.py，再谈人审")
        return 2
    p1 = int(ev.get("effective_p1") or 0)
    ran = int(ev.get("ran") or 0)
    print(f"证据：{ev_p.name}｜ran={ran}｜P1={p1}｜verdict={ev.get('verdict')}")
    # P1 拦截移到质检报告之后（2026-11-26）：机器只认数、不认「误报」二字；
    # 要豁免必须人审带 --waive 工具名:条数，且该工具真写在报告「误报」节 —— 双向绑定。

    # 2026-11-25 两道新硬门（用户要求「系统级闭环」）：
    # ① 质检报告必须存在：没有质检就签字，等于人审替质检背书。
    # ② 本章 continuity 必须已登记：账空时跨章 5 项检查是 UNVER，签了就是假过。
    # 报告名兼容两种：质检 SKILL 规定的 `质检报告_第N章.md`（岗位照此写），旧约定 `qc_第NN章_*.md`。
    ev_dir = BOOKS / a.book / "evidence"
    qc = (sorted(ev_dir.glob(f"质检报告_第{a.chapter}章.md"))
          or sorted(ev_dir.glob(f"qc_第{a.chapter:02d}章_*.md")))
    if not qc:
        print(f"[拒绝] 找不到第{a.chapter}章质检报告"
              f"（evidence/质检报告_第{a.chapter}章.md 或 qc_第{a.chapter:02d}章_*.md）")
        print("       先让质检岗出报告，再谈人审——没有质检报告不许出批文")
        return 2
    # 2026-11-26：人物 DNA 门 —— 闸门只能测句长/自称（机器指标），测不到「压力下做什么」。
    # 所以把「抉择测试」写进报告硬要求：人岗不交这张表，不许签。
    _qt = qc[0].read_text(encoding="utf-8", errors="ignore")
    if "抉择测试" not in _qt:
        print("[拒绝] 质检报告缺「## 抉择测试」节：人物 DNA 不是「说话像」，是压力下做什么")
        print("       四栏：角色｜本章第一个动作｜遮名能否认出｜不认出的指到行（详见 行为指纹.json 的 decision）")
        return 2
    # 复检门（C23 最小实装，2026-11-25）：本章出过驳回单 → 报告必须是复检，
    # 且必须声明轮次≥1、逐条核上次必改项；首审报告（第0轮）不许顶替复检。
    had_reject = False
    _log = ENGINE.parent / "05_审核台" / "dispatch_log.jsonl"
    if _log.is_file():
        for ln in _log.read_text(encoding="utf-8").splitlines():
            try:
                _e = json.loads(ln)
            except Exception:
                continue
            if (_e.get("ev") == "reject" and _e.get("book") == a.book
                    and int(_e.get("chapter") or 0) == a.chapter):
                had_reject = True
    if had_reject:
        # 2026-11-26：粗判（含「复检」即可）升级为机记核验 —— 轮次必须真记、上轮必改必须逐条核清
        import qc_round as _qr
        _ok, _msg = _qr.check_ok(a.book, a.chapter, md5)
        if not _ok:
            print(f"[拒绝] 复检未闭环：{_msg}")
            print("       流程：质检写报告 → python 01_引擎/qc_round.py --book … --chapter … record --report …")
            return 2
        print(f"[复检] {_msg}")

    # 误报豁免（2026-11-26）：P1>0 时不许直接签，除非逐条带 --waive 且报告认账
    waived: list[dict] = []
    if p1 > 0:
        if not a.waive:
            print(f"[拒绝] 闸门 P1={p1}，没过闸的稿不许签；若质检已判误报，"
                  f"须用 --waive 工具名:条数 逐条豁免")
            return 2
        qtxt = qc[0].read_text(encoding="utf-8", errors="ignore")
        secs = re.split(r"\n##\s", qtxt)
        wsec = next((s for s in secs if s.strip().startswith("误报")), "")
        if not wsec:
            print("[拒绝] 质检报告没有「误报」节，不能豁免")
            return 2
        tot = 0
        for w in a.waive:
            if ":" not in w:
                print(f"[拒绝] --waive 格式应为 工具名:条数，收到 {w}")
                return 2
            tool, cnt_s = w.rsplit(":", 1)
            tool = tool.strip()
            try:
                cnt = int(cnt_s)
            except ValueError:
                print(f"[拒绝] --waive 条数不是整数：{w}")
                return 2
            # 工具名宽松匹配（gate rows 里可能不带 .py）
            if tool.replace(".py", "") not in wsec.replace(".py", ""):
                print(f"[拒绝] {tool} 不在报告「误报」节 —— 质检没判它是误报，不许豁免")
                return 2
            waived.append({"tool": tool, "count": cnt})
            tot += cnt
        if tot < p1:
            print(f"[拒绝] 豁免 {tot} 条 < 闸门 P1={p1}，仍有未豁免的硬伤")
            return 2
        print(f"[警告] 豁免 {tot} 条 P1（质检判误报 + {a.by} 签豁免）："
              + "、".join(f"{w['tool']}×{w['count']}" for w in waived))
        p1_eff = p1 - tot
        if p1_eff > 0:
            print(f"[拒绝] 豁免后仍剩 P1={p1_eff}")
            return 2
    # 2026-11-26 修字段口径（与 gate._continuity_registered 同）：账里写的是
    # start/end/main_place/places，原来只认 date/place/cast → 写成账也判“未登记”。
    cc_p = BOOKS / a.book / "canon" / "chapter_continuity.json"
    try:
        _cc = json.loads(cc_p.read_text(encoding="utf-8"))
        _rec = (_cc.get("chapters") or {}).get(str(a.chapter)) or {}
    except Exception:
        _rec = {}
    if not (_rec.get("date") or _rec.get("place") or _rec.get("cast")
            or _rec.get("main_place") or _rec.get("places") or _rec.get("start")):
        print(f"[拒绝] 第{a.chapter}章 continuity 未登记（时间/地点账空）")
        print("       gate/accept 已会自动回填；回填后重跑 gate 复验，账未落不许签")
        return 2
    # 2026-11-26 B12：批文前必须有质检岗回执（谁审的、按哪张卡审的，可追）
    import receipt as _rc
    _ok, _msg = _rc.check(a.book, a.chapter, "qc")
    if not _ok:
        print(f"[拒绝] 质检回执未落：{_msg}")
        print(f"  骨架：python receipt.py --book {a.book} --chapter {a.chapter} --role qc --tpl")
        return 2
    # 2026-11-26：作家回执也要在批文前验。此前只验质检回执，作家回执只在 accept 时验过一次；
    # 第1章收单时「章末状态」硬门还没上线，于是它一路绿到今天——批文前必须拦住。
    # 2026-11-26：批文前要的是「本稿产出岗」的回执，不是写死的 writer。第1章正稿是返修岗
    # 交的，拿 writer 回执去管 reviser 的稿是错门——而且会把已经交付的章卡死。
    _first = None
    _passed = None
    for _role in ("reviser", "writer"):
        _ok, _msg = _rc.check(a.book, a.chapter, _role)
        if _ok:
            _passed = (_role, _msg)
            break
        if _first is None:
            _first = (_role, _msg)
    if not _passed:
        print(f"[拒绝] 本稿产出岗回执未过（{_first[0]}）：{_first[1]}")
        print("       回执由产出岗自己补（总控不代写），补完重跑 approve")
        return 2
    print(f"[回执] 本稿产出岗 {_passed[0]} 通过：{_passed[1]}")

    # 2026-11-26：章末状态的真源是 canon/character_state.json，不是回执里那段话。
    # 回执可以写「无」，但下一章注入读的是 JSON——批文前必须确认 JSON 里真有本章末记录。
    try:
        _cs_p = (Path(__file__).resolve().parent.parent / "02_书库" / a.book
                 / "canon" / "character_state.json")
        _cs = json.loads(_cs_p.read_text(encoding="utf-8"))
        _who = [k for k, v in (_cs.get("characters") or {}).items()
                if isinstance(v, list) and any(
                    isinstance(e, dict) and e.get("chapter") == a.chapter and not e.get("legacy")
                    for e in v)]
    except Exception as e:  # noqa: BLE001
        print(f"[拒绝] 读不到人物状态真源 character_state.json：{e}")
        return 2
    if len(_who) < 2:
        print(f"[拒绝] 第{a.chapter}章末人物状态只登记 {len(_who)} 人（需 ≥2）——下一章没有起点")
        print("       按定稿抽状态写进 canon/character_state.json（带 source 行号），不许拿未来章补")
        return 2
    print(f"[状态] 第{a.chapter}章末已登记 {len(_who)} 人：{'、'.join(_who)}")
    # P2 极端量闸（口径：P2 可放一马，但本章 P2 超上限触发极端量时不放）
    # 2026-11-26：光有 --accept-p2-over 开关不够——提示里写「须在 --note 写明理由」，
    # 但代码从不查 note，等于又一条只写在文档里的规则。这里把「理由」变成硬条件。
    _note = (a.note or "").strip()
    p2_over = int(ev.get("p2_over") or 0)
    if p2_over > 0 and not a.accept_p2_over:
        print(f"[拒绝] 本章 P2 超极端量上限 {p2_over} 条（P2 交人审≠可放行）")
        print("       确要放行须加 --accept-p2-over，并在 --note 写明为何不是文字失控")
        return 2
    if p2_over > 0 and a.accept_p2_over and len(_note) < 8:
        print(f"[拒绝] 签放 P2 超量必须有判词：--note 现在 {len(_note)} 字（需 ≥8 字说明为什么不是文字失控）")
        return 2
    unv = ev.get("unverified") or []
    if unv:
        if not a.accept_unverified:
            print(f"[拒绝] 闸门有 {len(unv)} 项无跨章基准（UNVER）：{'、'.join(unv)}")
            print("       回填 continuity 后重跑 gate；若确认确实无法验证，加 --accept-unverified 并写进 --note")
            return 2
        if len(_note) < 8:
            print(f"[拒绝] 认账 UNVER 必须有判词：--note 现在 {len(_note)} 字（需 ≥8 字说明为什么确实无法验证）")
            return 2
        print(f"[警告] 接受 {len(unv)} 项 UNVER（已由 {a.by} 明确认账）：{'、'.join(unv)}")

    rec = {
        "book": a.book,
        "chapter": a.chapter,
        "md5": md5[:8],
        "md5_full": md5,
        "confirmed": True,
        "reviewer": a.by,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": a.note,
        "gate_evidence": ev_p.name,
        "gate_ran": ran,
        "gate_p1": p1,
        "waived_p1": waived,
        "p2_over": p2_over,
        "accept_p2_over": bool(a.accept_p2_over),
        "qc_report": qc[0].name,
        "continuity": {"main_place": _rec.get("main_place", ""),
                       "places": _rec.get("places", []),
                       "start": _rec.get("start", ""),
                       "date": _rec.get("date", ""), "place": _rec.get("place", "")},
        "unverified": unv,
        "body_file": p.name,
    }

    if a.dry:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
        print("[dry] 未落盘")
    else:
        FEEDBACK.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = FEEDBACK / f"approved_{a.book}_第{a.chapter:02d}章_{md5[:8]}_{ts}.json"
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[写入] {out}")

    # 写盘后用 seal 的同一套判据回读：文件写了但 seal 不认 = 白写
    sys.path.insert(0, str(ENGINE / "gates"))
    try:
        import seal as _seal  # noqa: E402
        ok, who = _seal.human_approval(a.book, a.chapter, md5)
    except Exception as e:  # noqa: BLE001
        print(f"[自检失败] 调不动 seal.human_approval：{e}")
        return 2
    if a.dry:
        print(f"[自检·dry] seal 侧当前判定：{'认' if ok else '不认'} {who}")
        print("[dry] 未落盘，所以「不认」是预期；真写后应变为「认」")
        return 0
    if not ok:
        print(f"[自检失败] seal 不认这张批文（{who}）：命名或字段与 seal 判据不符，封版仍会被拒")
        return 2
    print(f"[自检通过] seal 已认这张批文：{who}")
    print(f"下一步：python gates/seal.py --book {a.book} --chapter {a.chapter} --dry")
    return 0


if __name__ == "__main__":
    sys.exit(main())
