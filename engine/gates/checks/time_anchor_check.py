# -*- coding: utf-8 -*-
"""time_anchor_check.py — 时间锚对账（第六查，只读不修，2026-11-16）

来源：借鉴豆包《除名碑》同名工具四条检查，按本书数据模型适配。
本书适配点：
  1. 日期正则泛化——认「大同十一年·三月十八」「三月十八」等（不写死年号）
  2. 章节日期权威源 = chapter_continuity.json 的 date 字段（本书单一事实源，
     正文内不一定逐字重复写日期；这是与豆包版最大的不同）
  3. 正文取数：归档优先 + 顶层工作稿补（与 build_graphs 一致），未归档章也能查

四条检查：
  1. 章内相对指代互斥（「前几日」类 vs「昨儿/昨日」类同章并存） → P1
     （第一本书「前几日那份抄稿 vs 门房昨儿送去」就是这病）
  2. 细纲 date_in_story 与 continuity date 不一致            → P1
  3. 跨章 continuity 日期倒退                                 → P1
  4. 细纲「某某之约」类约定，正文完全没落笔                    → P1
     （第一本书第6章「三日之约」只活在细纲、正文没写就是这病）
  5. continuity 缺章                                          → P2提示

退出码：0=无P1；1=有P1；2=参数错误
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path
import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[2]))  # 01_引擎
from chapter_locator import locate as _locate  # 取稿唯一入口（C37，2026-11-26）

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / "02_书库"

REL_VAGUE = ["前几日", "前几天", "前些日子", "前些日", "几日前", "前日", "上回"]
REL_NEAR = ["昨儿", "昨日", "昨天", "昨夜", "昨晚"]

CN = {"零":0,"〇":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,
      "六":6,"七":7,"八":8,"九":9,"十":10}
# 「三月十八」「廿三」「初七」「18」都认
MD_RE = re.compile(r"(?P<m>\d{1,2}|十[一二]?|正|冬|腊|[一二三四五六七八九十]{1,3})\s*月\s*"
                   r"(?P<d>\d{1,2}|初[一二三四五六七八九十]|十[一二三四五六七八九]|"
                   r"廿[一二三四五六七八九]|卅[一二]|[一二三四五六七八九十]{1,3})")


def cn2int(s: str):
    s = s.strip()
    if s.isdigit():
        return int(s)
    if s.startswith("初"):
        return CN.get(s[1:])
    if s.startswith("廿"):
        return 20 + (CN.get(s[1:], 0) if len(s) > 1 else 0)
    if s.startswith("卅"):
        return 30 + (CN.get(s[1:], 0) if len(s) > 1 else 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return (CN.get(a, 1) if a else 1) * 10 + (CN.get(b, 0) if b else 0)
    v = 0
    for ch in s:
        if ch not in CN:
            return None
        v = v * 10 + CN[ch]
    return v


def md_key(text: str):
    """从日期串取可比较键 (月,日)；取不到返回 None。"""
    m = MD_RE.search(text or "")
    if not m:
        return None
    mo = {"正":1,"冬":11,"腊":12}.get(m.group("m")) or cn2int(m.group("m"))
    d = cn2int(m.group("d"))
    if mo and d:
        return (mo, d)
    return None


def read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def body_path(root: Path, ch: int):
    # 2026-11-23：书1 归档名带 _最终定稿，书2 不带；两种都要试
    for d in (root / "chapters/定稿归档", root / "chapters"):
        for nm in (f"第{ch:02d}章_最终定稿.md", f"第{ch:02d}章.md"):
            p = d / nm
            if p.exists():
                return p
    return None


def outline_path(root: Path, ch: int):
    d = root / "outlines"
    for p in sorted(d.glob(f"细纲_第{ch:02d}章*.md")) + sorted(d.glob(f"细纲_第{ch}章*.md")):
        if p.exists():
            return p
    return None


def declared_date(text: str):
    m = re.search(r"date_in_story\s*[:：]\s*([^\n｜|]{1,30})", text or "")
    return m.group(1).strip() if m else None


def check(root: Path, book: str, chapter: int | None) -> dict:
    issues = []
    # 2026-11-23：唯一台账在 canon/，书根镜像已废弃（回落只为旧书兼容）
    _cp = root / "canon" / "chapter_continuity.json"
    if not _cp.is_file():
        _cp = root / "chapter_continuity.json"
    cont = json.loads(read(_cp) or "{}").get("chapters", {})
    chs = sorted(int(k) for k in cont.keys() if str(k).isdigit())
    if chapter is not None:
        chs = [c for c in chs if c == chapter]
    # 未登记的章也要纳入（根目录与 定稿归档 都要扫）
    for p in (root / "chapters").rglob("第*章.md"):
        m = re.search(r"第(\d+)章", p.name)
        if m and int(m.group(1)) not in chs:
            chs.append(int(m.group(1)))
    chs = sorted(chs)

    prev_key, prev_ch = None, None
    for ch in chs:
        bp = body_path(root, ch)
        if not bp:
            continue
        body = read(bp)
        op = outline_path(root, ch)
        outline = read(op) if op else ""
        cdate = (cont.get(str(ch)) or {}).get("date", "")

        # 1. 章内相对指代互斥
        vague = [w for w in REL_VAGUE if w in body]
        near = [w for w in REL_NEAR if w in body]
        if vague and near:
            issues.append({"level":"P1","chapter":ch,"msg":
                f"章内时间指代互斥：{('、'.join(vague))} 与 {('、'.join(near))} 同章并存"
                "（须统一到同一基准或用说话人限定）"})

        # 2. 细纲声明日期 vs continuity 日期
        od = declared_date(outline)
        ok = md_key(od) if od else None
        ck = md_key(cdate) if cdate else None
        if ok and ck and ok != ck:
            issues.append({"level":"P1","chapter":ch,"msg":
                f"细纲声明「{od}」{ok} ≠ 台账日期「{cdate}」{ck} —— 细纲与台账日期不一致"})
        elif od and not ck:
            # 未归档章（顶层工作稿）缺 continuity 属流程正常：归档时才回填日期。
            # 只有已归档章缺日期才是真错（约定只活在细纲）。
            archived = (root / "chapters/定稿归档" / f"第{ch:02d}章_最终定稿.md").exists()
            if not archived:
                issues.append({"level":"P2","chapter":ch,"msg":
                    f"细纲声明「{od}」，chapter_continuity 第{ch}章无 date —— "
                    "未归档章正常，归档时须补"})
            else:
                issues.append({"level":"P1","chapter":ch,"msg":
                    f"细纲声明「{od}」，但已归档的第{ch}章 chapter_continuity 无 date —— 约定只活在细纲"})

        # 3. 跨章倒退
        if ck and prev_key and ck < prev_key:
            issues.append({"level":"P1","chapter":ch,"msg":
                f"跨章时间倒退：第{prev_ch}章{prev_key} → 第{ch}章{ck}"})
        if ck:
            prev_key, prev_ch = ck, ch

        # 4. 细纲「X之约」正文没落笔
        for m in re.finditer(r"[「『“]([^」』”]{2,12}约)[」』”]", outline):
            token = m.group(1)
            core = token.replace("之约","").replace("约","")
            if core and core not in body and token not in body:
                issues.append({"level":"P1","chapter":ch,"msg":
                    f"细纲里的「{token}」在正文没有落笔 —— 关键约定只写进细纲/台账"})

        # 5. continuity 缺章（仅当第2条没有就同一章报过，避免重复提示）
        already = any(i.get("chapter") == ch and "无 date" in i["msg"] for i in issues)
        if str(ch) not in cont and not already:
            issues.append({"level":"P2","chapter":ch,"msg":
                f"第{ch}章有正文但 chapter_continuity 未登记日期（未归档章正常，归档前须补）"})

    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {"book":book, "p0":0, "p1":p1, "p2":p2, "issues":issues, "chapters":chs}


def render(res):
    out = [f"=== 时间锚对账（第六查）· 《{res['book']}》 ===",
           f"P1: {res['p1']}  P2: {res['p2']}  扫描章: {res['chapters'] or '无'}", "--- P1 ---"]
    rows = [i for i in res["issues"] if i["level"]=="P1"]
    out.append("无" if not rows else "")
    for i in rows:
        out.append(f"[第{i['chapter']}章] {i['msg']}")
    out.append("--- P2 ---")
    rows2 = [i for i in res["issues"] if i["level"]=="P2"]
    out.append("无" if not rows2 else "")
    for i in rows2:
        out.append(f"[第{i['chapter']}章] {i['msg']}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="时间锚对账（第六查，只读）")
    ap.add_argument("--book", default="")
    ap.add_argument("--chapter", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    book = a.book.strip()
    if not book:
        try:
            import book_context as bc
            book = bc.active_book()
        except Exception:
            pass
    if not book:
        print("ERROR: 未指定 --book 且无法确定活动书", file=sys.stderr)
        return 2
    root = LIB / book
    if not root.is_dir():
        print(f"ERROR: 书库不存在 {root}", file=sys.stderr)
        return 2
    if a.chapter:
        # 2026-11-26 C37：取稿走统一入口
        if _locate(root, a.chapter) is None:
            from _chapter_guard import missing
            return missing(book, a.chapter, "time_anchor 无本章正文，日期锚无从核对")
    res = check(root, book, a.chapter)
    print(json.dumps(res, ensure_ascii=False, indent=1) if a.json else render(res))
    return 1 if res["p1"] else 0


if __name__ == "__main__":
    sys.exit(main())
