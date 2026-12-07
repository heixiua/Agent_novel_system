# -*- coding: utf-8 -*-
"""expand_dup_check.py — 扩写防复述（作家扩写/补字数后必跑）

用户诊断（2026-11-16）：「作家每次都会写重复的内容……因为作家写作品经常字数不够，
然后重新补充，这样导致了内容重叠」。

数据支撑：连续 6 章、每章都出现同类重复（第1章推名录三遍、第2章补主语叠句、
第3章垂着眼两次、第4章顾家孤立两句、第5章引号混用、第6章手指按账册两次+清单三遍）。
根因不是文笔，是**扩写时把已有信息换个说法又讲一遍来凑字数**。

本工具与 return_fix_check 的分工：
- return_fix_check：查「改错/写坏」的残留（翻案腔/认知动词/引号/重复起句），通用。
- 本工具：专查「扩写凑字数」造成的**信息重复**，按"同一事实说了几遍"判，比 8-gram 更贴语义：
    ① 同一实体+同一动作 在章内出现 ≥2 次（换主语指代也算）
    ② 同一数字/清单/条目 被展开 ≥2 次（如三条记载列三遍）
    ③ 同一结论/判断句 的近义复述 ≥3 次（如"什么都没有"说三遍）
    ④ 新增段落与已有段落的**信息重合度**（n-gram 覆盖率），用于扩写后自查

用法：
  python 01_代码/tool_scripts/expand_dup_check.py --book <书名> --chapter N
  python 01_代码/tool_scripts/expand_dup_check.py --book <书名> --chapter N --base <扩写前备份>
退出码：0 = 无 P1；1 = 有 P1（须先清再交复检）；2 = 参数错。只读，不改文件。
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
sys.path.insert(0, str(ROOT / "01_引擎" / "gates" / "checks"))


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8") if p.exists() else ""


def paras(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text)
            if p.strip() and not p.strip().startswith("#") and p.strip() != "---"]


def narr(p: str) -> str:
    """去掉对话，只留叙述。"""
    return re.sub(r"“[^”]*”", "", p).strip()


# ① 动作重复：同一动作短语（动+宾），不论主语
# 只匹配「手部动作 + 具体宾语 + 动词 + 了一下」这类可辨识的动作复写；
# 「停了一下」「站了一会儿」这类通用短语不列入（验证发现会大量误报）。
ACTION_PAT = re.compile(
    r"(?:手指|手|掌|指节|拇指|指尖)[^。，]{0,8}?"
    r"(?:在|往|把)[^。，]{0,10}?"
    r"(?:按|压|敲|抵|蹭|磨|点|叩)(?:了)?一下")

# ② 清单/数字展开：同一组条目被反复罗列
ENUM_HINT = re.compile(r"(一是|二是|三是|春[：:，]|夏[：:，]|秋[：:，]|冬[：:，]|其一|其二)")

# ③ 结论复述：空/无 类判断
NEG_CONCL = re.compile(r"(什么都没有|一条都没有|没有了|干净得像|什么都没写|空着|一条不剩)")


def check(text: str, base_text: str = "") -> dict:
    ps = [p for p in paras(text) if p != "---"]
    ns = [narr(p) for p in ps]
    ns = [x for x in ns if len(x) >= 6]
    issues: list[dict] = []

    # ① 动作重复（同章）
    acts: dict[str, list[int]] = {}
    for i, x in enumerate(ns):
        for m in ACTION_PAT.finditer(x):
            k = re.sub(r"\s", "", m.group(0))
            acts.setdefault(k, []).append(i)
    for k, v in acts.items():
        if len(v) >= 2:
            issues.append({"level": "P1", "type": "动作重复",
                           "detail": f"「{k}」在 {len(v)} 个段落出现（段号 {[i+1 for i in v]}）"
                                     f"——扩写时换个主语又写一遍",
                           "paras": [i + 1 for i in v]})

    # ② 清单反复罗列：不能只看「有几个标记」，要比「条目内容是否重复」
    #   验证发现：段43「三条记载」+ 段45「逐季筛查」是正常结构（一次列出、一次对照），
    #   只看标记数会误报。改为：比较各段条目里的实词重合率，>60% 才算同一组被罗列多遍。
    enum_paras = [i for i, x in enumerate(ns) if len(ENUM_HINT.findall(x)) >= 2]
    if len(enum_paras) >= 2:
        def items(x):
            parts = re.split(r"[，。；：]", x)
            return {re.sub(r"[^\u4e00-\u9fff]", "", q) for q in parts
                    if len(re.sub(r"[^\u4e00-\u9fff]", "", q)) >= 2}
        hit = []
        for a_i in range(len(enum_paras)):
            for b_i in range(a_i + 1, len(enum_paras)):
                A = items(ns[enum_paras[a_i]]); B = items(ns[enum_paras[b_i]])
                if A and B:
                    ov = len(A & B) / min(len(A), len(B))
                    if ov > 0.6:
                        hit.append((enum_paras[a_i] + 1, enum_paras[b_i] + 1, round(ov * 100)))
        if hit:
            issues.append({"level": "P1", "type": "清单重复展开",
                           "detail": f"同一组条目被罗列多遍（条目重合>60%）："
                                     + "；".join(f"段{a}↔段{b} 重合{c}%" for a, b, c in hit),
                           "paras": None})

    # ③ 结论近义复述
    # 结论复述：必须分布在 ≥2 个不同段落才算「说多遍」。
    # 验证发现：同一段内出现 3 次（如「一条都没有/一条不剩/干净得像」同段连用）
    # 是正常的语气递进，不是复述，会误报。
    neg = [(i, m.group(0)) for i, x in enumerate(ns) for m in NEG_CONCL.finditer(x)]
    neg_paras = sorted({i for i, _ in neg})
    if len(neg) >= 3 and len(neg_paras) >= 2:
        issues.append({"level": "P1", "type": "结论复述",
                       "detail": f"「空/无」类结论句出现 {len(neg)} 次、分布在 {len(neg_paras)} 段"
                                 f"（段号 {[i+1 for i in neg_paras]}）——同一结论跨段说多遍",
                       "paras": [i + 1 for i in neg_paras]})

    # ④ 扩写重合度（与 base 比）
    base_cover = None
    if base_text:
        def grams(t: str, n=12):
            s = re.sub(r"[^\u4e00-\u9fff]", "", t)
            return {s[i:i+n] for i in range(len(s) - n + 1)}
        g_new, g_base = grams(text), grams(base_text)
        if g_new:
            # 新稿有多少 12-gram 在原稿里已存在 = 重复度
            overlap = len(g_new & g_base) / len(g_new)
            base_cover = round(overlap * 100, 1)
            # 注意：.bak 是「覆盖式备份」，可能是改写后的版本，不一定是扩写前稿。
            # 只有显式传入真实扩写前稿时才作为 P1 依据；否则仅作参考数值，不判错。
            if overlap > 0.90:
                issues.append({"level": "P1", "type": "扩写重复度",
                               "detail": f"与传入的基准稿相比 {base_cover}% 内容相同"
                                         f"（>90%：几乎没加新信息，可能只是换说法）"})

    # 同章 8-gram 跨段重复（兜底）
    gram8: dict[str, set] = {}
    for i, x in enumerate(ns):
        s = re.sub(r"[^\u4e00-\u9fff]", "", x)
        for k in range(len(s) - 7):
            gram8.setdefault(s[k:k+8], set()).add(i)
    # 跨段 8-gram：单处重合且两段相隔很远时，可能是「意象呼应」（范式要求），不是复述。
    # 收紧：a) 同一 gram 出现在 ≥3 段，或 b) 有 ≥2 个不同 gram 重合，且段间隔 <30 才判。
    d8 = {g: v for g, v in gram8.items() if len(v) >= 2}
    real = {}
    for g, v in d8.items():
        vs = sorted(v)
        close = vs[-1] - vs[0] < 30
        if len(v) >= 3 or close:
            real[g] = v
    if len(real) >= 2 or any(len(v) >= 3 for v in real.values()):
        top = sorted(real.items(), key=lambda x: -len(x[1]))[:3]
        issues.append({"level": "P1", "type": "跨段重复",
                       "detail": f"{len(real)} 个 8-gram 跨段重复（已排除远距离意象呼应），例："
                                 + "；".join(f"「{g}」在{[i+1 for i in v]}段" for g, v in top),
                       "paras": None})

    p1 = sum(1 for i in issues if i["level"] == "P1")
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    return {"p0": 0, "p1": p1, "p2": 0, "passed": p1 == 0,
            "cjk": cjk, "base_overlap": base_cover, "issues": issues}


def main() -> int:
    ap = argparse.ArgumentParser(description="扩写防复述（只读）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--base", default="", help="扩写前备份路径（可选，用于重合度）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    bd = PATHS.library / a.book / "chapters"
    # 2026-11-26 C37：取稿走统一入口（原来自己拼 根部/归档/旧后缀）
    p = _locate(a.book, a.chapter)
    if p is None:
        p = bd / f"第{a.chapter:02d}章.md"   # 仅用于下面的报错文案
    if not p.exists():
        print(f"ERROR: 找不到第{a.chapter}章", file=sys.stderr); return 2

    base = _read(Path(a.base)) if a.base else ""
    res = check(_read(p), base)
    res["chapter"] = a.chapter
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"=== 扩写防复述 · 第{a.chapter}章 · {p.name} ===")
        print(f"P1: {res['p1']}　结论: {'可交复检' if res['passed'] else '有信息重复，先清再交'}")
        if res["base_overlap"] is not None:
            print(f"与扩写前重合度: {res['base_overlap']}%")
        for i in res["issues"]:
            print(f"  [P1] {i['type']}: {i['detail']}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
