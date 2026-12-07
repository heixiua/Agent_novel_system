# -*- coding: utf-8 -*-
"""返修补笔自查工具（作家返修完、交质检复检前必跑）

起因（2026-11-15）：连续两章（第3、4章）作家按质检意见「补主语/补动作/补钩子」
时，新句与旧句没对齐，质检复检各吐出 4 处 P1：
  第3章：跨分隔线重复起句「〈主角〉垂着眼」×2、「没有讲价的余地」说两遍
  第4章：「昨夜」凭空多一夜、动作倒置、两次「把笔搁」、主语硬、翻案腔、
        认知动词「想起」、数字「五个字」错
根因同类：insertion residue（补笔插入残留）。world_check 查单章文字规则、
consistency_gate 查跨文件一致性，都查不到「同一动作写两遍」「补句和上文时序冲突」。

本工具只查这几类「机器能判、人眼易漏」的残留，不重复 world_check 的职责：
  1. 重复起句（相邻段落同一主语+同一动作）
  2. 同章重复断言/短语（≥8字短语出现≥2次，排除常见功能词）
  3. 翻案腔「不是A，是B」「不是A，这是B」
  4. 认知动词（他想起/意识到/明白了/心中涌起 → 应外化为动作）
  5. 引号逐行配对（奇偶校验）
  6. 半角标点 / 直角引号 / 乱码
  7. 数字指代自校验：「这N个字」与引号内实际中文字数是否相符
  8. 时间指代词（昨夜/昨日/前日）与 continuity 的 date_in_story 对齐提示
     ——只提示，不自动判错（需人判是否跨日）

用法：
  python 01_代码/tool_scripts/return_fix_check.py --book <书名> --chapter N
  python 01_代码/tool_scripts/return_fix_check.py --file <章文件> --chapter N
退出码：0 = 无 P1；1 = 有 P1（须先清再交复检）；2 = 参数/文件错
只读，不改任何文件。
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402

import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[2]))  # 01_引擎
from chapter_locator import locate as _locate  # 取稿唯一入口（C37，2026-11-26）

ROOT = Path(__file__).resolve().parents[3]


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()
            and not p.strip().startswith("#") and p.strip() != "---"]


def load_subjects(book: str = "") -> list[str]:
    """从当前书 characters.json 读人物名，不写死任何书名/主角。

    多书复用：第二本书只要有自己的 characters.json，重复起句检查自动适配。
    读不到时退回通用代词，绝不因台账缺失而报错。
    """
    names: list[str] = []
    if book:
        # 2026-11-24：canon 为真源，书根是过期镜像（无 tier/debut）
        p = PATHS.library / book / "canon" / "characters.json"
        if not p.is_file():
            p = PATHS.library / book / "characters.json"
        try:
            d = json.loads(read(p))
            items = d.get("characters", d) if isinstance(d, dict) else d
            for c in items:
                if isinstance(c, dict):
                    n = c.get("id") or c.get("name") or c.get("character")
                    if n and isinstance(n, str) and 1 <= len(n) <= 6 and n not in names:
                        names.append(n)
        except Exception:
            pass
    # 通用代词兜底（任何书都有）
    for n in ("他", "她"):
        if n not in names:
            names.append(n)
    return names


def _subj_action(p: str, subjects: list[str] | None = None) -> str | None:
    """提取段首「主语+动作」指纹，用于查重复起句。人物名来自当前书台账。"""
    subs = subjects or ["他", "她"]
    pat = ("^(" + "|".join(re.escape(s) for s in subs) + r")\s*"
           r"(垂着眼|抬眼|低下头|站住|抬头|没有抬头|把笔搁|"
           r"伸手|看着|听着|站着|坐着|转身|停住)")
    m = re.match(pat, p)
    if not m:
        return None
    return m.group(1) + m.group(2)


def check(text: str, chapter: int, continuity_date: str = "", subjects: list[str] | None = None) -> dict:
    issues: list[dict] = []
    paras = paragraphs(text)

    # 1) 相邻段落重复起句
    for i in range(len(paras) - 1):
        a = _subj_action(paras[i], subjects)
        b = _subj_action(paras[i + 1], subjects)
        if a and a == b:
            issues.append({"level": "P1", "type": "重复起句",
                           "detail": f"相邻两段均以「{a}」起句（补主语时插入残留）",
                           "para": i + 1})

    # 2) 同章重复断言（≥8字整句出现≥2次；含逗号也计入，只要不是纯功能词）
    seen: dict[str, int] = {}
    for p in paras:
        for s in re.split(r"[。！？；]", p):
            s = s.strip()
            if 8 <= len(s) <= 30 and len(re.findall(r"[\u4e00-\u9fff]", s)) >= 6:
                seen[s] = seen.get(s, 0) + 1
    for s, n in seen.items():
        if n >= 2:
            issues.append({"level": "P1", "type": "重复断言",
                           "detail": f"「{s}」出现 {n} 次", "para": None})

    # 3) 翻案腔（含「这是」变体）
    fan = re.compile(r"不是.{1,20}[，,]\s*(?:而是|是|这是|那是)")
    for i, p in enumerate(paras, 1):
        for m in fan.finditer(p):
            issues.append({"level": "P1", "type": "翻案腔",
                           "detail": f"「{m.group(0)[:30]}」——去掉先立误解再推翻的结构",
                           "para": i})

    # 4) 认知动词
    cog = ["他想起", "才想起", "忽然想起", "他意识到", "他明白了",
           "心中涌起", "涌起一股", "这才明白", "这才意识到"]
    for i, p in enumerate(paras, 1):
        for w in cog:
            if w in p:
                issues.append({"level": "P1", "type": "认知动词",
                               "detail": f"「{w}」应外化为看得见的动作", "para": i})

    # 5) 引号逐行配对
    lines = text.splitlines()
    for ln, l in enumerate(lines, 1):
        if l.count('"') % 2 or l.count("“") != l.count("”"):
            issues.append({"level": "P1", "type": "引号未配对",
                           "detail": f"第 {ln} 行引号奇偶不符：{l[:40]}", "para": None})

    # 6) 标点 / 乱码
    if re.search(r"[\u4e00-\u9fff][,?!;:]", text):
        issues.append({"level": "P1", "type": "半角标点",
                       "detail": "中文语境出现半角标点", "para": None})
    if "「" in text or "」" in text:
        issues.append({"level": "P1", "type": "直角引号",
                       "detail": "本书禁直角引号，须用弯引号", "para": None})
    if "\ufffd" in text:
        issues.append({"level": "P0", "type": "乱码", "detail": "U+FFFD", "para": None})

    # 7) 「这N个字」数字指代 —— 降为 P2 提示（不自动判错）
    #    实测教训：「这七个字」指角色分两次说的对答，合计七字；
    #    合计 7 字；但 120 字窗口会把前文无关引文（「格式不必照足」等）也算进来，
    #    机器无法可靠判定指代边界。硬判 P1 会误伤干净稿，故只提示、由人确认。
    for m in re.finditer(r"这([一二三四五六七八九十两\d]+)个字", text):
        cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
              "七": 7, "八": 8, "九": 9, "十": 10, "两": 2}.get(m.group(1))
        if cn is None:
            try:
                cn = int(m.group(1))
            except ValueError:
                continue
        before = text[max(0, m.start() - 120):m.start()]
        quotes = re.findall(r'[“"]([^”"]{1,30})[”"]', before)
        if quotes:
            lens = [len(re.findall(r"[\u4e00-\u9fff]", q)) for q in quotes]
            issues.append({"level": "P2", "type": "数字指代提示",
                           "detail": f"写「这{m.group(1)}个字」，就近引文字数 {lens}"
                                     f"（合计{sum(lens)}）——请人工核对是否相符"
                                     "（分两次说的对答要合并算）",
                           "para": None})

    # 8) 时间指代词提示（只提示，不自动判错）
    for w in ["昨夜", "昨日", "前日", "那天夜里"]:
        if w in text:
            issues.append({"level": "P2", "type": "时间指代提示",
                           "detail": f"出现「{w}」——请确认是否跨日；同日承接应写「方才/傍晚」"
                                     + (f"（本章 continuity date={continuity_date}）" if continuity_date else ""),
                           "para": None})
            break

    p1 = sum(1 for i in issues if i["level"] == "P1")
    p0 = sum(1 for i in issues if i["level"] == "P0")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {"chapter": chapter, "p0": p0, "p1": p1, "p2": p2,
            "passed": p0 == 0 and p1 == 0, "issues": issues}


def main() -> int:
    ap = argparse.ArgumentParser(description="返修补笔自查（只读）")
    ap.add_argument("--book", default="")
    ap.add_argument("--chapter", type=int, default=0)
    ap.add_argument("--file", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.file:
        p = Path(a.file)
    else:
        if not a.book or not a.chapter:
            print("ERROR: 需 --book + --chapter，或 --file", file=sys.stderr)
            return 2
        # 2026-11-26 C37：取稿走统一入口（原来自己拼三处路径，章目录稿看不见）
        p = _locate(a.book, a.chapter)
        if p is None:
            bd = PATHS.library / a.book / "chapters"
            p = bd / f"第{a.chapter:02d}章.md"   # 只用于下面的报错文案
    if not p.exists():
        print(f"ERROR: 文件不存在 {p}", file=sys.stderr)
        return 2

    cdate = ""
    if a.book:
        try:
            # 2026-11-23：唯一台账在 canon/，书根镜像已废弃
            cc = json.loads(read(PATHS.library / a.book / "canon" / "chapter_continuity.json"))
            cdate = (cc.get("chapters", {}).get(str(a.chapter), {}) or {}).get("date", "")
        except Exception:
            pass

    subjects = load_subjects(a.book)
    res = check(read(p), a.chapter, cdate, subjects)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"=== 返修补笔自查 · 第{a.chapter}章 · {p.name} ===")
        print(f"P0: {res['p0']}  P1: {res['p1']}  P2: {res['p2']}  "
              f"结论: {'可交复检' if res['passed'] else '须先清 P1 再交复检'}")
        for i in res["issues"]:
            loc = f"段{i['para']} " if i.get("para") else ""
            print(f"  [{i['level']}] {i['type']} {loc}{i['detail']}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
