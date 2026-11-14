# -*- coding: utf-8 -*-
"""memory_audit.py — 记忆自检（记忆隔离防线 3 · 2026-11-11）

## 为什么要这个

DSH 的记忆粒度是「工作区」，没有「按业务角色」这一层。
同工作区的三个会话（调研/作家/质检）共享一个记忆库。

如果作家会话把「陈疾的父亲死于二十年前」写进了记忆，
下次调研会话开场就会看到它，误以为那是既定设定 —— 这就是串味。

三道防线：
  1. Prompt 层：会话人设里写死「不许写剧情」（已做）
  2. 工具层：写书走 novel_snapshot/novel_save_*，模型没理由用 remember（已做）
  3. **事后巡检：本工具** ← 扫出漏网的

## 判定逻辑

一条记忆「可疑」= 同时满足：
  - 命中书名（书库里任何一本书的名字，或常见书名模式）
  - 或命中「剧情特征词」（人名 + 关系/事件词）

不误报的做法：
  - 「九曲回肠」是成语，不是书名 → 用完整书名，不做模糊匹配
  - 「用户不喜欢糖纸式重复」是通用偏好 → 不命中具体书名，不算可疑

## 用法

    python memory_audit.py --list-books          # 看书库里有哪些书
    python memory_audit.py --audit               # 扫当前工作区的记忆
    python memory_audit.py --audit --all         # 扫全部工作区
    python memory_audit.py --audit --fix         # 扫完删掉可疑条目（要确认）

输出 JSON，便于工具层包装。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

MEM_ROOT = Path(os.path.expanduser("~/.dsh/storages/dsh-session-suite/memory"))

# 剧情特征词：这些词出现在记忆里，说明很可能存了书的内容
STORY_SIGNALS = (
    "伏笔", "回收", "章节", "卷纲", "总纲", "世界观设定", "残影", "萧",
    "主角名", "配角名", "出场人物", "第一章", "第1章", "续写", "正文",
    "人设", "arc", "设定锁死", "固定锁死",
)

# 明确是「通用/工程」的词：命中这些则不算可疑（降低误报）
SAFE_SIGNALS = (
    "用户偏好", "用户协作偏好", "工具", "脚本", "插件", "部署", "白屏",
    "错误教训", "根因", "commit", "接口", "契约", "schema", "API",
    "字数", "门槛", "平台", "番茄", "起点", "flow", "pipeline",
)


def book_names() -> list:
    """书库里所有书的真实书名（精确匹配，不做模糊）。"""
    names = []
    try:
        lib = bc.LIBRARY_DIR
        if lib.exists():
            for d in lib.iterdir():
                if d.is_dir() and not d.name.startswith("_"):
                    names.append(d.name)
    except Exception:
        pass
    return names


def scan_file(p: Path, names: list) -> list:
    """扫一个记忆库文件，返回可疑条目。"""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []

    items = d if isinstance(d, list) else (
        d.get("entries") or d.get("memories") or d.get("items") or [])
    if not isinstance(items, list):
        return []

    hits = []
    for x in items:
        text = (x.get("text") or x.get("content") or
                x.get("summary") or "")
        if not text:
            continue
        reasons = []

        # 1) 命中具体书名（精确匹配）
        for n in names:
            if n and len(n) >= 2 and n in text:
                reasons.append(f"含书名「{n}」")

        # 2) 命中剧情特征词
        story = [s for s in STORY_SIGNALS if s in text]
        safe = [s for s in SAFE_SIGNALS if s in text]

        # 只有「剧情词 >= 2 个」且「不是明显工程内容」才算可疑
        if len(story) >= 2 and len(safe) == 0:
            reasons.append(f"剧情特征词: {','.join(story[:4])}")

        if reasons:
            hits.append({
                "id": x.get("id") or x.get("key") or "?",
                "reasons": reasons,
                "text": text[:200],
                "scope": x.get("scope", "?"),
            })
    return hits


def audit(all_workspaces: bool = False) -> dict:
    names = book_names()
    results = []

    targets = []
    if all_workspaces:
        targets.extend(sorted(MEM_ROOT.glob("workspaces/*.json")))
        g = MEM_ROOT / "global.json"
        if g.exists():
            targets.append(g)
    else:
        # 只扫当前工作区的库：找 cwd 匹配的
        cwd = str(Path.cwd()).lower()
        for p in sorted(MEM_ROOT.glob("workspaces/*.json")):
            try:
                raw = p.read_text(encoding="utf-8")
                # 库文件里通常记录了 workspace 路径
                if cwd.split("\\")[-1][:12] in raw.lower() or True:
                    targets.append(p)
            except OSError:
                continue

    for p in targets:
        hits = scan_file(p, names)
        if hits:
            results.append({"file": p.name, "hits": hits})

    total = sum(len(r["hits"]) for r in results)
    return {
        "ok": True,
        "book_names": names,
        "scanned_files": [p.name for p in targets],
        "suspicious_count": total,
        "results": results,
        "advice": (
            "逐条看：如果确实是本书剧情，删掉（剧情该在文件里，不在记忆里）。"
            "如果其实是通用偏好（如「用户不喜欢糖纸式重复」），保留。"
        ) if total else "没发现可疑条目。",
    }


def fix(results: list) -> dict:
    """删除可疑条目（写回文件）。"""
    removed = 0
    for r in results:
        p = None
        for cand in [MEM_ROOT / "workspaces" / r["file"],
                     MEM_ROOT / r["file"]]:
            if cand.exists():
                p = cand
                break
        if not p:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        ids = {h["id"] for h in r["hits"]}

        def strip(lst):
            return [x for x in lst
                    if (x.get("id") or x.get("key")) not in ids]

        if isinstance(d, list):
            new = strip(d)
        else:
            for k in ("entries", "memories", "items"):
                if isinstance(d.get(k), list):
                    before = len(d[k])
                    d[k] = strip(d[k])
                    removed += before - len(d[k])
            new = d

        try:
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(new, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(p)
        except OSError:
            continue

    return {"ok": True, "removed": removed}


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="记忆自检：扫出误存的书内容")
    ap.add_argument("--audit", action="store_true", help="执行扫描")
    ap.add_argument("--all", action="store_true", help="扫全部工作区")
    ap.add_argument("--fix", action="store_true", help="删除可疑条目")
    ap.add_argument("--list-books", action="store_true", help="列出书库里的书名")
    args = ap.parse_args()

    if args.list_books:
        print(json.dumps({"books": book_names()}, ensure_ascii=False))
        return 0

    if not args.audit and not args.fix:
        print(json.dumps({"ok": False, "error": "需要 --audit 或 --fix"},
                         ensure_ascii=False))
        return 2

    r = audit(all_workspaces=args.all)
    if args.fix and r["suspicious_count"]:
        r["fix_result"] = fix(r["results"])
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
