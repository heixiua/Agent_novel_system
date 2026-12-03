#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""scan_dups.py —— 目录盘点：重复文件 + 技能分散 + 目录体积（结果写文件，终端只打摘要）"""
import hashlib, os, sys, json, io
from collections import defaultdict
from pathlib import Path

ROOT = Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything")
SKIP = {"node_modules", ".git", "__pycache__", ".venv", "dist", "build"}

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

size_map = defaultdict(list)
total_files = 0
total_bytes = 0
top_stats = defaultdict(lambda: [0, 0])  # top -> [files, bytes]
suffix_stats = defaultdict(lambda: [0, 0])

for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP]
    for fn in filenames:
        p = Path(dirpath) / fn
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_size == 0:
            continue
        total_files += 1
        total_bytes += st.st_size
        rel = p.relative_to(ROOT)
        top = rel.parts[0] if len(rel.parts) > 1 else "(root)"
        top_stats[top][0] += 1
        top_stats[top][1] += st.st_size
        suffix_stats[p.suffix.lower()][0] += 1
        suffix_stats[p.suffix.lower()][1] += st.st_size
        size_map[st.st_size].append(p)

# 只对同大小候选算哈希
dup_groups = []
for size, paths in size_map.items():
    if len(paths) < 2:
        continue
    hmap = defaultdict(list)
    for p in paths:
        try:
            h = hashlib.md5(p.read_bytes()).hexdigest()
        except OSError:
            continue
        hmap[h].append(p)
    for h, ps in hmap.items():
        if len(ps) > 1:
            dup_groups.append({"size": size, "count": len(ps),
                               "waste": size * (len(ps) - 1),
                               "paths": [str(x.relative_to(ROOT)) for x in ps]})

dup_groups.sort(key=lambda x: -x["waste"])

# 按顶层目录聚合浪费
waste_by_top = defaultdict(int)
for g in dup_groups:
    tops = {Path(p).parts[0] for p in g["paths"] if len(Path(p).parts) > 1}
    for t in tops:
        waste_by_top[t] += g["waste"] // max(1, len(tops))

# skills 分散检查
skill_hits = []
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP]
    for fn in filenames:
        low = fn.lower()
        if low.endswith((".md",)) and any(k in low for k in ("skill", "playbook", "taste", "design")):
            p = Path(dirpath) / fn
            skill_hits.append(str(p.relative_to(ROOT)))

report = {
    "total_files": total_files,
    "total_mb": round(total_bytes / 1048576, 1),
    "top_dirs": sorted(({"name": k, "files": v[0], "mb": round(v[1] / 1048576, 1)}
                        for k, v in top_stats.items()), key=lambda x: -x["mb"]),
    "dup_groups": len(dup_groups),
    "dup_waste_mb": round(sum(g["waste"] for g in dup_groups) / 1048576, 1),
    "waste_by_top": sorted(waste_by_top.items(), key=lambda x: -x[1]),
    "top_dups": [{"size_kb": round(g["size"] / 1024, 1), "count": g["count"],
                  "waste_kb": round(g["waste"] / 1024, 1), "paths": g["paths"][:6]}
                 for g in dup_groups[:15]],
    "skill_files": len(skill_hits),
    "skill_sample": sorted(skill_hits)[:40],
    "by_suffix": sorted(({"ext": k or "(none)", "files": v[0], "mb": round(v[1] / 1048576, 1)}
                         for k, v in suffix_stats.items()), key=lambda x: -x["mb"])[:15],
}

out = ROOT / "_scan_report.json"
out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

print(f"扫描完成：{total_files} 文件 / {report['total_mb']} MB")
print(f"重复组 {report['dup_groups']}，可回收 {report['dup_waste_mb']} MB")
print("报告已写入 _scan_report.json")
print("\n体积 Top 目录：")
for d in report["top_dirs"][:10]:
    print(f"  {d['name']:<28} {d['mb']:>8.1f} MB  {d['files']:>6} files")
