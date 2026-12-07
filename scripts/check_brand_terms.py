#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""构建品牌门禁：扫"对方品牌词"残留。

用法：
    python scripts/check_brand_terms.py --mode source --root .
    python scripts/check_brand_terms.py --mode dist --dist _poc_exe/dist81

口径（见 docs/reviews/布局去马良化_补充卡_去品牌留痕_20261207.md 第 2 节）：
- 只用标准库，无第三方依赖。
- 目标词在脚本里用 unicode 转义写，避免脚本自身成为留痕。
- 任一命中：打印 `path:line: text`，写 JSON 证据，exit 1；0 命中 exit 0。
- 证据固定落 _archive/e2e_20261207/_e2e_ui81_20261207/brand_cleanup/。
"""

import argparse
import io
import json
import os
import sys
import time

TARGET = "\u9a6c\u826f"          # 品牌词
ALT_TARGETS = ["\u5efa\u5eb7\u751f\u6b7b\u7c3f"]  # 作品名

SOURCE_ROOTS = ["frontend/src", "backend", "engine"]
SOURCE_EXTS = {
    ".py", ".ts", ".tsx", ".css", ".md", ".txt",
    ".yaml", ".yml", ".html", ".json",
}
SKIP_DIRS = {
    "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".mypy_cache", ".pytest_cache", ".git",
}

DEFAULT_DIST = os.path.join("_poc_exe", "dist81")
DEFAULT_SETUP = os.path.join("_poc_exe", "MoAn-Setup-0.1.0.exe")
EVID_DIR = os.path.join(
    "_archive", "e2e_20261207", "_e2e_ui81_20261207", "brand_cleanup"
)

BINARY_EXTS = {".exe", ".pyd", ".dll", ".pyz", ".so", ".pdb", ".toc"}


def _line_of(text, index):
    return text.count("\n", 0, index) + 1


def _scan_bytes(data, path, rel):
    """返回命中列表 [(rel, line, snippet)]。同时按 UTF-8 / UTF-16LE 解码找字节。"""
    hits = []
    for term in [TARGET] + ALT_TARGETS:
        for enc in ("utf-8", "utf-16-le"):
            try:
                needle = term.encode(enc)
            except Exception:
                continue
            start = 0
            while True:
                idx = data.find(needle, start)
                if idx < 0:
                    break
                try:
                    text = data.decode(enc, "replace")
                    line = _line_of(text, idx) if enc == "utf-8" else 0
                    snippet = text[max(0, idx - 40): idx + 40].replace("\n", " ")
                except Exception:
                    line, snippet = 0, ""
                hits.append((rel, line, "%s (%s)" % (term, enc), snippet))
                start = idx + len(needle)
    return hits

def scan_text_file(path, rel, terms):
    hits = []
    try:
        with io.open(path, "rb") as f:
            data = f.read()
    except Exception as exc:  # 打不开就报出来，不静默跳过
        return [("(unreadable)", 0, "", str(exc))]
    for enc in ("utf-8-sig", "utf-8", "utf-16-le", "gbk"):
        try:
            text = data.decode(enc)
            break
        except Exception:
            text = None
    if text is None:
        return _scan_bytes(data, path, rel)
    for term in terms:
        start = 0
        while True:
            idx = text.find(term, start)
            if idx < 0:
                break
            line = _line_of(text, idx)
            line_text = text.splitlines()[line - 1] if text.splitlines() else ""
            hits.append((rel, line, term, line_text.strip()[:160]))
            start = idx + len(term)
    return hits


def scan_source(root):
    terms = [TARGET] + ALT_TARGETS
    hits, scanned = [], 0
    for sub in SOURCE_ROOTS:
        base = os.path.join(root, sub)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext not in SOURCE_EXTS:
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root).replace("\\", "/")
                scanned += 1
                hits.extend(scan_text_file(full, rel, terms))
    return hits, scanned


def scan_dist(dist_dir, setup_exe):
    terms = [TARGET] + ALT_TARGETS
    hits, scanned, files = [], 0, 0
    if not os.path.isdir(dist_dir):
        return [("(missing)", 0, "", "dist 目录不存在：%s" % dist_dir)], 0
    for dirpath, dirnames, filenames in os.walk(dist_dir):
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, os.path.dirname(dist_dir)).replace("\\", "/")
            files += 1
            ext = os.path.splitext(fn)[1].lower()
            if ext in BINARY_EXTS:
                try:
                    with io.open(full, "rb") as f:
                        data = f.read()
                except Exception as exc:
                    hits.append((rel, 0, "", str(exc)))
                    continue
                hits.extend(_scan_bytes(data, full, rel))
            else:
                scanned += 1
                hits.extend(scan_text_file(full, rel, terms))
    if setup_exe and os.path.isfile(setup_exe):
        try:
            with io.open(setup_exe, "rb") as f:
                data = f.read()
            rel = os.path.basename(setup_exe)
            files += 1
            hits.extend(_scan_bytes(data, setup_exe, rel))
        except Exception as exc:
            hits.append((os.path.basename(setup_exe), 0, "", str(exc)))
    elif setup_exe:
        hits.append((os.path.basename(setup_exe), 0, "", "安装包不存在（跳过安装包扫描）"))
    return hits, files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["source", "dist"], required=True)
    ap.add_argument("--root", default=".")
    ap.add_argument("--dist", default=DEFAULT_DIST)
    ap.add_argument("--setup", default=DEFAULT_SETUP)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if args.mode == "source":
        hits, scanned = scan_source(args.root)
        scope = {"roots": SOURCE_ROOTS, "files_scanned": scanned}
        evid = "brand_scan_source.json"
    else:
        hits, scanned = scan_dist(args.dist, args.setup)
        scope = {"dist": args.dist, "setup": args.setup, "files": scanned}
        evid = "brand_scan_dist.json"

    hit_files = sorted({h[0] for h in hits})
    for rel, line, term, snippet in hits:
        print("%s:%s: %s %s" % (rel, line, term, snippet))

    payload = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "mode": args.mode,
        "scope": scope,
        "hits": len(hits),
        "files": len(hit_files),
        "hit_files": hit_files,
        "details": [
            {"path": r, "line": ln, "term": t, "text": s} for r, ln, t, s in hits
        ],
    }
    os.makedirs(EVID_DIR, exist_ok=True)
    out = os.path.join(EVID_DIR, evid)
    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    if not args.quiet:
        print("hits=%d files=%d -> %s" % (len(hits), len(hit_files), out.replace("\\", "/")))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
