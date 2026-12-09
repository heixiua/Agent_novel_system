#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从 epub 提取正文纯文本 → 02_研究资料/蒸馏语料/<书名>.txt（供 writing-dna 蒸馏）。

只解 epub 内 html/xhtml，按文档顺序拼，去标签、去实体、去空行。不删原文。
用法： python epub_extract.py
"""
from __future__ import annotations

import html
import re
import sys
import zipfile
from pathlib import Path
from paths import PATHS  # 2026-11-30 目录治理：路径统一出口

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SRC = PATHS.corpus  # 2026-11-30 目录治理：统一从 paths 取
OUT = PATHS.distill_corpus  # 2026-11-30 目录治理
BOOKS = {"冒姓琅琊.epub": "冒姓琅琊", "那年那蝉那把剑.epub": "那年那蝉那把剑",
         "雪中悍刀行.epub": "雪中悍刀行", "剑来.epub": "剑来",
         "绍宋.epub": "绍宋",
         "修真聊天群.epub": "修真聊天群",
         "我在精神病院学斩神.epub": "我在精神病院学斩神"}   # ★ 2026-12-08 补系统流对标两本


def clean(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", raw)
    raw = re.sub(r"(?s)<!--.*?-->", "", raw)
    raw = re.sub(r"<[^>]+>", "\n", raw)
    raw = html.unescape(raw)
    lines = [l.strip() for l in raw.splitlines()]
    return "\n".join(l for l in lines if l)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    only = ""
    if "--only" in sys.argv:   # 只解一本，避免每次重解 5 本、冲掉已产出的 txt
        only = sys.argv[sys.argv.index("--only") + 1]
    for fn, name in BOOKS.items():
        if only and name != only:
            continue
        p = SRC / fn
        if not p.is_file():
            print(f"缺 {fn}")
            continue
        with zipfile.ZipFile(p) as z:
            htmls = sorted(n for n in z.namelist() if n.lower().endswith((".html", ".xhtml", ".htm")))
            parts = [clean(z.read(n).decode("utf-8", "replace")) for n in htmls]
        text = "\n\n".join(t for t in parts if t)
        dst = OUT / f"{name}.txt"
        dst.write_text(text, encoding="utf-8")
        print(f"{name}: {len(htmls)}章 → {len(text)}字 → {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
