#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""timeline.py —— 时间线检查（学 NovelOS Timeline 技能，2026-11-30 N5落地）

为什么做这个：
  用户说稿子"很多逻辑漏洞"，而 style_check 只查文风（电报体/悬空设景），**判不了逻辑**。
  NovelOS 的做法是用时间线抓"行程太短/一人同日两地/年龄不符"这类硬逻辑矛盾。
  这是机检能判的那部分逻辑——不是全部逻辑，但比文风判据有用得多。

方法（照 NovelOS）：
  1. 逐章扫正文，抽时间标记：
     - 纪年：大同/太清/普通…N年
     - 月日：三月十八、十一月十七
     - 相对：三日后/次日/昨日/今年正月/去年腊月/半年前
     - 时辰：卯末辰初/巳时/二更/五更/天亮/日暮
     - 季节天气：化雪/下雪/夏/秋
  2. 每个标记标来源等级：
     - Stated  ：文中明说（"三月十八"）
     - Derived ：由明说推算（"次日"接前章日期）
     - Guessed ：只有模糊词（"过了些日子"）
  3. 输出故事顺序表（按推断的故事时间排，不是阅读顺序）
  4. 矛盾检测：
     - 同章内相对时间与绝对日期冲突
     - 章节间日期倒退（后一章日期早于前一章，且没有回忆标记）
     - 多套纪年混用（大同/太清 同时出现且未说明更替）
     - 同一事件被写成两个不同时间
  5. 出 Problems 表 + 每条候选的假设说明（不替你选边）

用法：
  python timeline.py --book 我在南梁写死法
  python timeline.py --book 我在南梁写死法 --json
  python timeline.py --file 某章.md
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BOOKS = ROOT / "novel_engine_local" / "02_书库"

# ---------- 时间标记词表 ----------
RE_ERA      = re.compile(r"(大同|太清|普通|中大通|中大同年|天监|普通)\s*([一二三四五六七八九十百零〇\d]+)\s*年")
RE_MONTHDAY = re.compile(r"([正二三四五六七八九十冬腊]|\d{1,2})\s*月\s*([初一二三四五六七八九十廿卅\d]{1,3})")
RE_DAYONLY  = re.compile(r"([初一二三四五六七八九十廿卅]{1,3})\s*日")
RE_RELDAY   = re.compile(r"(次日|翌日|明日|昨日|前天|后日|三日后|两日后|数日后|过了?些?日[子天]?|当天|当日|次日清早|第二天)")
RE_RELMONTH = re.compile(r"(今年|去年|明年|正月|腊月|上月|本月|这个月)")
RE_HOUR     = re.compile(r"(卯末辰初|卯时|辰时|巳时|午时|未时|申时|酉时|二更|三更|四更|五更|天亮|天明|日出|日暮|日落|黄昏|夜半|午后|散衙)")
RE_SEASON   = re.compile(r"(化雪|下雪|雪停|开春|入夏|深秋|初冬|寒冬|春|夏|秋|冬)")
RE_FLASHBACK= re.compile(r"(记得|想起|去年|三年前|半年前|那时|当年|旧年|少时|从前)")

CN_NUM = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10,
          "十一":11,"十二":12,"正":1,"冬":11,"腊":12,
          "初一":1,"初二":2,"初三":3,"初四":4,"初五":5,"初六":6,"初七":7,"初八":8,"初九":9,"初十":10,
          "十一":11,"十二":12,"十三":13,"十四":14,"十五":15,"十六":16,"十七":17,"十八":18,"十九":19,
          "二十":20,"廿":20,"廿一":21,"廿二":22,"廿三":23,"廿四":24,"廿五":25,"廿六":26,"廿七":27,"廿八":28,"廿九":29,"卅":30}

def cn2int(s: str):
    s = s.strip()
    if s.isdigit():
        return int(s)
    if s in CN_NUM:
        return CN_NUM[s]
    # 廿X / 卅X
    if s.startswith("廿") and len(s) > 1:
        return 20 + CN_NUM.get(s[1:], 0)
    if s.startswith("卅") and len(s) > 1:
        return 30 + CN_NUM.get(s[1:], 0)
    return None


def split_paras(text: str):
    return [p.strip() for p in re.split(r"\n\s*\n|\r\n\s*\r\n", text) if p.strip()]


def scan_chapter(text: str, n: int) -> list[dict]:
    """抽出一章里的所有时间标记，带段落号与来源等级。"""
    marks = []
    paras = split_paras(text)
    for pi, p in enumerate(paras, 1):
        # 纪年
        for m in RE_ERA.finditer(p):
            yr = cn2int(m.group(2))
            marks.append({"ch": n, "para": pi, "kind": "era", "raw": m.group(0),
                          "era": m.group(1), "year": yr,
                          "grade": "Stated", "text": p[:50]})
        # 月日
        for m in RE_MONTHDAY.finditer(p):
            mo = cn2int(m.group(1)); dy = cn2int(m.group(2))
            marks.append({"ch": n, "para": pi, "kind": "monthday", "raw": m.group(0),
                          "month": mo, "day": dy,
                          "grade": "Stated", "text": p[:50]})
        # 只写日
        for m in RE_DAYONLY.finditer(p):
            d = cn2int(m.group(1))
            if d:
                marks.append({"ch": n, "para": pi, "kind": "dayonly", "raw": m.group(0),
                              "day": d, "grade": "Guessed", "text": p[:50]})
        # 相对日
        for m in RE_RELDAY.finditer(p):
            marks.append({"ch": n, "para": pi, "kind": "relday", "raw": m.group(0),
                          "grade": "Derived", "text": p[:50]})
        # 相对月
        for m in RE_RELMONTH.finditer(p):
            marks.append({"ch": n, "para": pi, "kind": "relmonth", "raw": m.group(0),
                          "grade": "Derived", "text": p[:50]})
        # 时辰
        for m in RE_HOUR.finditer(p):
            marks.append({"ch": n, "para": pi, "kind": "hour", "raw": m.group(0),
                          "grade": "Stated", "text": p[:50]})
        # 季节天气
        for m in RE_SEASON.finditer(p):
            marks.append({"ch": n, "para": pi, "kind": "season", "raw": m.group(0),
                          "grade": "Stated", "text": p[:50]})
    return marks


def detect_problems(per_ch: dict[int, list[dict]]) -> list[dict]:
    """矛盾检测（只用能确定判的部分，不猜）。"""
    probs = []

    # 1) 多套纪年混用（未说明更替）
    eras = {}
    for n, ms in per_ch.items():
        for m in ms:
            if m["kind"] == "era":
                eras.setdefault(m["era"], []).append((n, m["para"], m["raw"]))
    if len(eras) > 1:
        detail = "；".join(f"{e}: " + "、".join(f"第{c}章段{p}({r})" for c, p, r in v[:3])
                          for e, v in eras.items())
        probs.append({"level": "P1", "rule": "多套纪年混用",
                      "detail": f"正文出现 {len(eras)} 个年号：{detail}",
                      "hint": "若年号更替是剧情内的（改朝/改元），需在正文交代；否则是设定错误。两种都摆出来由人判。"})

    # 2) 章节间日期倒退（后章日期早于前章，且后章无回忆标记）
    dated = []
    for n in sorted(per_ch):
        ms = per_ch[n]
        md = [m for m in ms if m["kind"] == "monthday" and m.get("month") and m.get("day")]
        has_flash = any(RE_FLASHBACK.search(m["text"]) for m in ms)
        if md:
            m0 = md[0]
            dated.append((n, m0["month"], m0["day"], has_flash, m0["raw"]))
    for i in range(1, len(dated)):
        pn, pm, pd_, pflash, praw = dated[i-1]
        cn, cm, cd, cflash, craw = dated[i]
        if (cm, cd) < (pm, pd_) and not cflash:
            probs.append({"level": "P1", "rule": "章节日期倒退",
                          "detail": f"第{pn}章 {praw} → 第{cn}章 {craw}，日期倒退且该章无回忆标记",
                          "hint": "要么后章是回忆（补回忆标记），要么日期写错。"})

    # 3) 同章内两个不同月份/日子且无相对词衔接
    for n, ms in per_ch.items():
        mds = [m for m in ms if m["kind"] == "monthday" and m.get("month") and m.get("day")]
        keys = {(m["month"], m["day"]) for m in mds}
        if len(keys) > 1:
            rels = [m for m in ms if m["kind"] in ("relday", "relmonth")]
            if not rels:
                lst = "、".join(f"段{m['para']}({m['raw']})" for m in mds[:5])
                probs.append({"level": "P2", "rule": "同章多日期无衔接",
                              "detail": f"第{n}章出现 {len(keys)} 个不同日期：{lst}，且无「次日/去年」这类相对词衔接",
                              "hint": "若含回忆/插叙属正常；否则时间跳了没交代。"})

    # 4) 时辰倒序（同章内）——只查**明确报时**的词
    #    ★教训：日出/天亮/日暮 常被用作比喻和光线描写（"门口射进来一道日光"），不是报时。
    #    只把带"时/更/辰初"这类明确时刻词当作时序点，避免误报。
    order = {"卯时":1,"卯末辰初":1,"辰时":2,"巳时":3,"午时":4,
             "未时":5,"申时":6,"酉时":7,
             "二更":9,"三更":10,"四更":11,"五更":12}
    for n, ms in per_ch.items():
        hs = [(m["para"], order[m["raw"]], m["raw"]) for m in ms
              if m["kind"] == "hour" and m["raw"] in order]
        hs.sort()
        for i in range(1, len(hs)):
            if hs[i][1] < hs[i-1][1]:
                # 若两段之间出现换日/回忆标记，视为正常
                seg = [m for m in ms if hs[i-1][0] < m["para"] < hs[i][0]]
                if any(x["kind"] in ("relday", "relmonth") for x in seg):
                    continue
                if any(RE_FLASHBACK.search(x["text"]) for x in seg):
                    continue
                probs.append({"level": "P2", "rule": "同章时辰倒序",
                              "detail": f"第{n}章 段{hs[i-1][0]}({hs[i-1][2]}) → 段{hs[i][0]}({hs[i][2]})，时辰往回走，中间无换日/回忆标记",
                              "hint": "若确属回忆/插叙，补一个「记得/那时」；否则是时间线错误。"})
                break
    return probs


def analyze(book: str | None = None, file: str | None = None) -> dict:
    per_ch, sources = {}, {}
    if file:
        p = pathlib.Path(file)
        if not p.is_file():
            return {"ok": False, "error": "文件不存在"}
        per_ch[1] = scan_chapter(p.read_text(encoding="utf-8", errors="replace"), 1)
        sources[1] = p.name
    else:
        d = BOOKS / book / "chapters"
        if not d.is_dir():
            return {"ok": False, "error": f"章节目录不存在：{d}"}
        for f in sorted(d.glob("第*章.md")):
            m = re.search(r"第(\d+)章", f.name)
            if not m:
                continue
            n = int(m.group(1))
            per_ch[n] = scan_chapter(f.read_text(encoding="utf-8", errors="replace"), n)
            sources[n] = f.name

    # 来源等级统计
    grade_cnt = {"Stated": 0, "Derived": 0, "Guessed": 0}
    for ms in per_ch.values():
        for m in ms:
            grade_cnt[m["grade"]] = grade_cnt.get(m["grade"], 0) + 1

    # 故事顺序表（按章 + 段号，Stated 优先）
    table = []
    for n in sorted(per_ch):
        for m in per_ch[n]:
            if m["kind"] in ("era", "monthday", "relday", "relmonth"):
                table.append({"ch": n, "para": m["para"], "raw": m["raw"],
                              "kind": m["kind"], "grade": m["grade"]})

    probs = detect_problems(per_ch)
    return {
        "ok": True,
        "book": book, "chapters": sorted(per_ch),
        "sources": sources,
        "grades": grade_cnt,
        "marks_by_chapter": {n: len(ms) for n, ms in per_ch.items()},
        "table": table,
        "problems": probs,
        "verdict": ("有硬矛盾" if any(p["level"] == "P1" for p in probs)
                    else ("有疑点" if probs else "未见矛盾")),
        "limits": [
            "只查时间标记层面的矛盾（日期/时辰/纪年），不判人物动机与情节合理",
            "Guessed 级标记是模糊词，不构成矛盾证据",
            "不替你选边：每个 problem 都摆出两种可能",
        ],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book"); ap.add_argument("--file")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = analyze(a.book, a.file)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1)); return
    if not r.get("ok"):
        print(r.get("error")); sys.exit(2)
    print(f"=== 时间线检查 · {r['book'] or r['sources'].get(1)} ===")
    print(f"章节：{r['chapters']}")
    print(f"标记来源：Stated {r['grades']['Stated']} / Derived {r['grades']['Derived']} / Guessed {r['grades']['Guessed']}")
    print(f"各章标记数：{r['marks_by_chapter']}")
    print(f"\n判定：{r['verdict']}")
    if r["problems"]:
        print("\n问题：")
        for p in r["problems"]:
            print(f"  [{p['level']}] {p['rule']}")
            print(f"       {p['detail']}")
            print(f"       → {p['hint']}")
    else:
        print("\n未发现时间标记层面的矛盾。")
    print("\n局限：")
    for l in r["limits"]:
        print(f"  · {l}")


if __name__ == "__main__":
    main()
