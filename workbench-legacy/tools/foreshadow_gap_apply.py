# -*- coding: utf-8 -*-
"""把审核通过的伏笔信息差合并进 foreshadow.json（带备份）。

铁律：
  - 只合并 _review == "accept" 的
  - 合并前自动备份
  - 写入用 newline='\n'（避免 CRLF 污染 md5）
  - 保留原有字段，只新增 item["info_gap"]

用法：
  python foreshadow_gap_apply.py --book 我在南梁写死法 --dry   # 预览
  python foreshadow_gap_apply.py --book 我在南梁写死法         # 真合并
"""
from __future__ import annotations
import argparse, json, pathlib, shutil, sys
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
DRAFT = WB / "_foreshadow_gap_draft.json"
BACKUP_DIR = WB / "_backups"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    fs_path = BOOKS / a.book / "canon" / "foreshadow.json"
    draft = json.loads(DRAFT.read_text(encoding="utf-8"))
    d = json.loads(fs_path.read_text(encoding="utf-8"))

    accept = {k: v for k, v in draft.items() if v.get("_review") == "accept"}
    if not accept:
        print("没有 _review=accept 的条目，退出"); return

    print(f"将合并 {len(accept)} 条：")
    changed = 0
    for item in d.get("items", []):
        fid = item.get("id")
        if fid not in accept:
            continue
        v = accept[fid]
        old = item.get("info_gap")
        item["info_gap"] = {
            "reader_known": v.get("reader_known"),
            "author_answer": v.get("author_answer"),
            "reveal_chapter": v.get("reveal_chapter"),
            "source": "ai_draft_human_reviewed",
            "reviewed_at": datetime.now().strftime("%Y-%m-%d"),
        }
        print(f"  {fid}")
        print(f"    读者已知：{item['info_gap']['reader_known']}")
        print(f"    作者答案：{item['info_gap']['author_answer']}")
        if old:
            print(f"    （覆盖旧值：{str(old)[:60]}）")
        changed += 1

    if a.dry:
        print(f"\n[dry] 未写入。实际会改 {changed} 条。")
        return

    BACKUP_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = BACKUP_DIR / f"foreshadow_{a.book}_{ts}.json"
    shutil.copy2(fs_path, bak)
    with open(fs_path, "w", encoding="utf-8", newline="\n") as fp:
        json.dump(d, fp, ensure_ascii=False, indent=1)
    print(f"\n✓ 已写回 {fs_path.name}（改 {changed} 条）")
    print(f"  备份：{bak.name}")


if __name__ == "__main__":
    main()
