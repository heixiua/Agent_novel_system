#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第十查：账目地图（换算 / 同句两种写法是否等值 / 孤立数 / 口径词）

为什么要有这一查（2026-11-17 总控立，起因是一次真 P0）：
  第2章把「半份 1650」写成「半份不算还，只算欠」，后面押 1800、差 1500 却全按 3300 算，
  1650 一次没进减法。八查全绿、质检第一轮还判过「四个数当场算得平」——
  因为它只核了每一条等式各自成立，没核它们是不是在**同一条账**上。

判什么：
  P1（真机械错，只有这一条）：同一句里既写了「X两Y钱」又写了「N文」，两者换算后不等
     例：「三两三钱，三千文」→ 3300 ≠ 3000。这才是工具能拍死的错。
  P2（交人判）：
    ① 孤立数：整章只出现 1 次、且不参与任何 A+B=C 的金额——"这数挂空了吗"
    ② 口径词：rules.json `账目.口径词` 里的词，逐处列出上下 24 字，并标出定义数在不在场
    ③ 加法关系：列出本章所有能成立的 a+b=c（含三个同值相加），供人对着账看

**本查不判「账不通」**——账通不通要看是不是同一条账，机器判不了，那是质检的活。
工具只负责把数摆到桌面上，让「挂空」没法藏在满屏绿字里。

读 rules.json 的 `账目` 键（由调研维护）：
    "账目": {"口径词": ["半份", "押名"], "定义": {"半份": 1650}}
"""
import argparse
import json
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

CN = {"〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
      "六": 6, "七": 7, "八": 8, "九": 9}
UNIT = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn2int(s: str):
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, section, num = 0, 0, 0
    for ch in s:
        if ch in CN:
            num = CN[ch] if not num or num >= 10 else num * 10 + CN[ch]
        elif ch in UNIT:
            u = UNIT[ch]
            if u == 10000:
                total += (section + num) * u
                section, num = 0, 0
            else:
                section += (num or 1) * u
                num = 0
        else:
            return None
    total += section + num
    return total or None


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


MONEY = re.compile(r"([〇零一二三四五六七八九十百千万]+)两([〇零一二三四五六七八九])?钱?")
# 两/钱/分 三级写法：一两六钱五＝1650（钱后紧跟个位＝分；只在这个三者齐全的形态才按分计）
MONEY3 = re.compile(r"([〇零一二三四五六七八九十百千万]+)两([〇零一二三四五六七八九])钱([〇零一二三四五六七八九])")
WEN = re.compile(r"([0-9]+|[〇零一二三四五六七八九十百千万]+)文")


def check(book: str, chapters):
    bd = BOOKS / book
    rules_p = bd / "canon" / "rules.json"
    rules = json.loads(rules_p.read_text(encoding="utf-8")) if rules_p.exists() else {}
    ledger = rules.get("账目") or {}

    total_p1 = total_p2 = 0
    for n in chapters:
        f = _resolve(book, n)
        if not f:
            print(f"[错误] 第{n}章正文找不到", file=sys.stderr)
            return 2
        t = body_text(f.read_text(encoding="utf-8"))
        p1, p2 = [], []
        all_amts = []          # (原文, 文值)

        print(f"=== 账目地图 · 第{n:02d}章 · {f.name} ===")

        # P1：同句两种写法不等值
        for sent in re.split(r"[。！？\n]", t):
            # 先抽「两钱分」三级写法，并把占位抹掉，避免被「两钱」二级再算一次
            s3 = sent
            l3 = []
            for m in MONEY3.finditer(sent):
                v = cn2int(m.group(1)) * 1000 + (cn2int(m.group(2) or "") or 0) * 100 + (cn2int(m.group(3) or "") or 0) * 10
                l3.append((m.group(0), v))
                s3 = s3.replace(m.group(0), "〇" * len(m.group(0)))
            liang = [(m.group(0), cn2int(m.group(1)) * 1000 + (cn2int(m.group(2)) or 0) * 100)
                     for m in MONEY.finditer(s3) if cn2int(m.group(1))]
            liang = l3 + liang
            wens = [(m.group(0), cn2int(m.group(1))) for m in WEN.finditer(sent) if cn2int(m.group(1))]
            all_amts.extend(liang + wens)
            if liang and wens:
                # 成语/固定说法：不是算式（「一两一钱，一文不少」「一文不多」「分文不差」）
                if re.search(r"(一文|分文|一分)(不少|不多|不差|不缺|不止)", sent):
                    continue
                # 句中有折算/剩余类动词时，两种写法本来就不该等值（「折回去，只剩五百五十」）
                if re.search(r"(折|扣|减|剩|抵|换|一半|半份|只认|只算|顶)", sent):
                    continue
                lv = {v for _, v in liang}
                wv = {v for _, v in wens}
                if lv != wv:
                    p1.append(f"同句两种写法不等值：{'/'.join(x for x, _ in liang)}={lv} vs "
                              f"{'/'.join(x for x, _ in wens)}={wv}｜{sent[:40]}")

        # 金额清单
        vals = {}
        for raw, v in all_amts:
            vals.setdefault(v, set()).add(raw)
        if vals:
            print("  金额：" + "  ".join(f"{v}({('/'.join(sorted(vals[v])))[:14]})" for v in sorted(vals)))
        else:
            print("  本章没有金额")

        # 加法关系
        vlist = sorted(vals)
        rels, rel_nums = [], []
        for c in vlist:
            for a in vlist:
                for b in vlist:
                    if a <= b and a + b == c and (a == b or a != c):
                        rels.append(f"{a}+{b}={c}")
                        rel_nums.append((a, b, c))
        for c in vlist:
            for a in vlist:
                if a * 3 == c:
                    rels.append(f"{a}×3={c}")
                    rel_nums.append((a, a, c))
        print("  关系：" + ("；".join(sorted(set(rels))[:6]) if rels else "（本章没有可成立的加法关系）"))

        # 孤立数（P2）
        for v in vlist:
            cnt = sum(1 for _, x in all_amts if x == v)
            inrel = any(v in tup for tup in rel_nums)
            if cnt == 1 and not inrel:
                p2.append(f"{v}文（{('/'.join(sorted(vals[v])))[:10]}）整章只出现 1 次、不参与任何加法关系——挂空了吗？")

        # 口径词
        for w in (ledger.get("口径词") or []):
            occ = [m.start() for m in re.finditer(w, t)]
            if not occ:
                continue
            want = (ledger.get("定义") or {}).get(w)
            miss = []
            for s in occ:
                win = t[max(0, s - 24):s + 24].replace("\n", "/")
                if want and str(want) not in win and str(want)[:-1] not in win:
                    miss.append(win)
            if want and miss:
                p2.append(f"「{w}」{len(occ)} 处，{len(miss)} 处上下文没有定义数 {want}：{miss[0]}")
            else:
                print(f"  「{w}」{len(occ)} 处" + (f"，均与定义数 {want} 同段" if want else ""))

        for i in p1:
            print("  P1 " + i)
        for i in p2[:8]:
            print("  P2 " + i)
        print(f"P1: {len(p1)}  P2: {len(p2)}　结论: {'可放行' if not p1 else '退回'}")
        print()
        total_p1 += len(p1)
        total_p2 += len(p2)

    print(f"合计 P1: {total_p1}  P2: {total_p2}　exit={0 if total_p1 == 0 else 1}")
    print("（本查不判「账通不通」——账通不通要看是不是同一条账，机器判不了，那是质检的活）")
    return 0 if total_p1 == 0 else 1


def main():
    ap = argparse.ArgumentParser(description="第十查：账目地图")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append")
    args = ap.parse_args()
    return check(args.book, args.chapter or [1])


if __name__ == "__main__":
    sys.exit(main())
