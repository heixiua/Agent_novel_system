# -*- coding: utf-8 -*-
"""界面/接口的文件名契约检查。

2026-11-11 事故：面板显示「卷纲未存」，实际 6 个卷纲文件全在。
根因不是没写，是 novel_api 的 action_outline_state / action_read_outline
还在用单卷时代的旧文件名 `卷一_卷纲_前10章.md`，而多卷改造后写的是
`卷纲_第{N}卷.md` —— 旧名永远不存在，hasVolume 恒 false。

教训：这类"读端还在用旧命名"的 bug 不会报错，只会静默显示错状态。
所以需要一个静态检查：源码里出现的每个**写死的文件名**，
必须要么真实存在、要么有明确的新命名兜底。

用法：python check_file_contract.py [--book 书名]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "01_代码/tool_scripts"
PLUGIN = ROOT / "01_代码/Agent_Novel"

# 已知的旧命名 → 新命名（出现旧名必须有新名兜底，否则就是漏改）
LEGACY = {
    "卷一_卷纲_前10章.md": "卷纲_第{N}卷.md",
}

SCAN = list(TOOLS.glob("*.py")) + list(PLUGIN.rglob("*.js"))


def strip_comments(src: str) -> str:
    """去掉注释，但保留换行，否则报出的行号会错位。"""
    def _blank(m: re.Match) -> str:
        return "\n" * m.group(0).count("\n")

    src = re.sub(r"/\*.*?\*/", _blank, src, flags=re.S)
    src = re.sub(r'"""[\s\S]*?"""', _blank, src)
    src = re.sub(r"'''[\s\S]*?'''", _blank, src)
    src = re.sub(r"//[^\n]*", "", src)
    src = re.sub(r"(?m)^\s*#.*$", "", src)
    return src


def is_guarded(lines: list[str], idx: int) -> bool:
    """这一行是否处在「旧名兼容兜底」分支里（前后 3 行内有新命名）。

    旧名不是一律禁止：老书确实还叫那个名字，读端保留回退是对的。
    真正要抓的是**只有旧名、没有新名**的位置。
    """
    lo = max(0, idx - 3)
    hi = min(len(lines), idx + 4)
    window = "\n".join(lines[lo:hi])
    return ("卷纲_第" in window) or ("volume_outline_path" in window) \
        or ("卷纲_第*卷" in window) or ("allv" in window) or ("glob" in window)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", default="别说谎，我在听")
    args = ap.parse_args()

    bad = []
    guarded = []
    for p in SCAN:
        try:
            src = strip_comments(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        lines = src.split("\n")
        for legacy in LEGACY:
            for m in re.finditer(re.escape(legacy), src):
                line = src[: m.start()].count("\n") + 1
                if is_guarded(lines, line - 1):
                    guarded.append((p.name, line, legacy))
                else:
                    bad.append((p.name, line, legacy))

    print("=== 旧文件名残留检查 ===")
    if bad:
        for f, ln, name in bad:
            print(f"  ❌ {f} L{ln}: {name}  → 应改用 {LEGACY[name]}")
        print("\n注意：这些位置若没有新命名的兜底分支，读端会永远读不到文件。")
    else:
        print("  ✅ 无可疑旧名（无新命名兜底的位置已清零）")
    if guarded:
        print(f"  ℹ️ {len(guarded)} 处旧名有新区名兜底（老书兼容，属正常）")

    # 真实数据校验：这本书的卷纲/卷弧是否齐全
    sys.path.insert(0, str(TOOLS))
    try:
        import book_context as bc
    except ImportError as e:
        print(f"\n  ⚠️ 无法导入 book_context: {e}")
        return 1 if bad else 0

    b = args.book
    d = bc.outline_dir(b)
    print(f"\n=== 《{b}》实际文件 ===")
    if not d.exists():
        print(f"  ❌ 目录不存在: {d}")
        return 1

    vols = sorted(d.glob("卷纲_第*卷.md"))
    arcs = bc.arc_paths(b)
    print(f"  卷纲: {len(vols)} 个")
    print(f"  卷弧: {len(arcs)} 个")
    print(f"  has_volume_outline(): {bc.has_volume_outline(b)}")

    meta = bc.book_meta(b) or {}
    vc = int(meta.get("volume_count") or 0)
    if vc:
        if len(vols) != vc:
            print(f"  ❌ 卷纲数 {len(vols)} ≠ book.json volume_count {vc}")
        else:
            print(f"  ✅ 卷纲数与 volume_count({vc}) 一致")
        if len(arcs) != vc:
            print(f"  ❌ 卷弧数 {len(arcs)} ≠ book.json volume_count {vc}")
        else:
            print(f"  ✅ 卷弧数与 volume_count({vc}) 一致")

    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
