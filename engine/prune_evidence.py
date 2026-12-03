# -*- coding: utf-8 -*-
"""证据库瘦身：每章只保留最近 N 份 gate 证据，旧的移入 evidence_archive/。

背景：每次跑 gate 都会往 evidence/ 写一份 json，只增不减。2026-11-24 一次性清到
每章 2 份后，当天又跑了几轮全量，115 份又长回来了 —— 清理必须是可重复执行的命令，
不是一次性动作。

用法：
    python prune_evidence.py --book 我在南梁写死法            # 预演，只打印
    python prune_evidence.py --book 我在南梁写死法 --apply    # 真删（先拷后删）
    python prune_evidence.py --all --keep 2 --apply

约定：保留每章最近 N 份（默认 2）。.db 与 revision_*.json 不动。
"""
import argparse
import collections
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIB = ROOT / "02_书库"
# 2026-11-25 修（三阶）：证据档案不能放 98_归档 —— 常驻契约明写「98_归档 是废料区、禁引用」，
# 而 seal.find_evidence 要兜底读它。放书内 evidence_archive/，既不违契约，又随书走。
# ARC 不再用全局路径，改在 prune() 内按书落 02_书库/<书>/evidence_archive/。


def prune(book: str, keep: int, apply: bool) -> int:
    ev = LIB / book / "evidence"
    if not ev.is_dir():
        print(f"  {book}: 无 evidence 目录")
        return 0
    # 2026-11-25 修（二阶推演）：只有 gate 写的证据 `{book}_第NN章_YYYYMMDD_HHMMSS.json`
    # 才参与瘦身。原实现按「文件名含第N章」归组，会把 void_/backfill_candidates_/qc_/
    # _baseline/_guard_snapshot/.db/旧 txt 全卷进来；"其他"组还会被砍到只剩 keep 份
    # → 自动瘦身一开就把基线快照和作废审计删掉。白名单是自动化的前提。
    gate_re = re.compile(rf"^{re.escape(book)}_第(\d+)章_\d{{8}}_\d{{6}}\.json$")
    groups = collections.defaultdict(list)
    for p in ev.iterdir():
        if not p.is_file() or p.suffix != ".json":
            continue
        m = gate_re.match(p.name)
        if not m:
            continue
        groups[m.group(1)].append(p)

    removed = 0
    for key, ps in groups.items():
        ps.sort(key=lambda x: (x.stat().st_mtime, x.name), reverse=True)
        if key == "revision":
            continue
        for p in ps[keep:]:
            if apply:
                dst = LIB / book / "evidence_archive" / p.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                p.unlink()
            removed += 1
    print(f"  {book}: 证据 {sum(len(v) for v in groups.values())} 份，"
          f"{'移走' if apply else '可移走'} {removed} 份，每章留 {keep}")
    return removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--keep", type=int, default=2)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    books = [a.book] if a.book else [d.name for d in LIB.iterdir() if d.is_dir()]
    if not a.book and not a.all:
        print("需要 --book <书> 或 --all")
        return 2
    total = 0
    for b in books:
        total += prune(b, a.keep, a.apply)
    print(f"合计{'移走' if a.apply else '可移走'} {total} 份"
          + ("（已归档到 evidence_archive/）" if a.apply else "（预演，加 --apply 执行）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
