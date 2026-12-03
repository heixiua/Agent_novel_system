#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""next_step.py —— 逐章「现在卡在哪、下一步派谁的卡」（只读，2026-11-25 补件）。

为什么必须有：gate / approve / reject / card_gate 都是「被调用才检查」，
没人跑就没人知道稿已经躺在那里等验。出资人反复要求「闭环不能靠总控事后发现」，
所以需要一个不依赖任何人记忆的入口：跑一次，就知道每章阻塞在第几步、该派谁。

它只读事实，不推断、不改任何文件：
  正文 md5 ↔ 闸门证据 md5 是否同稿（防旧证据假绿）
  闸门 effective_p1 / exit / unverified
  质检报告有没有、有没有探针行
  跨章连续性有没有登记该章
  批文有没有、是否绑当前稿
  伏笔候选（已到章、仍「已规划」）
  目标岗位在不在岗（duty）

用法：
  python next_step.py --book 我在南梁写死法
  python next_step.py --book 我在南梁写死法 --chapter 1
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
BOOKS = HERE.parent / "02_书库"
FEEDBACK = HERE.parent / "05_审核台" / "feedback"   # 统一到人审台目录
DISPATCH_LOG = HERE.parent / "05_审核台" / "dispatch_log.jsonl"
QC_PROBE = "读包｜必改必须指到行"


def card_md5(book: str, ch: int) -> str:
    cp = BOOKS / book / "chapters" / f"第{ch:02d}章" / "任务卡.md"
    return hashlib.md5(cp.read_bytes()).hexdigest().upper()[:12] if cp.is_file() else ""


def last_event(book: str, ch: int, kinds: tuple[str, ...]) -> dict:
    if not DISPATCH_LOG.is_file():
        return {}
    hit = {}
    for ln in DISPATCH_LOG.read_text(encoding="utf-8").splitlines():
        try:
            ev = json.loads(ln)
        except Exception:
            continue
        if ev.get("book") == book and int(ev.get("chapter") or 0) == ch and ev.get("ev") in kinds:
            hit = ev
    return hit


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12]


def jload(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {} if default is None else default


def hanzi(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def duty_on(book: str, role: str) -> str:
    try:
        import duty
        ok, _msg = duty.is_on(book, role)
        return "在岗" if ok else "未在岗"
    except Exception:
        return "（duty 不可用）"


def chapters_found(bd: Path) -> list[int]:
    out = []
    for p in (bd / "chapters").glob("第*章.md"):
        m = re.match(r"第(\d+)章\.md$", p.name)
        if m and p.stat().st_size > 500:
            out.append(int(m.group(1)))
    return sorted(out)


def latest_evidence(bd: Path, book: str, ch: int) -> tuple[Path | None, dict]:
    fs = sorted((bd / "evidence").glob(f"{book}_第{ch:02d}章_*.json"))
    if not fs:
        return None, {}
    p = fs[-1]
    return p, jload(p)


def latest_qc(bd: Path, ch: int) -> tuple[Path | None, str]:
    """质检报告发现：三种命名都要认，且按轮次取最新。
    新口径（2026-11 起，人写）：evidence/质检报告_第1章.md、_r2.md（章号不补零）
    旧机器口径：qc_第01章_*.md
    以前只 glob 旧口径，新名报告一律看不见 → 盘面永远"无报告"，还会误派重复质检卡。
    """
    pats = (f"质检报告_第{ch}章*.md", f"质检报告_第{ch:02d}章*.md",
            f"qc_第{ch:02d}章_*.md", f"qc_第{ch}章_*.md")
    fs: list[Path] = []
    for pat in pats:
        fs += list((bd / "evidence").glob(pat))
    if not fs:
        return None, ""

    def _key(p: Path) -> tuple[int, float]:
        m = re.search(r"_r(\d+)\.md$", p.name)
        return (int(m.group(1)) if m else 0, p.stat().st_mtime)

    p = sorted(set(fs), key=_key)[-1]
    return p, p.read_text(encoding="utf-8", errors="ignore")


def latest_approve(book: str, ch: int, cur_md5: str) -> Path | None:
    for p in sorted(FEEDBACK.glob(f"approved_{book}_第{ch:02d}章_*.json"), reverse=True):
        d = jload(p)
        if str(d.get("md5", "")).upper()[:12] == cur_md5:
            return p
    return None


def foreshadow_open(bd: Path, ch: int) -> list[str]:
    d = jload(bd / "canon" / "foreshadow.json", {})
    out = []
    for x in d.get("items", []):
        if x.get("kind") == "single_beat":
            continue
        pc = x.get("planted_chapter")
        if isinstance(pc, int) and pc <= ch and (x.get("status") or "已规划") == "已规划":
            out.append(x.get("id"))
    return out


def analyse(bd: Path, book: str, ch: int) -> dict:
    # 2026-11-26 C37：先问统一取稿入口（章目录稿也算稿）
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parent))
        from chapter_locator import locate as _locate
        _hit = None
        _hit = _locate(bd, int(ch))
    except Exception:  # noqa: BLE001
        _hit = None
    p = _hit or (bd / "chapters" / f"第{ch:02d}章.md")
    r: dict = {"ch": ch, "body": None, "md5": "", "hanzi": 0, "steps": [], "next": ""}
    # 2026-11-26 修：封版后稿被移进 定稿归档/，原来只认 chapters/ → 封完立刻又催「派作家」，
    # 会把已封版章当成没写，重复劳动甚至覆盖定稿。先认归档，且必须有对应批文才算已封版。
    arch = bd / "chapters" / "定稿归档" / f"第{ch:02d}章.md"
    if arch.is_file() and arch.stat().st_size > 500:
        m = md5(arch)
        hz = hanzi(arch.read_text(encoding="utf-8", errors="ignore"))
        ap = ""
        for f in sorted(FEEDBACK.glob(f"approved_{book}_第{ch:02d}章_*{m[:8]}*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if d.get("confirmed") is True and str(d.get("md5", ""))[:8] == m[:8]:
                ap = f.name
                break
        out = {"ch": ch, "body": arch, "md5": m, "hanzi": hz, "steps": [], "next": ""}
        if ap:
            out["next"] = (f"已封版（批文 {ap}）→ 下一章可派【作家】卡"
                           f"（{duty_on(book, 'writer')}）")
        else:
            out["next"] = f"定稿归档有第{ch}章（md5 {m[:8]}）但无对应批文：须补人审，不许当已封版"
        return out
    if not p.is_file() or p.stat().st_size <= 500:
        # 2026-11-26：卡住的真因要指到真源。没细纲就出不了 writer 卡（card_gate 第五查），
        # 原来只报「派作家卡」，人照着去派又被 card_gate 打回，来回空转。
        try:
            import card_gate as _cg
            o = _cg.check_outline(book, ch)
        except Exception as _e:  # noqa: BLE001
            # 2026-11-26 C45：原来这里 o={"ok":True} —— 细纲检查器一挂，就给「可以派正文卡」，
            # 而真派了又被 card_gate 第五查打回，来回空转。判据没拿到＝按"缺细纲"处理。
            o = {"ok": False, "errors": [f"细纲检查器跑不起来（{type(_e).__name__}: {_e}）"]}
        if not o.get("ok"):
            why = (o.get("errors") or ["细纲未落盘"])[0]
            r["next"] = (f"缺细纲：第{ch}章无正文，且 {why} → 先派【作家】写"
                         f"细纲_第{ch:02d}章，落盘后再开正文卡")
        else:
            r["next"] = f"待派【作家】卡：第{ch}章没有正文（{duty_on(book, 'writer')}）"
        return r
    r["body"] = p
    r["md5"] = md5(p)
    r["hanzi"] = hanzi(p.read_text(encoding="utf-8", errors="ignore"))

    ev_p, ev = latest_evidence(bd, book, ch)
    same = bool(ev) and str(ev.get("md5", "")).upper()[:12] == r["md5"]
    if not ev:
        r["steps"].append("闸门：无证据（本稿从未过闸）")
    elif not same:
        r["steps"].append(f"闸门：证据是旧稿（证据 md5 {str(ev.get('md5'))[:12]} ≠ 本稿 {r['md5']}）→ 需重跑 gate")
    else:
        note = ""
        if ev.get("exit") == 1:
            note = "（旧版「有条件放行」证据，现版不再产生 exit=1，须重跑 gate）"
        r["steps"].append(f"闸门：exit={ev.get('exit')} P1={ev.get('effective_p1')} "
                          f"UNVER={len(ev.get('unverified') or [])}｜{ev_p.name}{note}")

    qc_p, qc_t = latest_qc(bd, ch)
    r["qc_md5"] = ""
    if not qc_p:
        r["steps"].append("质检：无报告")
    else:
        # 报告存在 ≠ 报告对现稿有效。上轮报告是对旧稿出的（md5 绑在报告首部），
        # 若盘面只报"有报告"，人就会拿旧报告去批文——必须把绑定关系显性化。
        try:
            import receipt as _rc3
            r["qc_md5"] = _rc3._md5_declared(qc_t)
        except Exception:  # noqa: BLE001
            r["qc_md5"] = ""
        _tag = "（含探针）" if QC_PROBE in qc_t else "（缺探针！）"
        _cur = r.get("md5") or ""
        if r["qc_md5"] and _cur and not (_cur.startswith(r["qc_md5"]) or r["qc_md5"].startswith(_cur)):
            _tag = f"（绑旧稿 {r['qc_md5']}，对现稿 {_cur} 无效）"
        r["steps"].append("质检：报告 " + qc_p.name + _tag)

    cont = jload(bd / "canon" / "chapter_continuity.json", {})
    r["steps"].append("连续性：" + ("已登记" if str(ch) in (cont.get("chapters") or {}) else "未登记"))
    ap = latest_approve(book, ch, r["md5"])
    r["steps"].append("批文：" + (ap.name if ap else "无（或绑的是旧稿）"))
    fo = foreshadow_open(bd, ch)
    r["steps"].append("伏笔：候选未确认 " + (",".join(fo) if fo else "无"))
    dsp = last_event(book, ch, ("reject", "dispatch"))
    acc = last_event(book, ch, ("accept",))
    if dsp:
        state = "已回" if str(acc.get("ts", "")) >= str(dsp.get("ts", "")) else "待回"
        flag = "" if dsp.get("card_md5") == card_md5(book, ch) else "（卡已改版，回执须核）"
        r["steps"].append(f"派单：{dsp.get('role')}｜{state}｜卡指纹 {dsp.get('card_md5')}{flag}")
    # 2026-11-26：回执此前只在 accept 那一刻验一次，此后没有任何入口再查——收单时绿，
    # 事后改坏也不报，封版前才发现就是死锁。这里对已收单的章复检 writer 回执，
    # 把隐形的封版卡点变成每次都看得见的红灯。
    _prod = (dsp or {}).get("role") or "writer"
    if acc:
        try:
            import receipt as _rc
            _rok, _rmsg = _rc.check(book, ch, _prod, quiet=True)
            r["receipt_ok"], r["receipt_msg"] = _rok, _rmsg
            r["receipt_role"] = _prod
            r["steps"].append(f"回执({_prod})：" + ("过" if _rok else "未过｜" + _rmsg))
        except Exception as e:  # noqa: BLE001
            r["steps"].append(f"回执：未检（{e}）")

    # C27（2026-11-26）：原来不读 pipeline 状态，全凭盘上证据猜——状态写了 REWORK/SEALED
    # 也看不见，于是"已驳回"被读成"等回稿"、"已封版"被读成"待质检"。状态与盘冲突时
    # 也不报。现在把状态读出来并做矛盾检查（状态不是判据，冲突才是）。
    st = ((jload(HERE.parent / "04_状态" / "pipeline.json", {}).get("chapters") or {})
          .get(f"{book}::第{ch}章") or {})
    st_name = st.get("status") or ""
    if st_name:
        r["steps"].append(f"状态：{st_name}" + (f"（{st.get('detail')}）" if st.get("detail") else ""))
    if st_name == "SEALED":
        r["next"] = ("状态写 SEALED，但工作位 chapters/ 仍有稿——封版后应移入定稿归档，"
                     "状态与盘不符：人核，不许当已封版")
        return r

    # 判定（按阻塞顺序）
    pending = bool(dsp) and not (acc and str(acc.get("ts", "")) >= str(dsp.get("ts", "")))
    # 状态优先：REWORK 且尚未收单 —— 这一章正被驳回待回稿，不是"等交付"也不是"待质检"。
    # 盘上就算已经落了新稿，只要没走 accept（回执+闸门+回填），一律按未交付算。
    if st_name == "REWORK" and pending:
        # 2026-11-26：pending 只表示「派单后没有 accept 事件」，不等于「稿没回来」。
        # 派单之后正文已重新落盘＝稿回了、只是没走流程。必须分开报，否则人会去催返修、
        # 或把已回的稿当没交——这一章会永远卡在 REWORK。
        try:
            import datetime as _dt
            _d = _dt.datetime.strptime(str(dsp.get("ts", ""))[:19], "%Y-%m-%d %H:%M:%S")
            import sys as _s2
            _s2.path.insert(0, str(HERE))
            from chapter_locator import locate as _loc2
            _bdir = HERE.parent / "02_书库" / book
            _bp = _loc2(_bdir, int(ch)) or (_bdir / "chapters" / f"第{ch:02d}章.md")
            _ret = _bp.is_file() and _bp.stat().st_mtime > _d.timestamp()
        except Exception:  # noqa: BLE001
            _ret = False
        if _ret:
            r["next"] = (f"稿已回（{r['md5']}）但未收单：跑 accept 收单（回执＋闸门＋回填三关），"
                         f"收单后再派质检复检 1 次；不要当已交付、不要重复派")
        else:
            r["next"] = (f"已驳回（REWORK，{st.get('at','')}）待 {dsp.get('role')} 回稿"
                         f"→ 回稿后跑 accept 收单；不要重复派、不要当已交付")
        return r
    if not ev or not same:
        r["next"] = "跑 gate（本稿未被验，先出机器结论）"
    elif int(ev.get("effective_p1") or 0) > 0:
        if pending and st_name == "REWORK":
            r["next"] = (f"已驳回（REWORK，{st.get('at','')}）待 {dsp.get('role')} 回稿"
                         f"→ 回稿后跑 accept 收单；不要重复派、不要当已交付")
        elif pending:
            r["next"] = (f"等 {dsp.get('role')} 回稿（单已派 {dsp.get('ts')}）→ 回稿后跑 accept 收单，不要重复派")
        else:
            r["next"] = (f"分流返修（局部写法）或回作家（结构性，人判）｜"
                         f"作家{duty_on(book, 'writer')}／返修{duty_on(book, 'reviser')}")
    elif not qc_p:
        r["next"] = f"派【质检】卡（P1=0 但无质检报告）｜质检 {duty_on(book, 'qc')}"
    elif (r.get("qc_md5") and r.get("md5")
          and not (r["md5"].startswith(r["qc_md5"]) or r["qc_md5"].startswith(r["md5"]))):
        r["next"] = (f"质检报告绑的是旧稿 {r['qc_md5']}，现稿是 {r['md5']} → 派【质检】复检卡"
                     f"（只核上轮必改＋有没有改出新伤），别拿旧报告背书｜质检 {duty_on(book, 'qc')}")
    elif QC_PROBE not in qc_t:
        r["next"] = "质检报告缺探针 → 退回质检重出（不算注入）"
    elif ap is None:
        if r.get("receipt_ok") is False:
            r["next"] = (f"回执未过，批文会被拒：{r.get('receipt_msg')}"
                         f"｜由作家岗补回执（总控不代写），补完重跑 next_step")
        else:
            r["next"] = "待批文 / 人审（approve）—— 工具绿不等于能封版"
    else:
        r["next"] = "可封版（seal）—— 仍以人审为准"
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int)
    a = ap.parse_args()
    bd = BOOKS / a.book
    if not bd.is_dir():
        print(f"✗ 书不存在：{a.book}")
        return 2
    chs = [a.chapter] if a.chapter else chapters_found(bd)
    if not chs:
        print(f"=== {a.book} === 无正文，下一步：派【作家】卡（{duty_on(a.book, 'writer')}）")
        return 0
    print(f"=== {a.book} 逐章状态 ===")
    for ch in chs:
        r = analyse(bd, a.book, ch)
        head = f"第{ch:02d}章"
        if r["body"]:
            head += f" 稿✓ md5 {r['md5']} {r['hanzi']}字"
        print(head)
        for s in r["steps"]:
            print(f"    · {s}")
        print(f"    ⇒ {r['next']}")
    gaps = [x for x in range(1, max(chs) + 1) if x not in chs]
    if gaps and not a.chapter:
        print(f"⚠ 章号断档：{gaps}（有后章无前章，连续性账会缺基准）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
