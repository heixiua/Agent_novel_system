#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""空间与轨迹检查（第十一查 · 借鉴豆包 space_check，适配本书并补真R3）

起因：第1-3章「吴掌柜同时受审又挡人」「廊下候审 vs 牢里算账」，
九查+地点索引都没抓——索引只登记地名，不查「人这一刻该在哪」。

只报能证明的，不判剧情：
  R1 同段出现两个大地点、无移动词 → P2
  R2 相邻段大地点跳变、无移动词 → P2
  R3 羁押状态跨章断裂（如廊下→牢里无收监过渡）→ P1  ← 豆包版没实现，本版补上
纪律：引号里的话不算在场；两侧都没有移动词才报；只报不判。
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
BOOKS = PATHS.library

# 本书大地点（来自地点台账/continuity 实证）
BIG = ["公堂", "堂外廊下", "廊下", "建康县狱", "县狱", "牢里", "牢房", "狱中",
       "顾氏书铺", "书铺", "后间", "王宅", "外厅", "书斋", "门房",
       "御道", "乌衣巷", "青溪", "秦淮河", "秦淮南", "篱门", "炭窑", "旧书摊", "衙前街"]
# 羁押/守候状态：本书核心是「廊下候审」与「牢里」的切换
CUSTODY = ["廊下候", "候着", "候审", "押下去", "收监", "下狱", "押入", "关进",
           "牢里", "牢房", "枷", "解走", "取保", "出狱", "堂外廊下"]
MOVE = ["走到", "走去", "走", "去", "来", "回", "进", "出", "过", "往", "赶到",
        "退", "站到", "穿过", "拐", "上了", "下了", "押到", "押回", "押入", "带进", "带出"]


def paras(text: str) -> list[str]:
    out = []
    for p in re.split(r"\n\s*\n", text):
        p = p.strip()
        if not p or p.startswith("#") or p == "---" or "写作元信息" in p:
            continue
        out.append(p)
    return out


def big_hits(p: str):
    body = re.sub(r"“[^”]*”", "", p)  # 引号里是话，不是人在场
    # 去掉静态地理说明句（「书铺在秦淮南岸」「炭窑在坡上」「书斋在里间」），
    # 这类是设定描述，不是人在场，不参与 R1/R2。
    body = re.sub(r"[^\n。！？；]*?(?:在|是)[^。！？；]*(?:岸|坡上|里间|旁边|那边)[^。！？；]*?[。！？；]?", "", body)
    # 长词优先，避免「廊下」和「堂外廊下」双计
    hits = []
    for w in BIG:
        if w in body:
            hits.append((w, body.find(w)))
    words = [w for w, _ in hits]
    keep = [w for w in words if not any(w != o and w in o for o in words)]
    return [(w, body.find(w)) for w in keep]


def has_move(p: str) -> bool:
    return any(m in p for m in MOVE)


def custody_states(ps: list[str]) -> set[str]:
    """取本章「真实羁押状态词」。三条排除，避免假 P1（M-SP-1 后实测教训）：
    1. 假设句不算状态：「你要是死在牢里」是假设，不是他此刻在牢里
    2. 「候着」若指等候某人（书斋外头候着），不是羁押
    3. 已含开释/取保过渡（放出来/保还押/取保）时，本章状态不参与断裂判定
    """
    HYPOTHETICAL = None  # 假设句用行内正则处理，见下
    found: set[str] = set()
    for p in ps:
        for sent in re.split(r"[。！？；]", p):
            if not sent.strip():
                continue
            # 1. 假设句整句跳过
            if re.search(r"(要是|如果|若|万一|倘若)", sent):
                continue
            for c in CUSTODY:
                if c not in sent:
                    continue
                # 2. 「候着」排除"外头候着"这类等候语境
                if c == "候着" and re.search(r"(外头|门外|廊子那头|阶下)?候着", sent) and \
                   re.search(r"(外头|门外|外厅|书斋)", sent):
                    continue
                found.add(c)
            # 3. 开释类词出现即视为已过渡
            if any(w in sent for w in ("放出来", "取保", "具结", "解他手上的绳")):
                found.add("已开释")
    return found


def check(book: str, chapters: list[int]) -> int:
    bd = BOOKS / book / "chapters"
    arcs = bd / "定稿归档"

    def path_of(n):
        # 2026-11-26 C37 收口：先走统一取稿入口（章目录稿也能看见）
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
        for c in (bd / f"第{n}章.md", bd / f"第{n:02d}章.md",
                  arcs / f"第{n:02d}章_最终定稿.md", arcs / f"第{n:02d}章.md"):
            if c.exists():
                return c
        return None

    p1, p2, missing_ch = [], [], []
    prev_custody, prev_n = None, None
    for n in chapters:
        f = path_of(n)
        if not f:
            missing_ch.append(n)
            continue
        ps = paras(f.read_text(encoding="utf-8"))
        print(f"=== 空间与轨迹 · 第{n:02d}章 · {f.name} · {len(ps)}段 ===")

        for i, p in enumerate(ps, 1):
            names = {w for w, _ in big_hits(p)}
            if len(names) >= 2 and not has_move(p):
                p2.append(f"[R1 P2] 第{n}章 段{i} 同段 {'/'.join(sorted(names))} 无移动词｜{p[:36]}")

        firsts = [(i, big_hits(p)[0][0], p) for i, p in enumerate(ps, 1) if big_hits(p)]
        for k in range(1, len(firsts)):
            i0, b0, _ = firsts[k - 1]
            i1, b1, pt = firsts[k]
            if b0 != b1 and not has_move(pt):
                p2.append(f"[R2 P2] 第{n}章 段{i0}「{b0}」→段{i1}「{b1}」无移动词｜{pt[:36]}")

        st = custody_states(ps)
        if st:
            print("  羁押/守候状态词：" + "、".join(sorted(st)))
            # R3 真跨章断裂：上一章有候着类、本章出现牢里类，或反之，且无过渡词
            waiting = {"廊下候", "候着", "候审", "堂外廊下"}
            jailed = {"牢里", "牢房", "狱中", "收监", "下狱", "押入", "关进"}
            trans = {"收监", "下狱", "押入", "关进", "解走", "出狱", "取保", "押回", "已开释"}
            if prev_custody is not None:
                prev_wait = bool(prev_custody & waiting)
                prev_jail = bool(prev_custody & jailed)
                now_wait = bool(st & waiting)
                now_jail = bool(st & jailed)
                all_ps = " ".join(ps)
                if (prev_wait and now_jail or prev_jail and now_wait) and not (st & trans):
                    p1.append(f"[R3 P1] 第{prev_n}章→第{n}章 羁押状态从「{'/'.join(sorted(prev_custody))}」"
                              f"变为「{'/'.join(sorted(st))}」，两章均未见收监/开释过渡词——人判是否漏写")
        if st:
            prev_custody, prev_n = st, n

    print()
    for x in p1 + p2:
        print("  " + x)
    if missing_ch:
        from _chapter_guard import missing
        return missing(book, missing_ch[0], f"本次共 {len(missing_ch)} 章找不到：{missing_ch}")
    print(f"\n合计 P1: {len(p1)}  P2: {len(p2)}  exit={1 if p1 else 0}")
    print("（只报可疑处，不判剧情；引号内地名不计在场）")
    return 0 if not p1 else 1


def main():
    ap = argparse.ArgumentParser(description="空间与轨迹检查（只报不判）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append", default=[])
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    ch = list(range(1, 9)) if a.all else (a.chapter or [1])
    return check(a.book, ch)


if __name__ == "__main__":
    sys.exit(main())
