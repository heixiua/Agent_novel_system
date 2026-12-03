#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""sync_foreshadow.py —— 【历史遗留·默认禁用】把 <书名>.db 的 foreshadows 表回写 foreshadow.json。

⛔ 2026-11-25：口径已变。**伏笔内容唯一真源 = canon/foreshadow.json，db 不再是真源。**
本脚本方向是 db→json，跑一次会用 db 覆盖真源（content/notes/type/planned/status 全被改），
且旧 status 派生是「已埋/待埋」，与新四态口径（已规划/已埋/已回收/已作废）冲突。
默认直接拒绝；确需反向派生时须显式加 --force-from-db，并在跑前备份 json。
正确方向：json→db 派生（json 写，db 读），不是本脚本。

用法：
    python -X utf8 sync_foreshadow.py --book 除名碑 --check            # 只比对（仍受护栏保护）
    python -X utf8 sync_foreshadow.py --book 除名碑 --force-from-db    # 明知风险才用

由来：DB-46 手抄三条、DB-49 想换锚点，两次都因为「没有生成器」只能手改。

字段口径（仅 --force-from-db 时生效）：
    content / notes(risk) / planned_recover_chapter / status 四类以 db 为准；
    status 派生按新四态口径：「已埋」有章号，否则「已规划」（不再写旧值「待埋」）。
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / "02_书库"


def load_db(book: str):
    db = LIB / book / "evidence" / f"{book}.db"
    if not db.is_file():
        sys.exit(f"找不到追踪库：{db}")
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "select * from foreshadows where book=? order by code", (book,)
    ).fetchall()
    con.close()
    return {r["code"]: dict(r) for r in rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--force-from-db", action="store_true",
                    help="明知风险：允许用 db 覆盖 json（须先备份 json）")
    ap.add_argument("--type-report", action="store_true",
                    help="按三模型分组统计type + 输出db已有的gap_chapters埋伏距离分布")
    a = ap.parse_args()

    # 护栏：json 是真源，db→json 属反向覆盖，未显式授权一律拒绝
    if not a.type_report and not a.force_from_db:
        sys.exit(
            "拒绝执行：foreshadow.json 是唯一真源，本脚本方向是 db→json（反向覆盖）。\n"
            "  只读比对：加 --check 也需 --force-from-db；纯统计：用 --type-report。\n"
            "  确需反向派生：备份 json 后加 --force-from-db。"
        )

    if a.type_report:
        con = sqlite3.connect(str(LIB / a.book / "evidence" / f"{a.book}.db"))
        con.row_factory = sqlite3.Row
        rows = con.execute("select code,type,planted_chapter,resolved_chapter,gap_chapters,mentioned from foreshadows where book=? order by code", (a.book,)).fetchall()
        con.close()
        groups = {}
        for r in rows:
            t = r["type"] or "(空)"
            groups.setdefault(t, []).append(r["code"])
        print(f"=== {a.book} 伏笔三模型分布 ===")
        for t, codes in groups.items():
            need = {"through_object": "不要求回收", "identity_secret": "要求回收(加重)",
                    "single_beat": "禁止回收"}.get(t, "未分类(旧值)")
            print(f"  {t} [{need}]: {len(codes)}条 {codes}")
        print("  --- 埋伏距离(gap_chapters) ---")
        for r in rows:
            if r["gap_chapters"] is not None:
                print(f"  {r['code']}: 埋{r['planted_chapter']}→收{r['resolved_chapter']} gap={r['gap_chapters']}")
        return

    # 2026-11-23 消灭双源：唯一派生页在 canon/，书根那份废弃
    page = LIB / a.book / "canon" / "foreshadow.json"
    data = json.loads(page.read_text(encoding="utf-8"))
    db = load_db(a.book)

    changed = []
    for item in data.get("items", []):
        r = db.get(item.get("id"))
        if not r:
            continue
        old = dict(item)
        if r.get("content"):
            item["content"] = r["content"]
        if r.get("resolved_chapter"):
            item["planned_recover_chapter"] = r["resolved_chapter"]
        item["status"] = "已埋" if r.get("planted_chapter") else "已规划"
        if r.get("risk"):
            item["notes"] = r["risk"]
        # 2026-11-23：type 以 db 为真源（db.foreshadows.type 存三模型值）
        if r.get("type") and r["type"] != item.get("type"):
            item["type"] = r["type"]
        if item != old:
            changed.append(item["id"])

    planted = sum(1 for i in data["items"] if i.get("status") == "已埋")
    stats = {
        "total": len(data["items"]),
        "已埋": planted,
        "已规划": len(data["items"]) - planted,
    }
    if data.get("stats") != stats:
        data["stats"] = stats
        changed.append("stats")

    if a.check:
        print("差异条目:", changed if changed else "无")
        sys.exit(1 if changed else 0)

    if not changed:
        print("派生页已是最新，无改动")
        return
    page.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"已回写 {page.name}: {', '.join(changed)}")


if __name__ == "__main__":
    main()
