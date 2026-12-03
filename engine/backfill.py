#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""backfill.py —— 一章过闸后，把正文里的变化回填进真源（伏笔/物品/时间/位置/人物）。

出资人 2026-11-24 定："过闸后立即自动回填"。写正文只是产出的一半，回填才是长篇记忆。

回填五类（保守原则：只记客观出现，不臆造属性/状态，拿不准列待确认）：
  1. 时间/位置 → canon/chapter_continuity.json 的 chapters[ch]（复用 chapter_continuity.scan_chapter）
  2. 伏笔       → 对照卷弧/foreshadow.json 的埋收章号，正文命中锚点则更新 db.foreshadows（保守）
  3. 物品       → db.entities(kind=item) + canon/items.json 的 last_seen_chapter
  4. 地点       → db.entities(kind=location) + canon/locations.json 的 appeared_in
  5. 人物       → db.entities(kind=character) 的 last_chapter

每次回填写 evidence/backfill_第NN章_<ts>.json 审计（改了什么/待确认什么）。
幂等：重复跑同一章不产生重复记录。

用法：
  python backfill.py --book 我在南梁写死法 --chapter 1
  python backfill.py --book ... --chapter 1 --dry      # 只报会改什么，不写
"""
from __future__ import annotations
import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engine_io as io  # noqa: E402  原子写/真实返回码
SYS = HERE.parent
BOOKS = SYS / "02_书库"
CHECKS = HERE / "gates" / "checks"
sys.path.insert(0, str(CHECKS))
import chapter_continuity as cc  # noqa: E402


def foreshadow_due(book: str, ch: int) -> dict:
    """写第N章时算『本章该回收/该加重点的伏笔』，供定向注入。

    2026-11-25 三模型化：按 type 分流，不再一律催回收——
      identity_secret : 有 planned_recover_chapter → 本章回收=加重（due）/近5章铺垫（near）
      through_object  : 有 highlight_chapters → 本章是加重点，提醒"让它再出现一次"，不是回收
      single_beat     : 全程不提示（仅服务单场，禁止回收）
    伏笔内容真源是 foreshadow.json；本函数只读不算、不写。
    """
    fp = BOOKS / book / "canon" / "foreshadow.json"
    if not fp.is_file():
        return {"due": [], "near": [], "highlight": []}
    d = json.loads(fp.read_text(encoding="utf-8"))
    due, near, highlight = [], [], []
    for it in d.get("items", []):
        typ = it.get("type", "")
        rec = {"id": it.get("id"), "content": it.get("content", "")[:80],
               "type": typ, "notes": it.get("notes", "")[:120],
               "recover_mode": it.get("recover_mode", "")}
        # 身份秘密：回收窗口
        if typ == "identity_secret":
            rc = it.get("planned_recover_chapter")
            if not rc:
                continue
            try:
                rc = int(rc)
            except Exception:
                continue
            if rc == ch:
                due.append(rec)
            elif ch < rc <= ch + 5:
                rec["in"] = rc - ch
                near.append(rec)
        # 贯穿物：加重点窗口（不是回收）
        elif typ == "through_object":
            hcs = it.get("highlight_chapters") or []
            if ch in [int(x) for x in hcs if str(x).isdigit()]:
                highlight.append(rec)
        # single_beat: 不提示
    return {"due": due, "near": near, "highlight": highlight}


def chapter_text(book: str, ch: int) -> tuple[str, Path | None]:
    bd = BOOKS / book / "chapters"
    for sub in ("", "定稿归档"):
        for suf in ("", "_最终定稿"):
            p = bd / sub / f"第{ch:02d}章{suf}.md"
            if p.is_file():
                return p.read_text(encoding="utf-8"), p
    return "", None


def db_path(book: str) -> Path:
    return BOOKS / book / "evidence" / f"{book}.db"


def backfill_continuity(book: str, ch: int, text: str, dry: bool) -> dict:
    # 2026-11-26：带书名扫 —— 地点词表按本书 locations.json 注入，不再用别书的硬编码地名
    r = cc.scan_chapter(text, ch, book)
    if r.get("issues"):
        return {"changed": False, "note": "本章时间线有P0问题，跳过回填", "issues": r["issues"]}
    # 抽不到任何事实就不写：空壳账比空账更坏 —— 账上看着「登记过」，内容却是 {} 或 places=[]
    if not (r.get("start") or r.get("end") or r.get("main_place") or r.get("places")):
        return {"changed": False, "note": "unparsed：本章未抽到时间/地点，不回填空壳"}
    d = cc.load(book)
    key = str(ch)
    old = d["chapters"].get(key, {})
    new = dict(old)
    if r.get("start"):
        new["start"] = r["start"]
    if r.get("end"):
        new["end"] = r["end"]
    if r.get("main_place"):
        new["main_place"] = r["main_place"]
    if new.get("places") != r.get("places"):
        new["places"] = r.get("places", [])
    changed = new != old
    if changed and not dry:
        d["chapters"][key] = new
        cc.save(book, d)
    return {"changed": changed, "old": old, "new": new if changed else None}


def backfill_db_entities(book: str, ch: int, text: str, dry: bool) -> dict:
    """扫正文里出现的已登记实体名，更新 last_chapter（不新增实体，不臆造属性）。

    2026-11-25 修（C3）：无 db 时不再静默返回 changed:false——那会被上层当成
    「回填过、无变化」。改为 unverified:true，让调用方/证据明确「这一项没基准」。
    """
    p = db_path(book)
    if not p.is_file():
        return {"changed": False, "unverified": True, "touched": [],
                "note": "无db：实体未回填（不是无变化）"}
    con = sqlite3.connect(str(p))
    rows = con.execute("select name,kind,first_chapter,last_chapter from entities where book=?", (book,)).fetchall()
    touched = []
    for name, kind, first, last in rows:
        if not name or name not in text:
            continue
        if last is None or last < ch:
            touched.append((name, kind, first, last, ch))
    if touched and not dry:
        for name, kind, first, last, newch in touched:
            con.execute("update entities set last_chapter=?,updated_at=? where book=? and name=?",
                        (newch, datetime.now().isoformat(timespec="seconds"), book, name))
        con.commit()
    con.close()
    return {"changed": bool(touched), "touched": [{"name": t[0], "kind": t[1], "last": t[3], "->": t[4]} for t in touched]}


def backfill_foreshadow(book: str, ch: int, text: str, dry: bool) -> dict:
    """伏笔回填（保守）：以 canon/foreshadow.json 为唯一真源，扫正文锚点出候选，
    不自动改 status —— 埋/收是语义判断，机器只提醒，人工/定向注入确认后才改真源。

    2026-11-25 修「无 db 即空转」：原版先查 db.foreshadows，本书没有 db 就直接返回
    {"note":"无db"}，于是 20 条伏笔永远停在「已规划」、回填形同不存在。现在全部读 json。
    """
    fp = BOOKS / book / "canon" / "foreshadow.json"
    if not fp.is_file():
        return {"changed": False, "note": "无foreshadow.json"}
    d = json.loads(fp.read_text(encoding="utf-8"))
    # 2026-11-25 修（真第1章实测踩到）：只靠 content 前 4 字连续出现在正文里判定，
    # 抽象概述型伏笔（FS-001「沈砚在公堂上忽然知道…」）永远命中不了，候选恒空。
    # 补确定性来源：任务卡「承诺记账」写了 FS-xxx，就是本章声明要埋/收的。
    card_ids = set()
    card = BOOKS / book / "chapters" / f"第{ch:02d}章" / "任务卡.md"
    if card.is_file():
        try:
            card_ids = set(re.findall(r"FS-\d{3}", card.read_text(encoding="utf-8")))
        except Exception:
            card_ids = set()
    planted, due = [], []
    for it in d.get("items", []):
        fid = it.get("id")
        st = it.get("status") or "已规划"
        pc = it.get("planted_chapter")
        rc = it.get("planned_recover_chapter")
        if it.get("kind") == "single_beat" or it.get("type") == "single_beat":
            continue                      # 单点高光不回收、不参与回填
        # 埋：① 任务卡声明优先（确定性）② 否则退回正文锚点（尽力）
        if isinstance(pc, int) and pc <= ch and st == "已规划":
            if fid in card_ids:
                planted.append({"id": fid, "anchor": "任务卡承诺记账",
                                "planted_chapter": pc, "source": "card"})
            else:
                anchor = (it.get("anchor") or it.get("content") or "")[:6]
                if anchor and anchor[:4] in text:
                    planted.append({"id": fid, "anchor": anchor,
                                    "planted_chapter": pc, "source": "text"})
        # 收：本章正是规划回收章 → 强制提醒，不自动改状态
        if isinstance(rc, int) and rc == ch and st in ("已规划", "已埋"):
            due.append({"id": fid, "reason": f"规划第{ch}章回收",
                        "content": (it.get("content") or "")[:60]})
    return {"changed": False,              # 伏笔状态机人工确认，机器只提醒
            "card_declared": sorted(card_ids),
            "planted_candidates": planted, "recover_due": due,
            "note": "伏笔状态不自动改；候选落 evidence，人工/定向注入确认后才改 foreshadow.json"}



def backfill_json_appear(book: str, ch: int, text: str, dry: bool) -> dict:
    """物品/地点出现记录：只写 db.entities（唯一真源），json 降级为只读派生视图。

    2026-11-24 修历史坑"双源不同步"：原来同时写 items.json/locations.json 和 db，
    同一实体两份，正是 b834997 修过的双源分裂重演。现在 db 为真源，
    items.json/locations.json 由 sync_entities.py 从 db 派生（只读，回填不碰）。
    """
    p = db_path(book)
    if not p.is_file():
        return {"db_entities": {"item": [], "location": []}, "unverified": True,
                "note": "无db：items/locations 未回填（不是无变化）"}
    con = sqlite3.connect(str(p))
    kinds = {"item": [], "location": []}
    rows = con.execute("select name,kind,last_chapter from entities where book=? and kind in ('item','location')",
                       (book,)).fetchall()
    for name, kind, last in rows:
        if name and name in text and (last is None or last < ch):
            kinds.setdefault(kind, []).append(name)
            if not dry:
                con.execute("update entities set last_chapter=?,updated_at=? where book=? and name=?",
                            (ch, datetime.now().isoformat(timespec="seconds"), book, name))
    if not dry:
        con.commit()
    con.close()
    return {"db_entities": kinds,
            "note": "db.entities 为真源；items.json/locations.json 为派生只读，不回填"}


def main() -> int:
    ap = argparse.ArgumentParser(description="过闸后回填真源（伏笔/物品/时间/位置/人物）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    text, path = chapter_text(a.book, a.chapter)
    if not text:
        print(f"✗ 第{a.chapter}章无正文")
        return 2
    print(f"=== 回填 {a.book} 第{a.chapter}章（{'dry' if a.dry else '写入'}）===")
    r1 = backfill_continuity(a.book, a.chapter, text, a.dry)
    r2 = backfill_db_entities(a.book, a.chapter, text, a.dry)
    r3 = backfill_foreshadow(a.book, a.chapter, text, a.dry)
    r4 = backfill_json_appear(a.book, a.chapter, text, a.dry)
    print("  时间/位置:", "改" if r1.get("changed") else "无变化", r1.get("note", ""))
    print("  实体last_chapter:",
          "无db·未回填" if r2.get("unverified") else f"{len(r2.get('touched', []))}个",
          r2.get("touched", [])[:5])
    print("  伏笔待确认:", "埋候选", r3.get("planted_candidates"), "回收到期", r3.get("recover_due"))
    print("  items/locations:",
          "无db·未回填" if r4.get("unverified") else {k: f"{len(v)}个" for k, v in (r4.get("db_entities") or {}).items()})
    if not a.dry:
        d = BOOKS / a.book / "evidence"
        d.mkdir(parents=True, exist_ok=True)
        rec = {"book": a.book, "chapter": a.chapter,
               "at": datetime.now().isoformat(timespec="seconds"),
               "continuity": r1, "entities": r2, "foreshadow": r3, "json_appear": r4}
        p = d / f"backfill_第{a.chapter:02d}章_{datetime.now():%Y%m%d_%H%M%S}.json"
        io.atomic_write(p, json.dumps(rec, ensure_ascii=False, indent=2))
        print(f"  审计落盘 {p.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
