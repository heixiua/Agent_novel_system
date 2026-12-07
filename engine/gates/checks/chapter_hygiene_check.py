#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第九查：章节卫生（标点 / 粘贴叠字 / 章内逐字重复 / 反义提示）

为什么要这一查（2026-11-17 总控立）：
  第3章两户女人「三两三钱，一户一份，我这一份是一两一钱」共 21 个汉字逐字相同，
  八查全绿、expand_dup 也报 P1:0——因为 expand_dup 只认**跨章**、门槛 ≥15 汉字、且要求连续无标点。
  同章内部的逐字重复、句内的粘贴事故、ASCII 引号、引号不成对，一直靠人眼，人眼还漏过。

判什么（全机械，不猜语义）：
  1) 引号/括号配对：“ ” 「」 （） 三对各自必须成对
  2) 正文出现 ASCII 引号/单引号（中文正文只许“ ”）
  3) 粘贴事故：同一句里**相邻**重复 2~3 汉字，且重复单位不是数量叠词（「一张一张」「一股一股」放行）→ P1
  4) 句内非相邻重复 ≥4 汉字 → **只报 P2**（刻意的复读很多，如「我扛得动，我扛得动」）
  5) 章内**段与段**之间 ≥10 汉字逐字相同（标点剥掉再比）→ P1；两处都是引语时点明「可能是同一张嘴」
  6) 干/湿 同章共现 → P2（同一物前后反了的常见来源）

只报 P1/P2，不阻塞 gate。
"""
import argparse
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


HERE = Path(__file__).resolve().parent
SYS_ROOT = HERE.parents[2]   # checks/ → gates/ → 01_引擎/ → novel_engine
BOOKS = PATHS.library

HAN = re.compile(r"[\u4e00-\u9fff]")
NUMERALS = "〇零一二三四五六七八九十百千万两半"
PUNCT_STRIP = re.compile(r"[，。、；：？！“”‘’（）「」…—\s　]")


def _resolve(book: str, n: int):
    # 2026-11-26 C37 收口：先走统一取稿入口（章目录 chapters/第NN章/第NN章.md 也能看见）
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
        from chapter_locator import locate as _locate
        _hit = _locate(book, int(n))
        if _hit is not None:
            return _hit
    except Exception:  # noqa: BLE001
        pass
    bd = BOOKS / book
    for c in (
        bd / "chapters" / f"第{n:02d}章.md",
        bd / "chapters" / "定稿归档" / f"第{n:02d}章.md",
        bd / "chapters" / "定稿归档" / f"第{n:02d}章_最终定稿.md",
        bd / "chapters" / f"第{n}章.md",
    ):
        if c.exists():
            return c
    return None


def body_text(raw: str) -> str:
    out = []
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("#") or "写作元信息" in s or s.startswith("date_in_story"):
            continue
        out.append(line)
    return "\n".join(out)


def han_only(s: str) -> str:
    return PUNCT_STRIP.sub("", s)


def check(book: str, chapters):
    total_p1 = total_p2 = 0
    for n in chapters:
        f = _resolve(book, n)
        if not f:
            print(f"[错误] 第{n}章正文找不到", file=sys.stderr)
            return 2
        raw = f.read_text(encoding="utf-8")
        t = body_text(raw)
        p1, p2 = [], []

        # 1 配对
        for a, b, name in (("“", "”", "中文双引号"), ("「", "」", "直角引号"), ("（", "）", "全角括号")):
            ca, cb = t.count(a), t.count(b)
            if ca != cb:
                p1.append(f"{name}不成对：{a}×{ca} / {b}×{cb}")
        # 2 ASCII
        for ch, name in (('"', "ASCII 双引号"), ("'", "ASCII 单引号")):
            if t.count(ch):
                p1.append(f"正文有 {name} {t.count(ch)} 处（中文正文只许用“ ”）")

        # 2.5 上帝视角预告（明令禁句：把牌直接摊给读者，廉价，降档）
        for m in re.finditer(r"(?:他|她|它|众人|所有人|没人|谁也)不知道的是", t):
            p1.append(f"上帝视角预告「{m.group(0)}」——改成人物的动作或物件暗示，别让叙述者预告")
        if "殊不知" in t:
            p1.append("叙述者「殊不知」——上帝视角，删")

        # 3 相邻粘贴（排除数量叠词）
        for m in re.finditer(r"[^\n。！？]*", t):
            s = m.group(0)
            for unit_len in (3, 2):
                for i in range(len(s) - 2 * unit_len + 1):
                    u = s[i:i + unit_len]
                    if not all(HAN.match(c) for c in u):
                        continue
                    if s[i + unit_len:i + 2 * unit_len] == u and u[0] not in NUMERALS:
                        p1.append(f"相邻粘贴「{u}{u}」：{s[max(0,i-10):i+2*unit_len+8]}")

        # 4 句内非相邻重复（P2）
        for m in re.finditer(r"[^\n。！？]*", t):
            s = m.group(0)
            for i in range(len(s) - 4):
                frag = s[i:i + 4]
                if not all(HAN.match(c) for c in frag):
                    continue
                pos = [x.start() for x in re.finditer(re.escape(frag), s)]
                if len(pos) >= 2 and pos[0] != i + 4 and abs(pos[1] - pos[0]) > 4:
                    p2.append(f"句内「{frag}」重复 {len(pos)} 次（刻意复读？）：{s[:36]}…")
                    break

        # 5 段间逐字重复（汉字归一化后 ≥10）
        paras = [p for p in t.split("\n") if p.strip()]
        norm = [(i, han_only(p)) for i, p in enumerate(paras)]
        seen = {}
        L = 10
        for idx, s in norm:
            hit = False
            for i in range(0, max(0, len(s) - L + 1)):
                frag = s[i:i + L]
                j = seen.get(frag)
                if j is not None and j != idx:
                    quoted = ("“" in paras[idx] and "“" in paras[j])
                    p1.append(f"段{j+1}↔段{idx+1} 逐字 {L} 汉字「{frag}」"
                              + ("（两处都是引语——**可能是两个人一张嘴**）" if quoted else ""))
                    hit = True
                    break
            # 本段所有 n-gram 登记（已报过的话照样登记，不影响后面段落）
            for i in range(0, max(0, len(s) - L + 1)):
                seen.setdefault(s[i:i + L], idx)
            if hit:
                continue

        # 6 干/湿
        if t.count("干") and t.count("湿"):
            p2.append(f"干/湿同章共现（干×{t.count('干')} 湿×{t.count('湿')}）——是不是同一物前后反了")

        print(f"=== 章节卫生 · 第{n:02d}章 · {f.name} ===")
        for i in p1:
            print("  P1 " + i)
        for i in p2[:6]:
            print("  P2 " + i)
        if not p1 and not p2:
            print("  未发现问题")
        print(f"P1: {len(p1)}  P2: {len(p2)}　结论: {'可放行' if not p1 else '退回'}")
        print()
        total_p1 += len(p1)
        total_p2 += len(p2)

    print(f"合计 P1: {total_p1}  P2: {total_p2}　exit={0 if total_p1 == 0 else 1}")
    return 0 if total_p1 == 0 else 1


def main():
    ap = argparse.ArgumentParser(description="第九查：章节卫生")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append")
    ap.add_argument("--file")
    args = ap.parse_args()
    if args.file:
        p = Path(args.file)
        if not p.is_absolute():
            p = BOOKS / args.book / "chapters" / args.file
        t = body_text(p.read_text(encoding="utf-8"))
        bad = 0
        for a, b, name in (("“", "”", "中文双引号"), ("「", "」", "直角引号"), ("（", "）", "全角括号")):
            if t.count(a) != t.count(b):
                bad += 1
                print(f"  P1 {name}不成对：{a}×{t.count(a)} / {b}×{t.count(b)}")
        for ch, name in (('"', "ASCII 双引号"), ("'", "ASCII 单引号")):
            if t.count(ch):
                bad += 1
                print(f"  P1 正文有 {name} {t.count(ch)} 处")
        print(f"P1: {bad}　（--file 模式只判标点项）")
        return 0 if bad == 0 else 1
    return check(args.book, args.chapter or [1])


if __name__ == "__main__":
    sys.exit(main())
