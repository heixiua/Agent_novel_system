# -*- coding: utf-8 -*-
"""按「叙事单元」重新分段：把碎段重组成块（不改一个字）。

## 真根因（2026-11-27 实测）
我们的对白段 72 个、平均 18 字；马良 20 个、平均 58 字。
**台词被切成独立段落**，导致叙述段被切断、永远长不起来（段长中位 18），
四拍（看见/不对劲/推出去/落到我）物理上装不下。

## 重组规则（照马良的段落形态）
1. **台词段 + 紧随的描写段** → 合并（台词+动作+神态是一个叙事单元）
   例：`"你认得快。"县令说。` + `他把名录的边角捻了一下。` → 合一段
2. **相邻叙述段**（同场景，中间没对白）→ 合并
3. **纯动作/短描写段** 并入前一段或后一段
4. 硬上限：单段 ≤ max_len 汉字；超了就断
5. 换场信号（时间/地点词：次日/天亮/堂外/屋里/后来）→ 强制断段

用法：
  python resegment.py --file x.md --max 110 --write
"""
from __future__ import annotations
import argparse, pathlib, re

HAN = re.compile(r"[\u4e00-\u9fff]")
END = "。！？…”』」"
# 换场信号：这些词开头的段要独立，不要并到前面
SCENE = re.compile(r"^(次日|翌日|天亮|天黑|夜里|当晚|第二天|后来|半晌|片刻后|"
                   r"堂外|堂上|屋里|院内|廊下|门外|街上|回到|走出|进了)")


def han(s): return len(HAN.findall(s))


def is_dialog(p): return "“" in p or "”" in p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--max", type=int, default=110)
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

    for i, para in enumerate(paras):
        h = han(para)
        dlg = is_dialog(para)

        # 换场信号 → 先断
        if SCENE.match(para):
            flush()
            buf = para
            continue

        # 超长段独立
        if h > a.max:
            flush()
            out.append(para)
            continue

        if not buf:
            buf = para
            continue

        # 尝试并入
        merged = han(buf) + h
        if merged <= a.max:
            sep = "" if buf.rstrip()[-1:] in END else "。"
            # 对白段之间用换行更自然？—— 但这里是同段内，用句号连接
            buf = buf.rstrip() + sep + para
            continue

        flush()
        buf = para

    flush()

    new = "\n\n".join(out)
    print(f"原：{len(paras)} 段 / {han(text)} 汉字")
    print(f"新：{len(out)} 段 / {han(new)} 汉字")
    narr = [x for x in out if han(x) >= 25 and "“" not in x]
    dlg = [x for x in out if is_dialog(x)]
    if narr:
        lens = sorted(han(x) for x in narr)
        print(f"叙述段 {len(narr)}｜段长中位 {lens[len(lens)//2]}")
    if dlg:
        print(f"对白段 {len(dlg)}｜平均 {sum(han(x) for x in dlg)/len(dlg):.0f} 字")
    print(f"总段数 {len(out)}（神作 24~63）")

    if a.write:
        dest = pathlib.Path(a.out) if a.out else p.with_name(p.stem + "_reseg.md")
        dest.write_text(new, encoding="utf-8", newline="\n")
        print(f"已写 {dest}")


if __name__ == "__main__":
    main()
