# -*- coding: utf-8 -*-
"""stage_rule_check.py —— 场景制度规则（现只装公堂座次，规则真源 canon/stage_rules.json）。

为什么：2026-11-26 出资人读第1章，一眼看出「吴掌柜坐在被告那一侧」——
公堂上被告/证人只能跪或立，坐是审官的位置；且同一章里他先「坐」后「起身…跪好」，
自己跟自己对不上。这类错误 world_check（词表）和 space_check（空间连续）都不判，
因为它们只看「有没有这个词」，不看「这个身份能不能有这个姿态」。

判据（全部来自配置，改口径改 json，不改代码）：
  1. 场景触发词命中（公堂/堂上/堂下/明府/皂隶…）→ 该章进入「公堂模式」；
  2. 公堂模式下，非 court_officials 名单里的人，段落内与「坐/倚/靠」同现 = 制度穿帮（P1）；
  3. 同一角色全章既有坐姿，又有「起身/站起/起立」= 姿态自相矛盾（P1）。
配置位置：02_书库/<书>/canon/stage_rules.json；无配置 → 跳过（并显式说明未装，不是通过）。
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve()
ENGINE = HERE.parents[2]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
from paths import PATHS  # noqa: E402
ROOT = ENGINE.parent
BOOKS = PATHS.library


def _chapter(book: str, ch: int) -> str:
    sys.path.insert(0, str(ENGINE))
    import chapter_locator as loc
    hit = loc.locate(book, ch)
    return hit.read_text(encoding="utf-8", errors="ignore") if hit else ""


def check(book: str, ch: int) -> dict:
    cfg_p = BOOKS / book / "canon" / "stage_rules.json"
    text = _chapter(book, ch)
    if not text:
        return {"P0": 0, "P1": 0, "P2": 0, "msg": "[NOCOUNT] 无正文，未判"}
    if not cfg_p.is_file():
        return {"P0": 0, "P1": 0, "P2": 0,
                "msg": "[NOCOUNT] 未装 stage_rules.json（这不是通过）"}
    cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
    court = cfg.get("court") or {}
    trig = [t for t in (court.get("trigger") or []) if t]
    officials = set(court.get("court_officials") or [])
    seated = re.compile("|".join(court.get("seated_words") or ["坐", "倚", "靠着"]))
    rise = re.compile("|".join(court.get("rise_words") or ["起身", "站起", "起立"]))
    names = set()
    chars_p = BOOKS / book / "canon" / "characters.json"
    if chars_p.is_file():
        try:
            for c in json.loads(chars_p.read_text(encoding="utf-8")).get("characters", []):
                n = c.get("name") or c.get("id")
                if n:
                    names.add(n)
        except Exception:  # noqa: BLE001
            pass

    p1, p2 = [], []
    in_court = any(t in text for t in trig)
    paras = [x for x in text.split("\n") if x.strip()]
    sents_all = [s for s in re.split(r"[。！？\n]", text) if s.strip()]
    if in_court:
        # 2026-11-27 修（假红）：座次规则只在**公堂场景内**成立。
        # 原实现拿整章文本判：第3章有"堂上/明府/佐郎"触发词，于是整章进入公堂模式，
        # 而「门房坐在门里」是王宅门上的动作，被误判成"非审官在公堂坐着"。
        # 公堂里没有门房这个人；判据必须先确认"这个人此刻在公堂里"。
        # 收紧办法：句子里必须**同时**带公堂场景词（trigger 里的堂/案/明府/皂隶等），
        # 才认为该句发生在公堂；只在章级命中 trigger 不算。
        scene_words = [t for t in trig]
        for n in names:
            if n in officials:
                continue
            # 句级 + 邻接：名字后 10 字内出现坐姿才算「他在坐」，
            # 段级共现会把「甲在坐、乙站着」误判成乙也坐着（实测误报过一次）。
            pat = re.compile(f"{re.escape(n)}[^。；]{{0,10}}" + "(" + seated.pattern + ")")
            for s in sents_all:
                if pat.search(s) and any(w in s for w in scene_words):
                    p1.append(f"公堂座次：非审官「{n}」坐姿「{s.strip()[:46]}…」——公堂只有审官可坐")
                    break
    for n in names:
        if n in officials:
            continue
        has_seat = [s for s in sents_all if re.search(f"{re.escape(n)}[^。；]{{0,10}}" + "(" + seated.pattern + ")", s)]
        # 「没有起身/未起身/不起身」是否定，别当起身
        has_rise = [s for s in sents_all if re.search(f"{re.escape(n)}[^。；]{{0,10}}" + "(" + rise.pattern + ")", s)
                    and not re.search("(没有|未|不|并不)" + "(" + rise.pattern + ")", s)]
        if has_seat and has_rise:
            p1.append(f"姿态矛盾：「{n}」同章既坐（{has_seat[0].strip()[:26]}…）又起身（{has_rise[0].strip()[:26]}…）")
    res = {"P0": 0, "P1": len(p1), "P2": len(p2),
           "msg": "；".join(p1 + p2) if (p1 or p2) else ("公堂/姿态规则未命中" if in_court else "[NOCOUNT] 本章无公堂场景")}
    return res


def main() -> int:
    """CLI 入口（2026-11-27 补）。

    之前本件只有 check()、没有 main()：`python stage_rule_check.py --book ... --chapter ...`
    会因 argparse 不存在而什么都不打印、直接 exit=0 —— 闸门判「零判据 + 零退出码」= 全绿。
    装配进 books.json 的那一刻 gate 的 fail-closed 把它抓成 P1，才暴露这条断链。
    这里按 gate 约定输出 P0=/P1=/P2= 三计数，并逐条打印证据句。
    """
    ap = argparse.ArgumentParser(description="场景制度规则（公堂座次/姿态）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    r = check(a.book, a.chapter)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(f"=== 场景制度 · 《{a.book}》第{a.chapter}章 ===")
        if r["P1"] == 0 and r["P2"] == 0:
            print(f"  {r['msg']}")
        else:
            for line in r["msg"].split("；"):
                if line.strip():
                    print(f"  [P1] {line.strip()}")
        print(f"P0={r['P0']} P1={r['P1']} P2={r['P2']}")
    return 0 if (r["P0"] + r["P1"]) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
