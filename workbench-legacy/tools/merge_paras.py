# -*- coding: utf-8 -*-
"""段块合并：把碎段合成叙述块（不改文字，只重排段落边界）。

## 为什么

2026-11-27 实测发现真根因：我们第1章 32 个叙述段、段长中位 18 字；
对标《冒姓琅琊》只 10~25 个叙述段、段长中位 35~61 字。
**每段只有 18 字，四拍（看见/不对劲/推出去/落到我）根本放不下。**

所以正确做法不是"加字数"，而是**把碎段合并成块**。

## 合并规则

1. 相邻的"叙述段"（无引号、字数≥8）若合并后 ≤max_len，则合并
2. 遇到对白段（含引号）就断开——对白前后是天然的段落边界
3. 段与段之间用「。」「；」连接的，直接拼接；若前段无句末标点，补「。」
4. 不修改任何文字内容

用法：
  python merge_paras.py --file x.md --max 90 --dry
  python merge_paras.py --file x.md --max 90 --write
"""
from __future__ import annotations
import argparse, pathlib, re, sys

HAN = re.compile(r"[\u4e00-\u9fff]")
END = "。！？…”』」"


def han(s): return len(HAN.findall(s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--max", type=int, default=90, help="合并后单段最大汉字数")
    ap.add_argument("--min-para", type=int, default=8, help="小于这个字数的段视为碎段，优先并掉")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()

    p = pathlib.Path(a.file)
    text = p.read_text(encoding="utf-8")
    paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]

    out = []
    buf = ""

    def flush():
        nonlocal buf
        if buf.strip():
            out.append(buf.strip())
        buf = ""

    for para in paras:
        is_dialog = "“" in para or "”" in para
        h = han(para)

        # 对白段：独立成段，前后都断开
        if is_dialog:
            flush()
            out.append(para)
            continue

        # 超长段：独立
        if h > a.max:
            flush()
            out.append(para)
            continue

        # 尝试并入 buf
        if buf:
            joined = han(buf) + h
            # 前段没句末标点就补一个
            sep = "" if buf.rstrip()[-1:] in END else "。"
            if joined <= a.max:
                buf = buf.rstrip() + sep + para
                continue
            flush()
        buf = para

    flush()

    new = "\n\n".join(out)
    print(f"原：{len(paras)} 段 / {han(text)} 汉字")
    print(f"新：{len(out)} 段 / {han(new)} 汉字")
    narr = [x for x in out if han(x) >= 25 and "“" not in x]
    if narr:
        lens = sorted(han(x) for x in narr)
        print(f"叙述段 {len(narr)} 个，段长中位 {lens[len(lens)//2]}")

    if a.write:
        dest = pathlib.Path(a.out) if a.out else p.with_name(p.stem + "_merged.md")
        dest.write_text(new, encoding="utf-8", newline="\n")
        print(f"已写 {dest}")


if __name__ == "__main__":
    main()
