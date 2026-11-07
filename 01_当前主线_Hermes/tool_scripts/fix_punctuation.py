# -*- coding: utf-8 -*-
"""
fix_punctuation.py — 标点自动修复（2026-11）

只修**能确定对错**的：
  直角引号 「」  → 中文弯引号 “”
  Markdown ***   → 空行分场（保留分场语义）
  Markdown 斜体 *text* → 去掉星号（保留内容）
  方括号/波浪号（正文里的） → 对应中文标点

不修的：
  破折号 —— 需要逐处判断用法（awesome-novel-agent 的判定法：
  删掉后意思变模糊的保留，间注式冗余的才改），这活儿交给人/审稿模型。

用法：
    python fix_punctuation.py --chapter 2          # 只看 diff
    python fix_punctuation.py --chapter 2 --apply  # 真改
    python fix_punctuation.py --all --apply
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
import safe_io


def fix_text(text: str) -> tuple[str, list[str]]:
    """返回 (修好的文本, 修改摘要)。"""
    changes = []
    orig = text

    # 1. 直角引号 → 中文弯引号（成对替换，避免开闭错乱）
    n_open = text.count("「")
    n_close = text.count("」")
    if n_open or n_close:
        # 按出现顺序交替配对：开→“，闭→”
        out, toggle = [], True
        for ch in text:
            if ch == "「":
                out.append("“"); toggle = False
            elif ch == "」":
                out.append("”"); toggle = True
            else:
                out.append(ch)
        text = "".join(out)
        changes.append(f"直角引号「」→“” （{n_open + n_close} 处）")

    # 2. Markdown 分隔符 *** → 空行（保留分场）
    if "***" in text:
        cnt = text.count("***")
        text = re.sub(r"\n?\s*\*\*\*\s*\n", "\n\n", text)
        changes.append(f"Markdown 分隔符 *** → 空行分场（{cnt} 处）")

    # 3. Markdown 斜体 *text* → text
    ital = re.findall(r"(?<!\*)\*([^*\n]{1,60})\*(?!\*)", text)
    if ital:
        text = re.sub(r"(?<!\*)\*([^*\n]{1,60})\*(?!\*)", r"\1", text)
        changes.append(f"Markdown 斜体 *…* → 去掉星号（{len(ital)} 处）")

    # 4. Markdown 加粗 **text** → text
    bold = re.findall(r"\*\*([^*\n]{1,60})\*\*", text)
    if bold:
        text = re.sub(r"\*\*([^*\n]{1,60})\*\*", r"\1", text)
        changes.append(f"Markdown 加粗 **…** → 去掉星号（{len(bold)} 处）")

    # 5. 英文三点省略号 ... → ……
    if "..." in text:
        cnt = text.count("...")
        text = text.replace("...", "……")
        changes.append(f"三点省略号 ... → ……（{cnt} 处）")

    # 6. 正文里的波浪号 ~ / ～ → 逗号（仅当被中文包围）
    wave = re.findall(r"[\u4e00-\u9fff]\s*[~～]\s*[\u4e00-\u9fff]", text)
    if wave:
        text = re.sub(r"([\u4e00-\u9fff])\s*[~～]\s*([\u4e00-\u9fff])", r"\1，\2", text)
        changes.append(f"波浪号 ~ → 逗号（{len(wave)} 处）")

    # 7. 连续感叹/问号 → 单个（!!! → ！）
    stack = re.findall(r"[!！]{2,}|[?？]{2,}", text)
    if stack:
        text = re.sub(r"[!！]{2,}", "！", text)
        text = re.sub(r"[?？]{2,}", "？", text)
        changes.append(f"连续感叹/问号 → 单个（{len(stack)} 处）")

    return text, changes


def fix_file(path: Path, apply: bool = False) -> dict:
    """修一个文件。返回结果摘要。"""
    path = Path(path)
    raw = path.read_text(encoding="utf-8")

    # 只改正文，末尾的 ```json 元数据块原样保留
    if "```json" in raw:
        body, meta = raw.split("```json", 1)
        meta = "```json" + meta
    else:
        body, meta = raw, ""

    fixed, changes = fix_text(body)
    if not changes:
        return {"file": str(path), "changed": False, "changes": []}

    if apply:
        safe_io.write_text_atomic(path, fixed.rstrip() + "\n" + meta,
                                  mark_complete=False)

    return {
        "file": str(path),
        "name": path.name,
        "changed": True,
        "changes": changes,
        "applied": apply,
    }


def collect_for_chapter(chapter: int, book: str | None = None):
    """找出该章对应的文件（定稿优先）。"""
    import book_context as bc2
    name = book or bc2.active_book()
    cands = [
        bc2.archive_dir(name) / f"第{chapter:02d}章_最终定稿.md",
        bc2.chapters_dir(name) / f"第{chapter:02d}章.md",
    ]
    return next((p for p in cands if p.exists()), None)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="标点自动修复")
    ap.add_argument("--chapter", "-c", type=int, help="章节号")
    ap.add_argument("--all", action="store_true", help="全部章节")
    ap.add_argument("--apply", action="store_true", help="真改（默认只看）")
    ap.add_argument("--book", default=None)
    args = ap.parse_args()

    name = args.book or bc.active_book()
    targets = []
    if args.all:
        for d in (bc.archive_dir(name), bc.chapters_dir(name)):
            if d.is_dir():
                targets += sorted(d.glob("第*.md"))
    elif args.chapter:
        p = collect_for_chapter(args.chapter, name)
        if p:
            targets = [p]
    if not targets:
        print("没找到要检查的文件")
        return 1

    total = 0
    for p in targets:
        r = fix_file(p, apply=args.apply)
        if not r["changed"]:
            continue
        total += 1
        mark = "已修改" if r["applied"] else "待修改"
        print(f"《{name}》{r['name']} [{mark}]")
        for c in r["changes"]:
            print(f"    - {c}")

    print()
    if total == 0:
        print("✅ 没有可自动修复的标点问题")
    elif args.apply:
        print(f"✅ 已修复 {total} 个文件（改前无快照，请 git diff 检查）")
    else:
        print(f"发现 {total} 个文件可修。加 --apply 真改。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
