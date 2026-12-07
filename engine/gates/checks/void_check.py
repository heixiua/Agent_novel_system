#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""void_check.py —— 作废账对账（第 24 查，2026-11-25 新增）

治的病：旧稿被删了，但它的「账」还留在真源里，而且被检查器当真源读——
    · chapter_continuity.json 留着已作废第 1-6 章的地点/日期/在场/摘要；
    · items.json 是旧稿道具账；
    · style_samples / 正面样本抽自已作废稿。
人记不住这些，所以把「作废」写进 canon/_void_registry.json，本查逐条对账。

六条判据：
    P1 VOID_REGISTRY_MISSING       没有登记表，等于无法判作废
    P1 CONTINUITY_GHOST             continuity 有第N章记录，但 chapters 无该章正文（有账无稿）
    P1 VOID_CHAPTER_IN_LEDGER       该章号已登记作废，continuity 却还有记录（脏账没清）
    P1 SAMPLE_FROM_VOID_CHAPTER     样本文件出现已作废章的「最终定稿」字样（拿废稿当声纹锚）
    P2 VOID_FILE_STILL_LISTED       作废文件仍挂在某岗注入清单里（注入已被 read_book_ctx 兜住，但仍应清）
    P2 ITEM_FROM_VOID               物品条目的首次出现章已作废（可能是旧稿道具，交人判）
    P2 VOID_CHAPTER_REBORN          已登记作废的章现在有正文了（重写完成，该从登记表摘掉）

协议：stdout 打 [P1]/[P2] 明细 + 末行 `P0= x P1= y P2= z`，exit 2 表示不可放行。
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


sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None

ENGINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ENGINE))
BOOKS = PATHS.library

import void_registry as vr  # noqa: E402

SAMPLE_FILES = ("bible/style_samples.md", "materials/正面样本.md")
VOID_SUFFIX = ("最终定稿",)


import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # 01_引擎（chapter_locator 所在）
from chapter_locator import locate as _locate  # 取稿唯一入口（C37）

def chapter_file(root: Path, n: int) -> Path | None:
    """2026-11-26 C37：统一取稿入口（含章目录稿）。"""
    return _locate(root, n)


def ch_of(v) -> int | None:
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        m = re.search(r"(\d+)", v)
        return int(m.group(1)) if m else None
    return None


def run(book: str) -> int:
    root = BOOKS / book
    p0 = p1 = p2 = 0
    lines: list[tuple[str, str]] = []

    reg = vr.load(book)
    reg_path = vr.reg_path(book)
    # 没登记表本身不等于有病：干净新书（从零开写、无删稿史）可以先空着。
    # 但一旦查出旧稿痕迹（有账无稿等），没有登记表就无从判它是不是废稿 → 下面升级为 P1。
    reg_missing = not reg_path.is_file()

    void_ch = {int(k): v for k, v in reg.get("chapters", {}).items()
               if str(k).isdigit() or str(k).isnumeric()}

    # ── continuity 账 vs 正文 ──
    cc_p = root / "canon" / "chapter_continuity.json"
    if cc_p.is_file():
        try:
            chapters = (json.loads(cc_p.read_text(encoding="utf-8")) or {}).get("chapters") or {}
        except Exception as e:  # noqa: BLE001
            chapters = {}
            p2 += 1
            lines.append(("P2", f"CONTINUITY_UNREADABLE 读不动 chapter_continuity.json：{e}"))
        for k in chapters:
            n = ch_of(k)
            if n is None:
                continue
            has_text = chapter_file(root, n) is not None
            if n in void_ch:
                p1 += 1
                lines.append(("P1", f"VOID_CHAPTER_IN_LEDGER 第{n}章已登记作废"
                                    f"（{void_ch[n].get('reason', '')}），continuity 却仍有记录——脏账没清"))
                continue
            if not has_text:
                p1 += 1
                lines.append(("P1", f"CONTINUITY_GHOST 第{n}章 continuity 有记录"
                                    f"（{str(chapters[k].get('date', ''))[:16]}），但章节正文不存在——有账无稿"))

    # ── 样本文件里出现已作废章 ──
    # 注意：已登记 paused/cleared/retired 的文件属「受控」，不在此条报错（否则停用说明里
    # 自己写的「原抽自第01…08章最终定稿」会被当成仍在当锚，变成自打误报）。
    # 只有「没登记、却还在引废稿章」才是真危险。
    for rel in SAMPLE_FILES:
        pth = root / rel
        if not pth.is_file():
            continue
        if vr.file_mode(book, rel) in vr.MODES:
            continue
        txt = pth.read_text(encoding="utf-8", errors="ignore")
        for suf in VOID_SUFFIX:
            if suf not in txt:
                continue
            for n in void_ch:
                if re.search(rf"第\s*0?{n}\s*章", txt):
                    p1 += 1
                    lines.append(("P1", f"SAMPLE_FROM_VOID_CHAPTER {rel} 引用了已作废的第{n}章"
                                        f"（{suf}）——废稿句子在当声纹锚，且该文件未登记停用"))
                    break
            break

    # ── 作废文件仍挂在注入清单 ──
    try:
        import roles  # noqa: E402
        _bd = Path(roles.BOOKS) / book if hasattr(roles, "BOOKS") else None
        for role, _files in roles.CTX_FILES.items():
            # 2026-11-26：必须按书算「实际会注入的清单」（roles._ctx_files_for 吃 ctx_override.json），
            # 直接拿共享 CTX_FILES 判会把已经按书摘掉的项当成还在挂，检查器与注入源不同步 = 假红。
            files = roles._ctx_files_for(role, _bd) if _bd is not None else _files
            for rel in files:
                if "{vol}" in rel:
                    continue
                mode = vr.file_mode(book, rel)
                if mode in vr.MODES:
                    p2 += 1
                    lines.append(("P2", f"VOID_FILE_STILL_LISTED {role} 的注入清单仍列 {rel}"
                                        f"（{mode}）：read_book_ctx 已兜住不注入，建议清清单"))
    except Exception as e:  # noqa: BLE001
        p2 += 1
        lines.append(("P2", f"ROLES_UNREADABLE 读不到 roles.CTX_FILES：{e}"))

    # ── 物品旧账 ──
    it_p = root / "canon" / "items.json"
    if it_p.is_file():
        try:
            items = (json.loads(it_p.read_text(encoding="utf-8")) or {}).get("items") or []
        except Exception:  # noqa: BLE001
            items = []
        for it in items:
            n = ch_of((it.get("acquired") or {}).get("chapter"))
            if n and n in void_ch and not it.get("legacy"):
                p2 += 1
                lines.append(("P2", f"ITEM_FROM_VOID {it.get('id', '?')}「{it.get('name', '')}」"
                                    f"首次出现在已作废的第{n}章——旧稿道具，交人判去留"))
                break   # 同类只报一条，免得刷屏

    # ── 作废章已复活 ──
    for n in sorted(void_ch):
        if chapter_file(root, n) is not None:
            p2 += 1
            lines.append(("P2", f"VOID_CHAPTER_REBORN 第{n}章已有正文（重写完成），"
                                f"应从 _void_registry 摘掉，否则注入/检查会一直当它已死"))

    # ── 无登记表：有病才升级，没病只提示 ──
    if reg_missing:
        if p1 > 0:
            p1 += 1
            lines.append(("P1", "VOID_REGISTRY_MISSING 本书查出旧稿痕迹，却没有 canon/_void_registry.json——"
                                "无从判哪几章是废稿，旧稿会被当真源"))
        else:
            p2 += 1
            lines.append(("P2", "VOID_REGISTRY_MISSING 未建 canon/_void_registry.json："
                                "本书暂无旧稿痕迹，仅提示；一旦删改过章必须建表，否则上面那条会升级 P1"))

    for lv, msg in lines:
        print(f"[{lv}] {msg}")
    print(f"P0= {p0} P1= {p1} P2= {p2}")
    return 2 if (p0 + p1) > 0 else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="作废账对账（第 24 查）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, default=0)   # 兼容 gate 传参，全书级
    a = ap.parse_args()
    return run(a.book)


if __name__ == "__main__":
    sys.exit(main())
