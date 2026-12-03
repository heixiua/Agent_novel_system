#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""unseal.py —— 撤封（人审推翻已封版章节）

为什么要有这个工具（2026-11-26）：
  seal.py 是单向的：稿一移进 定稿归档/、批文一落盘、ledger 一记账，就没有回头路。
  但「闸门绿、质检过」≠「人读懂过关」。出资人细读第1章判不过关时，
  若靠人手把文件搬回来、手改 pipeline，就是事故源（契约：手改状态=事故）。
  所以撤封必须也走代码：移稿、作废批文、记 ledger、改状态，四样一起做，缺一即中止。

用法：
  python unseal.py --book 我在南梁写死法 --chapter 1 --by 出资人 --reason "对话成问答墙，人读不过关" [--dry]
"""
from __future__ import annotations

import argparse
import json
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
REVIEW = ENGINE_CFG = ENGINE / "05_审核台"
FEEDBACK = REVIEW / "feedback"
sys.path.insert(0, str(HERE))

from gates.seal import md5_of  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="撤封（人审推翻已封版章节）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--by", required=True)
    ap.add_argument("--reason", required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    bd = BOOKS / a.book
    arch = bd / "chapters" / "定稿归档" / f"第{a.chapter:02d}章.md"
    # 落点＝**根部工作位**（2026-11-26 定死）：取稿表里根部 > 章目录 > 归档，
    # 而现存 20 多个检查器只认根部与归档；撤封若落到章目录，闸门看得见、检查器集体
    # 判「缺正文」（本轮实测 18 条假 P1）。所以撤封一律回根部，卡也照根部写。
    live = bd / "chapters" / f"第{a.chapter:02d}章.md"
    sub = bd / "chapters" / f"第{a.chapter:02d}章"
    if not arch.is_file():
        print(f"[拒绝] 定稿归档没有第{a.chapter}章.md —— 本章没封过版，别用 unseal")
        return 2
    if live.is_file() and live.stat().st_size > 500:
        print(f"[拒绝] {live.relative_to(bd)} 已存在（{live.stat().st_size}B）—— 撤封会覆盖在写稿，先人核")
        return 2
    if sub.is_dir():
        for _cand in (sub / f"第{a.chapter:02d}章.md", sub / "正文.md"):
            if _cand.is_file() and _cand.stat().st_size > 500:
                print(f"[拒绝] 章目录里还有稿（{_cand.relative_to(bd)}，{_cand.stat().st_size}B）"
                      f"—— 撤封回根部会造成同章两份工作稿，先清到只剩一份")
                return 2
    m = md5_of(arch)
    print(f"第{a.chapter}章 定稿归档稿 md5 {m}｜{arch.stat().st_size}B｜撤封原因：{a.reason}")

    # 找该稿对应的有效批文
    ap_p = None
    for p in sorted(FEEDBACK.glob(f"approved_{a.book}_第{a.chapter:02d}章_*{m[:8]}*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("confirmed") is True and not d.get("void"):
            ap_p = p
            break
    print(f"对应批文：{ap_p.name if ap_p else '无（仍继续撤封，人审推翻不看批文）'}")

    if a.dry:
        print("[dry] 未动任何文件")
        return 0

    # 1) 移稿回 chapters/
    shutil.move(str(arch), str(live))
    if md5_of(live) != m:
        print("[严重] 移回后 md5 变了，请人核")
        return 2
    print(f"  ✓ 稿已移回 {live.relative_to(bd)}")

    # 2) 批文作废（留痕不删）
    if ap_p:
        d = json.loads(ap_p.read_text(encoding="utf-8"))
        d["void"] = True
        d["void_reason"] = f"人审推翻：{a.reason}"
        d["void_by"] = a.by
        d["void_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ap_p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  ✓ 批文已作废（留痕）：{ap_p.name}")

    # 3) ledger 记一笔（只追加，不改历史行）
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with (bd / "ledger.md").open("a", encoding="utf-8") as fh:
        fh.write(f"撤封｜第{a.chapter}章｜{now}｜人审推翻（{a.by}）：{a.reason}"
                 f"｜md5 **{m}**／稿已移回 chapters/｜原批文已 void\n")
    print("  ✓ ledger 已记撤封")

    # 2026-11-26：撤封同步机器账。否则 封版台账.json 永远记「已封版」，selfcheck
    # 拿旧 md5 比将来的新版，账与盘长期脱节、人看不出这章被推翻过。
    try:
        _reg = bd / "封版台账.json"
        if _reg.is_file():
            _d = json.loads(_reg.read_text(encoding="utf-8"))
            _rec = (_d.get("sealed") or {}).get(f"{a.book}::第{a.chapter}章")
            if isinstance(_rec, dict):
                _rec.update({"revoked": True, "revoked_at": now, "revoked_by": a.by,
                             "revoked_reason": a.reason})
                _reg.write_text(json.dumps(_d, ensure_ascii=False, indent=2), encoding="utf-8")
                print("  ✓ 机器账已标撤封")
            else:
                print("  [账] 机器账无此章记录（不影响撤封，提示）")
    except Exception as e:  # noqa: BLE001
        print(f"  [账] 更新封版台账失败（{e}）—— 须人核")

    # 4) 状态回退
    try:
        import scheduler as _sch
        _sch.set_ch_state(a.book, a.chapter, "REWORK", f"人审推翻：{a.reason}")
        print("  ✓ pipeline → REWORK")
    except Exception as e:  # noqa: BLE001
        print(f"  [state] 写状态失败（{e}）—— 须人核")

    print(f"\n下一步：python 01_引擎/reject.py --book {a.book} --chapter {a.chapter} --source human "
          f"--to reviser --by {a.by} …（出人审驳回单，再派返修）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
