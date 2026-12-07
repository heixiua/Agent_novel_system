"""
可读性配平 · 第七查（2026-11-17 新建）

为什么要有它：
    第 1 章定稿版被用户当场判「写的很烂」。六查全绿、三轮质检全过，因为它们查的都是
    「内部一致性」——声纹、意象、入账、算不算法得平。**没有一条查「读者会不会往下读」**。
    实测第 1 章：行 159，其中对话行 124（78%）、≤8 字的行 84（53%）、平均段 16.8 汉字。
    它不是小说，是一份用四字对答写成的剧本。这个病机器完全看得见，只是没人让它看。

四条判据（都针对「叙述被对答挤掉」这一个病，不判风格）：
    P1-1 对话行占比 > 55%      —— 章内没有叙述块，读者只能听人对答
    P1-2 平均段汉字 < 25       —— 段碎到没有场景，镜头切得比情节快
    P1-3 ≤8 字的行占比 > 40%   —— 电报体
    P1-4 全章 ≥60 汉字的叙述段 < 3 处 —— 缺骨架：小说靠叙述块承重，不靠对答
    P2   连续 ≤6 字的行 ≥ 5    —— 提示（短句体例允许，但要有一口气说完的地方）

阈值可用 rules.json 的 `readability` 键覆盖（书名不同体例不同，但**不许为了过而调**）。

用法：
    python 01_代码/tool_scripts/readability_check.py --book <书名> --chapter 3
    python ... --file <绝对路径>
退出码：0 无 P1 / 1 有 P1 / 2 路径错
"""
from __future__ import annotations
import argparse, json, re, sys, statistics
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_settings as bs   # 字数唯一口径：bs.body_lines / bs.count_hanzi
import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[2]))
from chapter_locator import locate as _locate  # 取稿唯一入口（C37，2026-11-26）

ROOT = Path(__file__).resolve().parents[3]

DEFAULT = {
    "台词句占比上限": 0.50,     # 引号组数 / 总句数（按 。！？ 切）
    "台词句占比下限": 0.12,     # 2026-11-18 裁决3：原 0.30 与十三查「对答墙」硬互斥——
                                # 一边压短答一边要求台词量，物理上无解（第1章 33% 只差 3 个点就翻红）。
                                # 下限只抓「几乎没有对白」的极端；防转述的职责交给下面的「转述腔」。
    "转述腔上限": 6,            # 「他说，…」「她问，…」式二手转述，≥该数报 P1
    "平均段中位下限": 20,   # 2026-11-24 出资人定：按中位判（≥20）。原「均值≥25」口径与神作实测（均值31-59/中位21-32）对不齐，短段密的历史文被误杀
    "短行占比上限": 0.40,      # ≤8 汉字的行
    "短行字数": 8,
    "叙述段字数下限": 60,      # 不含引号的段，且 ≥60 汉字算一个「骨架段」
    "叙述段最少": 5,           # 2026-11-17 与范式 §六-21／§九-14 对齐（原为 3，两个事实源不许两个数）
    "连续短行提示": 5,         # 连续 ≤6 汉字行，≥5 报 P2
    "连续短行字数": 6,
    "单段引号上限": 3,         # 单段 ≥3 个引号组 = 对答墙（把 40 句对答压进 1 段以绕开行占比）
    "单段汉字上限": 120,       # 手机一屏 ~60–80 字，超过就是墙
}


def cjk(s: str) -> int:
    return len(re.findall(r"[一-鿿]", s))


def _resolve(bd: Path, n: int) -> Path | None:
    # 2026-11-26 C37：取稿走统一入口
    for c in filter(None, [_locate(bd, n)]):
        if c.exists():
            return c
    return None


def check(text: str, cfg: dict | None = None) -> dict:
    c = dict(DEFAULT)
    if cfg:
        for k, v in cfg.items():
            if k in c and isinstance(v, (int, float)):
                c[k] = v
    rows = bs.body_lines(text)
    total = bs.count_hanzi(text)
    issues = []
    if not rows or total < 100:
        return {"p1": 0, "p2": 0, "cjk": total, "issues": [], "stat": {}}

    dial = [r for r in rows if "“" in r or "”" in r]
    d_ratio = len(dial) / len(rows)
    short_n = c["短行字数"]
    shortr = [r for r in rows if cjk(r) <= short_n]
    s_ratio = len(shortr) / len(rows)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text)
             if p.strip() and not p.strip().startswith("#")
             and not p.strip().startswith("写作元信息")]
    avg_para = total / len(paras) if paras else 0
    med_para = statistics.median([cjk(p) for p in paras]) if paras else 0
    blocks = [p for p in paras if "“" not in p and cjk(p) >= c["叙述段字数下限"]]

    # 台词句占比：按「引号组数 / 总句数」算，不看行——按行算会被「把对答压进一段」绕过去。
    quotes = text.count("“")
    sents = [s for s in re.split(r"[。！？]", text) if cjk(s) >= 1]
    q_ratio = quotes / len(sents) if sents else 0
    # 对答墙 / 超长段：单段内塞多少个引号组、多少字
    walls = []
    for i, p in enumerate(paras, 1):
        qn = p.count("“")
        if qn >= c["单段引号上限"]:
            walls.append((i, qn, cjk(p), "对答墙"))
        elif cjk(p) > c["单段汉字上限"]:
            walls.append((i, qn, cjk(p), "超长段"))

    run = best = 0
    lim = c["连续短行字数"]
    for r in rows:
        run = run + 1 if cjk(r) <= lim else 0
        best = max(best, run)

    if q_ratio > c["台词句占比上限"]:
        issues.append({"level": "P1", "msg": (
            f"台词句占 {q_ratio:.0%}（上限 {c['台词句占比上限']:.0%}）：{quotes} 个引号组 / {len(sents)} 句，"
            "情节靠人嘴推进，叙述只做夹缝。把其中一半对答改写成叙述（谁做了什么、东西怎么变）")})
    # 下限：没有下限，作家会把对白全改成「他说…师父说…」来压上限——那不是改好，是把声纹抽干
    if q_ratio < c["台词句占比下限"]:
        issues.append({"level": "P1", "msg": (
            f"台词句只占 {q_ratio:.0%}（下限 {c['台词句占比下限']:.0%}）：{quotes} 个引号组 / {len(sents)} 句，"
            "对白被抽成二手转述，最锋利的交锋变成「他说」「师父说」，本书唯一特色（声纹）被磨平。"
            "该直陈的对白必须直陈——压指标不是把人物嘴封上")})
    # 转述腔：`他说，…` `她问，…` 这类把台词折进叙述句式
    tell = len(re.findall(r"[说问][，,]\s*(?!“)", text))
    if tell >= c["转述腔上限"]:
        issues.append({"level": "P1", "msg": (
            f"转述腔 {tell} 处（上限 {c['转述腔上限']}）：大量「说，」「问，」把对白折进叙述，"
            "读者听到的是叙述者在转述，不是人物在说话。改成直陈对白，或用动作代替说话")})
    if med_para < c["平均段中位下限"]:
        issues.append({"level": "P1", "msg": (
            f"段长中位 {med_para:.1f} 汉字（下限 {c['平均段中位下限']}，均值 {avg_para:.1f}）：{len(paras)} 段撑 {total} 字，"
            "镜头切得比情节快，读者来不及在任何一个地方站住")})
    if s_ratio > c["短行占比上限"]:
        issues.append({"level": "P1", "msg": (
            f"≤{short_n} 字的行占 {s_ratio:.0%}（上限 {c['短行占比上限']:.0%}）：电报体，"
            "把「断字锤句」用成了全章语速")})
    if len(blocks) < c["叙述段最少"]:
        issues.append({"level": "P1", "msg": (
            f"≥{c['叙述段字数下限']} 汉字的叙述段只有 {len(blocks)} 处（至少 {c['叙述段最少']}）："
            "缺骨架。小说靠叙述块承重，靠对答只能承短篇")})
    if walls:
        det = "；".join(f"段{i} {qn} 组/{cj} 字（{kind}）" for i, qn, cj, kind in walls[:6])
        issues.append({"level": "P1", "msg": (
            f"{len(walls)} 段是墙：{det}。"
            "对答压进同一段，是把「剧本化」藏起来而不是改掉——每个说话轮次独立成段，"
            f"单段 ≤{c['单段汉字上限']} 汉字、≤{c['单段引号上限']-1} 个引号组（手机一屏只放得下 60–80 字）")})
    if best >= c["连续短行提示"]:
        issues.append({"level": "P2", "msg": (
            f"最长连续 {best} 行都 ≤{lim} 字：短句是本书体例，但要留一口气说完的地方")})

    stat = {"行": len(rows), "汉字": total, "台词句占比": round(q_ratio, 3),
            "对话行占比(旧口径)": round(d_ratio, 3),
            "平均段汉字": round(avg_para, 1), "段长中位": round(med_para, 1), "短行占比": round(s_ratio, 3),
            "叙述块": len(blocks), "墙段": len(walls), "最长连续短行": best}
    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {"p1": p1, "p2": p2, "cjk": total, "issues": issues, "stat": stat}


def main() -> int:
    ap = argparse.ArgumentParser(description="可读性配平（只读）")
    ap.add_argument("--book", default="")
    ap.add_argument("--chapter", type=int, default=None)
    ap.add_argument("--file", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    book = a.book
    if not book and not a.file:
        ab = ROOT / "active_book.json"
        if ab.exists():
            book = json.loads(ab.read_text(encoding="utf-8")).get("active_book", "")
    if a.file:
        p = Path(a.file)
        if not p.exists():
            print(f"ERROR: 文件不存在：{p}", file=sys.stderr); return 2
    else:
        bd = PATHS.library / book / "chapters"
        if a.chapter is None:
            print("ERROR: 需要 --chapter 或 --file", file=sys.stderr); return 2
        p = _resolve(bd, a.chapter)
        if p is None:
            print(f"ERROR: 找不到第{a.chapter}章", file=sys.stderr); return 2

    cfg = None
    rp = PATHS.library / book / "canon" / "rules.json"
    if rp.exists():
        try:
            cfg = json.loads(rp.read_text(encoding="utf-8")).get("readability")
        except Exception:
            cfg = None

    res = check(p.read_text(encoding="utf-8"), cfg)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"=== 可读性配平 · {p.name} ===")
        st = res["stat"]
        if not st:
            print(f"样本过短（{res['cjk']} 汉字），不判")
            return 0
        print(f"汉字 {st['汉字']}｜行 {st['行']}｜台词句 {st['台词句占比']:.0%}（旧口径对话行 {st['对话行占比(旧口径)']:.0%}）｜"
              f"平均段 {st['平均段汉字']}｜短行 {st['短行占比']:.0%}｜叙述块 {st['叙述块']}｜墙段 {st['墙段']}")
        print(f"P1: {res['p1']}  P2: {res['p2']}　结论: "
              f"{'可放行' if res['p1'] == 0 else '剧本化，不是小说，先改再送'}")
        for i in res["issues"]:
            print(f"  [{i['level']}] {i['msg']}")
    return 0 if res["p1"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
