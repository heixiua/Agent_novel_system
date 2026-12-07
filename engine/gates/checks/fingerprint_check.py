#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第八查：行为指纹（只报 P2，不进 gate 的 P0/P1）

借鉴豆包 fingerprint_check.py 的方法，按本书适配：
- 豆包动作签名在 rules.json.character_actions；本书在书库根 行为指纹.json（单一事实源）
- 判两件事：①本章出场角色有没有≥1个动作签名落地 ②同一动作本章是否>2次（标签化）
- 只报 P2：动作是自然语言，模糊匹配必有假阴性；最终以质检「遮名双测表」人眼为准。
- 本查能做的只有一件事：把「一个动作都没写、只剩一张嘴」从沉默里拽出来。

用法：python fingerprint_check.py --book 我在南梁写死法 --chapter 8 [--chapter 9 ...]
退出码恒为 0（不阻塞）。
"""
from __future__ import annotations
import argparse
import json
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
PUNCT = "，。！？；：、“”‘’（）—…\n　 "
# 条件前缀/动作补足词，匹配时去掉
PREFIX = re.compile(
    r"^(把|她|他|沈砚|王劭|顾阿绫|陈阿满|阿禾)?"
    r"(说话时|开口前|紧张时|发火前|动手前|说谎时|说谎前|为难时|翻册时|坐下前)?"
)
FILLER = re.compile(r"[的了着过来下去一二三]")


def resolve(bd: Path, n: int):
    # 2026-11-26 C37 收口：先走统一取稿入口（章目录 chapters/第NN章/第NN章.md 也能看见）
    try:
        import sys as _s
        import pathlib as _pl
        _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
        from chapter_locator import locate as _locate
        _hit = _locate(bd, int(n))
        if _hit is not None:
            return _hit
    except Exception:  # noqa: BLE001
        pass
    for c in (
        bd / "chapters" / f"第{n:02d}章.md",
        bd / "chapters" / f"第{n}章.md",
        bd / "chapters" / "定稿归档" / f"第{n:02d}章_最终定稿.md",
        bd / "chapters" / "定稿归档" / f"第{n:02d}章.md",
    ):
        if c.exists():
            return c
    return None


def body_text(raw: str) -> str:
    return "\n".join(
        line for line in raw.splitlines()
        if not line.strip().startswith("#")
        and "写作元信息" not in line
        and not line.strip().startswith("date_in_story")
    )


def core_of(action: str) -> str:
    a = PREFIX.sub("", action.strip())
    a = FILLER.sub("", a)
    return a.rstrip(PUNCT)


def probes(action: str):
    core = core_of(action)
    if len(core) <= 2:
        return [core] if core else [], []
    primary = [core]
    if len(core) >= 4:
        primary.append(core[-4:])
    primary.append(core[-3:])
    pairs = [core[i:i + 2] for i in range(len(core) - 1)]
    return primary, pairs


def hit_count(text: str, action: str):
    primary, pairs = probes(action)
    for p in primary:
        c = text.count(p)
        if c:
            return True, c, p
    got = [q for q in pairs if q in text]
    if len(got) >= 2 and len(got) / max(1, len(pairs)) >= 0.5:
        return True, 1, "/".join(got[:3])
    return False, 0, ""


def check(book: str, chapters):
    bd = BOOKS / book
    fp = bd / "canon" / "行为指纹.json"  # 真源在 canon/
    if not fp.exists():
        fp = bd / "行为指纹.json"
    if not fp.exists():
        print(f"[P1] FINGERPRINT_SPEC_MISSING 找不到行为指纹真源 {fp}：本查无法执行，不能记为通过")
        print("P0= 0 P1= 1 P2= 0")
        return 2
    data = json.loads(fp.read_text(encoding="utf-8"))
    ca = data.get("characters", {})
    total = 0
    for n in chapters:
        f = resolve(bd, n)
        if not f:
            from _chapter_guard import missing
            return missing(book, n, "chapters/ 与 定稿归档/ 四种路径都不命中")
        text = body_text(f.read_text(encoding="utf-8"))
        present = []
        for name, spec in ca.items():
            # 出场判定要认称谓：表里是设定名（王劭/顾阿绫），正文常写「吴掌柜」「顾家书铺的姑娘」
            aliases = (spec.get("aliases") or []) if isinstance(spec, dict) else []
            if not any(nm and nm in text for nm in ([name] + aliases)):
                continue
            # 仅被提及 ≠ 在场：只在别人回忆/话里点到 1 次的名字，不算出场（否则「陈阿满」被回忆一提就判 0 动作）
            if sum(text.count(nm) for nm in ([name] + aliases) if nm) <= 1:
                continue
            if isinstance(spec, list):          # 兼容旧格式：纯动作清单
                present.append((name, spec, "", []))
            else:                                # v3 新格式：decision + keywords + actions
                present.append((name, spec.get("actions") or [],
                                spec.get("decision") or "", spec.get("keywords") or []))
        signed, unsign, tagged, nodec = [], [], [], []
        for name, acts, dec, kws in present:
            # 2026-11-26：抉择测试的机器前哨 —— 只查「有没有写立场」，判断仍归质检人判
            if dec and kws and not any(k in text for k in kws):
                nodec.append((name, dec))
            got, marks = 0, []
            for a in acts:
                ok, cnt, key = hit_count(text, a)
                if ok:
                    got += 1
                    marks.append(f"{a}×{cnt}")
                    if cnt > 2:
                        tagged.append((name, a, cnt))
            (signed if got else unsign).append((name, got, len(acts), marks))
        print(f"=== 行为指纹 · 第{n:02d}章 · {f.name} ===")
        print(f"出场 {len(present)} 人｜有签名 {len(signed)}｜无签名 {len(unsign)}｜标签化 {len(tagged)}")
        for name, got, tot, marks in signed:
            print(f"  ✓ {name}：{got}/{tot}  {'; '.join(marks)[:60]}")
        for name, got, tot, marks in unsign:
            print(f"  ✗ {name}：0/{tot} 三条动作一条没落地——只剩一张嘴")
        for name, a, cnt in tagged:
            print(f"  ! {name}：「{a}」{cnt} 次——标签打卡（上限2）")
        for name, dec in nodec:
            print(f"  ? {name}：抉择未落地（{dec[:28]}…）——只有小动作、没有立场；"
                  f"须质检「抉择测试」人判，不许当已通过")
        p2 = len(unsign) + len(tagged) + len(nodec)
        total += p2
        print(f"P1: 0  P2: {p2}（只报P2；假阴性以质检遮名双测表为准）\n")
    print(f"合计 P2: {total}　exit=0（行为指纹不阻塞 gate）")
    return 0


def main():
    ap = argparse.ArgumentParser(description="第八查：行为指纹（只报P2）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append")
    a = ap.parse_args()
    return check(a.book, a.chapter or [8])


if __name__ == "__main__":
    sys.exit(main())
