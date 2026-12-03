# -*- coding: utf-8 -*-
"""章节时间/地点连续性 —— 从正文自动抽取，不靠人填。

为什么必须自动抽：
  第 1 章正文写「凌晨三点四十 → 半小时后 → 三点五十二 → 四点半」，
  台账里手工记 start=03:40 / end=05:02 看着没问题，
  但正文内部 3:40 + 半小时 = 4:10，下一段却回到 3:52 —— 章内倒退 18 分钟。
  这类错只有逐句扫正文才抓得到。

子命令：
  scan   --book <书名> --chapter N   扫某一章正文，输出时间线 + 地点 + 问题
  check  --book <书名>               扫全书已写章节，章内 + 跨章一起校验
  set    --book <书名> --chapter N ...  登记「基准」（第几夜/地点/在场人物，供快照注入）
  prev   --book <书名> --chapter N     给 novel_snapshot 用的上章锚点
  list   --book <书名>

时间用 24h 分钟数比较；「凌晨/早上」等只作提示，不改变数值。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc

# ── 中文数字 ──
CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
      "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

def cn2int(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    if not s:
        return None
    if "十" in s:
        parts = s.split("十")
        tens = CN.get(parts[0], 1) if parts[0] else 1
        ones = CN.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0
        return tens * 10 + ones
    total = 0
    for c in s:
        if c not in CN:
            return None
        total = total * 10 + CN[c] if total else CN[c]
    return total if s else None

# 绝对时间：三点四十 / 3:40 / 四点半 / 四点一刻 / 五点过 / 三点五十二
# 必须带「点|:|：」，且后面若跟「一点/一点点」作程度副词（更空一点、一点点拖掉）
# 不能当成 1:00 —— 用负向断言排除「一点」「一点点」。
RE_ABS = re.compile(
    r"(?:(凌晨|早上|上午|中午|下午|傍晚|晚上|夜里|半夜|清晨)\s*)?"
    r"([0-9一二两三四五六七八九十]{1,3})\s*(?:点|:|：)\s*"
    r"(半|一刻|一刻钟|刻|过|整|[0-9一二两三四五六七八九十]{1,3})?"
)
# 相对时间：半小时后 / 二十分钟后 / 一刻钟后
RE_REL = re.compile(r"([0-9一二两三四五六七八九十]{1,3}|半)\s*(小时|分钟|刻钟?)\s*(?:之?后|后|过去)")
# 地点线索：2026-11-26 修（双书坐标串用）——原表写死的是另一本书的现代医院地名
# （预检登记台／住院部／护士站／顾昀家…），对历史/武侠两本书永远 0 命中，
# 于是 continuity 永远空、5 项依赖检查永远 UNVER。改成「通用词 + 本书 locations.json 注入」。
GENERIC_PLACES = (
    "公堂|大堂|堂上|县衙|衙门|府衙|牢房|监牢|狱中|书铺|铺子|后间|前堂|后院|院子|"
    "书房|屋里|房中|门口|门外|街上|街头|巷子|巷口|码头|渡口|船上|船头|客栈|酒肆|"
    "茶楼|驿站|校场|府门|宫门|殿上|廊下"
)


def _place_pattern(names=None):
    parts = [x for x in GENERIC_PLACES.split("|") if x]
    for n in (names or []):
        n = str(n or "").strip()
        if len(n) >= 2:
            parts.append(re.escape(n))
    parts = sorted(set(parts), key=len, reverse=True)   # 长词优先，避免「书铺」被「铺子」截
    return re.compile("(" + "|".join(parts) + ")") if parts else None


RE_PLACE = _place_pattern()      # 兼容旧调用（无书上下文时用通用词表）


def parse_clock(h, m) -> int | None:
    hh = cn2int(h)
    if hh is None or hh > 24:
        return None
    # m 既可能是分钟数（四十/52），也可能是「半/一刻/过/整」
    extra = m if m in ("半", "一刻", "一刻钟", "刻", "过", "整") else None
    if m and extra is None:
        mm = cn2int(m)
        if mm is None or mm >= 60:
            return None
    elif extra == "半":
        mm = 30
    elif extra in ("一刻", "一刻钟", "刻"):
        mm = 15
    elif extra in ("过", "整"):
        mm = 0
    else:
        mm = 0
    return hh * 60 + mm


def extract(body: str, place_names=None) -> tuple[list, list, list]:
    """返回 (时间点列表, 地点列表, 问题列表)。时间点按正文顺序。"""
    times, places, issues = [], [], []
    pat = _place_pattern(place_names)
    # 按行扫，保留位置信息。相对时间与绝对时间都带 pos，最后统一按 pos 排序，
    # 否则「同一行里 绝对时间在前、半小时后在中、另一个绝对时间在后」会排错序。
    for lno, line in enumerate(body.split("\n"), 1):
        if line.strip().startswith("#"):
            continue
        clean = re.sub(r"(?:更|稍|有|快|差)?一点点?|一点儿", "〇", line)
        for m in RE_ABS.finditer(clean):
            t = parse_clock(m.group(2), m.group(3))
            if t is None:
                continue
            times.append({"line": lno, "pos": m.start(), "min": t,
                          "raw": m.group(0).strip(), "kind": "abs"})
        for m in RE_REL.finditer(clean):
            n = cn2int(m.group(1)) if m.group(1) != "半" else None
            unit = m.group(2)
            if m.group(1) == "半":
                delta = 30
            elif n is None:
                continue
            elif unit.startswith("小时"):
                delta = n * 60
            elif unit.startswith("刻"):
                delta = n * 15
            else:
                delta = n
            times.append({"line": lno, "pos": m.start(), "min": None,
                          "raw": m.group(0).strip(), "kind": "rel",
                          "delta": delta})
        for m in (pat.finditer(line) if pat else []):
            places.append({"line": lno, "pos": m.start(), "place": m.group(1)})

    # 全局按 (行, 行内位置) 排序
    times.sort(key=lambda x: (x["line"], x["pos"]))
    places.sort(key=lambda x: (x["line"], x["pos"]))

    # 相对时间：基于它之前最近的、已有绝对值的点累加
    resolved = []
    for t in times:
        if t["kind"] == "abs":
            resolved.append(t)
            continue
        base = next((r["min"] for r in reversed(resolved) if r["min"] is not None), None)
        if base is None:
            issues.append({"level": "P1", "code": "REL_NO_BASE",
                           "line": t["line"],
                           "msg": f"「{t['raw']}」前面没有绝对时间，无法推算"})
            continue
        t2 = dict(t)
        t2["min"] = base + t["delta"]
        resolved.append(t2)
    return resolved, places, issues


def scan_chapter(text: str, chapter: int, book: str | None = None) -> dict:
    names = []
    if book:
        try:
            import json as _json
            from pathlib import Path as _P
            bd = _P(__file__).resolve().parents[3] / "02_书库" / book / "canon" / "locations.json"
            if bd.is_file():
                names = [x.get("name") for x in _json.loads(bd.read_text(encoding="utf-8")).get("items", [])]
        except Exception:
            names = []
    times, places, issues = extract(text, names)
    # 章内单调性
    for i in range(1, len(times)):
        prev, cur = times[i - 1], times[i]
        if cur["min"] < prev["min"]:
            issues.append({
                "level": "P0", "code": "INTRA_REVERSE", "chapter": chapter,
                "msg": (f"章内时间倒退：L{prev['line']}「{prev['raw']}」"
                        f"({fmt(prev['min'])}) → L{cur['line']}「{cur['raw']}」"
                        f"({fmt(cur['min'])})，回退 {prev['min']-cur['min']} 分钟"),
            })
    # 地点去重（顺序）。2026-11-26：去掉另一本书的硬编码别名与「走廊/休息室/夜班台」，
    # 改为通用过场词；主场景取第一个非过场地点。
    PASSING = ("门口", "门外", "街上", "街头", "巷子", "巷口", "廊下")
    seq = []
    for p in places:
        if not seq or seq[-1] != p["place"]:
            seq.append(p["place"])
    main = next((x for x in seq if x not in PASSING), seq[0] if seq else None)
    return {
        "chapter": chapter,
        "time_points": [{"line": t["line"], "raw": t["raw"], "at": fmt(t["min"])}
                        for t in times],
        "places": seq,
        "main_place": main,
        "start": fmt(times[0]["min"]) if times else None,
        "end": fmt(times[-1]["min"]) if times else None,
        "issues": issues,
    }


def fmt(m: int) -> str:
    m = m % 1440
    return f"{m//60:02d}:{m%60:02d}"


# 「换夜是否已在正文点明」的判据。
# 只看开头 200 字（读者判断是否倒退，就看开头这一屏）。
_RE_NEW_DAY = re.compile(
    r"又是一夜|又一夜|第二天|次日|隔天|隔了一?天|第二夜|又一个夜班|"
    r"再次值夜|下一个夜班|过了?一?天|另一天|转天|翌日")
_RE_SAME_NIGHT = re.compile(r"同一夜|当晚|这一夜|接着|紧接着|没过多久|片刻后")


def _declares_new_day(text: str, head: int = 200) -> bool:
    """正文开头是否明确交代「换了一夜/一天」。

    实报：第 2 章首句「又是一夜。凌晨两点半……」，时间早于上章 04:30，
    旧逻辑只看 date 字段不同就报「没点明」，属于误报。
    反向也要防：写了「接着/当晚」却报换夜，也是自相矛盾。
    """
    body = re.sub(r"^#.*$", "", text, flags=re.M)
    body = re.sub(r"\s+", "", body)[:head]
    if _RE_SAME_NIGHT.search(body) and not _RE_NEW_DAY.search(body):
        return False
    return bool(_RE_NEW_DAY.search(body))


def ledger_path(book):
    """2026-11-23 消灭双源：唯一台账在 canon/（与 gen_chapter_cast.py、CTX_FILES 一致）。
    原来写书根 chapter_continuity.json，生成器读 canon/，两边分裂过。"""
    return bc.book_root(book) / "canon" / "chapter_continuity.json"


def load(book):
    p = ledger_path(book)
    if not p.exists():
        return {"book": book, "chapters": {}}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"book": book, "chapters": {}}


def save(book, d):
    p = ledger_path(book)
    # 2026-11-24：原子写（防 SIGKILL 半截文件/残件）。引擎目录在 gates/checks 的上两级。
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        import engine_io as io
        io.atomic_write(p, json.dumps(d, ensure_ascii=False, indent=2))
    except Exception:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _chapter_file(book: str, n: int):
    """按书找正文：先根目录（新稿/未归档），再 定稿归档（已归档）。
    2026-11-23 修：原来只认 chapters/第NN章.md，书2 第2、3章在
    chapters/定稿归档/ 下，scan 一律报「缺文件」，整本书扫不出东西。"""
    d = bc.chapters_dir(book)
    for base in (d, d / "定稿归档"):
        for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
            p = base / name
            if p.is_file():
                return p
    return None


def cmd_scan(a):
    p = _chapter_file(a.book, a.chapter)
    if not p:
        print(json.dumps({"ok": False,
                          "error": f"缺 第{a.chapter:02d}章.md（根目录与定稿归档都没有）"},
                         ensure_ascii=False))
        return 1
    r = scan_chapter(p.read_text(encoding="utf-8"), a.chapter)
    print(json.dumps({"ok": True, **r}, ensure_ascii=False, indent=2))
    return 1 if any(i["level"] == "P0" for i in r["issues"]) else 0


def cmd_check(a):
    d = load(a.book)
    all_issues, chapters = [], []
    prev = None
    nums = set()
    for f in bc.chapters_dir(a.book).rglob("第*章*.md"):
        m = re.fullmatch(r"第(\d+)章", f.stem) or re.fullmatch(r"第(\d+)章_最终定稿", f.stem)
        if m:
            nums.add(int(m.group(1)))
    for c in sorted(nums):
        p = _chapter_file(a.book, c)
        if not p:
            continue
        r = scan_chapter(p.read_text(encoding="utf-8"), c)
        chapters.append({"chapter": c, "start": r["start"], "end": r["end"],
                         "places": r["places"], "main_place": r.get("main_place")})
        all_issues += r["issues"]
        meta = d["chapters"].get(str(c), {})
        # 跨章：本章 start vs 上章 end
        if prev and r["time_points"]:
            pn, pend, pdate, pplace = prev
            cur_min = None
            m = re.match(r"(\d{2}):(\d{2})", r["start"] or "")
            if m:
                cur_min = int(m.group(1)) * 60 + int(m.group(2))
            if cur_min is not None and pend is not None and cur_min < pend:
                same_night = (meta.get("date") or "") == pdate
                if same_night:
                    all_issues.append({
                        "level": "P0", "code": "CROSS_REVERSE", "chapter": c,
                        "msg": (f"跨章时间倒退：第{pn}章结束 {fmt(pend)} "
                                f"→ 第{c}章开始 {r['start']}（同一{pdate or '夜'}）")})
                else:
                    # 2026-11-12 修：原来只看 date 字段不同就直接报 P1，
                    # 但第 2 章开头明明写了「又是一夜」，仍被报「必须点明」。
                    # 判据应是「正文有没有说」，不是「登记字段是否相同」。
                    if not _declares_new_day(p.read_text(encoding="utf-8")):
                        all_issues.append({
                            "level": "P1", "code": "CROSS_EARLIER_NEW_DAY", "chapter": c,
                            "msg": (f"第{c}章 {r['start']} 早于上章结束 {fmt(pend)}，"
                                    f"虽标了不同夜（{meta.get('date')} vs {pdate}），"
                                    f"但正文开头没点明「第二天/又一夜」，读者会以为倒退")})
            # 跨章地点（只比主场景，忽略楼内走廊移动）
            if prev and pplace and r.get("main_place") and pplace != r["main_place"]:
                all_issues.append({
                    "level": "P1", "code": "PLACE_JUMP", "chapter": c,
                    "msg": f"地点从第{pn}章「{pplace}」切到「{r['main_place']}」，须写明转场"})
        # 更新 prev
        pe = None
        m = re.match(r"(\d{2}):(\d{2})", r["end"] or "")
        if m:
            pe = int(m.group(1)) * 60 + int(m.group(2))
        prev = (c, pe, meta.get("date", ""), r.get("main_place") or "")
    p0 = [i for i in all_issues if i["level"] == "P0"]
    print(json.dumps({"ok": not p0, "chapters": chapters,
                      "p0": len(p0), "issues": all_issues},
                     ensure_ascii=False, indent=2))
    return 1 if p0 else 0


def cmd_set(a):
    d = load(a.book)
    d["chapters"][str(a.chapter)] = {
        "place": a.place or "", "cast": [x.strip() for x in (a.cast or "").split(",") if x.strip()],
        "date": a.date or "", "summary": a.summary or "",
    }
    save(a.book, d)
    print(json.dumps({"ok": True, "chapter": a.chapter,
                      "entry": d["chapters"][str(a.chapter)]}, ensure_ascii=False))
    return 0


def cmd_prev(a):
    d = load(a.book)
    e = d["chapters"].get(str(a.chapter - 1))
    p = bc.chapters_dir(a.book) / f"第{a.chapter-1:02d}章.md"
    sc = scan_chapter(p.read_text(encoding="utf-8"), a.chapter - 1) if p.exists() else {}
    print(json.dumps({"ok": True, "chapter": a.chapter - 1,
                      "meta": e or None,
                      "prev_end": sc.get("end"),
                      "prev_place": sc.get("main_place")},
                     ensure_ascii=False))
    return 0


def cmd_list(a):
    d = load(a.book)
    print(json.dumps({"ok": True, "chapters": d["chapters"]}, ensure_ascii=False, indent=2))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "check", "set", "prev", "list"):
        s = sub.add_parser(name)
        s.add_argument("--book", required=True)
        if name in ("scan", "set", "prev"):
            s.add_argument("--chapter", type=int, required=True)
        if name == "set":
            s.add_argument("--place", default="")
            s.add_argument("--cast", default="")
            s.add_argument("--date", default="")
            s.add_argument("--summary", default="")
    a = ap.parse_args()
    return {"scan": cmd_scan, "check": cmd_check, "set": cmd_set,
            "prev": cmd_prev, "list": cmd_list}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
