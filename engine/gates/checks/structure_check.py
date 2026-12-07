#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""信息承担结构检查（第十三查 · 对应《手法硬约束_信息承担.md》）

起因：豆包对比诊断——差距不在文笔，在「信息由谁承担」。

## 2026-11-18 重大修订：S1 降级，不再是红线

原判据 S1「对白起首行 ≤25%」与 `world_check` 的「对白占比 ≥25%」**数学互斥**：
「以引号起首」是「含对白」的子集，两条件联立后唯一可行解是让部分对白
不以引号起首——即必须写成「他说：“……”」。这逼得第1章连改 8 轮，
作家每轮的做法都是这两个矛盾指标下的唯一数学解，而总控两次误判为"绕指标"。

用户裁决（2026-11-18）：**砍掉 S1 红线。**
理由：该指标号称要抓"两个人互相讲课"，但讲课写成「他说：“…”」照样是讲课，
测不出来；而它可被纯排版绕过，是坏指标。

**替代判据（绕不过的）**：遮住全章对白，看核心设定还剩几项。
本章实测定稿：改前 4/12 → 改后 8/12。此为人工判据，不强行做成工具
（曾尝试做成工具，V3 判据 8/8 章误报，已废弃，见 06_archive/scene_check_未校准_2026-11-18.py）。

本查现在的定位：**只报数，不设红线**，除以下两条仍然硬：
  S2 叙述判断词密度（红线 ≤8 处/章）——"很/像/知道/觉得/明白/意识到"
  S3 数字链（≥1 组能推出目标）——钱/文/日/斤/户 的连续计算
  S4 章末钩子（末2句须含具体量或动作，不得纯氛围句）
  S1  对白起首行占比 —— **仅供参考，不作为拦阻依据**
  S1b 空壳标签段数（只剩"XX说："）—— 参考，提示"是否在用标签绕指标"
只报不阻塞（exit 恒 0），命中与否由总控/质检人眼判定。
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402
BOOKS = PATHS.library
CN = re.compile(r"[\u4e00-\u9fff]")

# S2 语义性判断词（只统计"以叙述代演"的那类；程度副词"很轻/很深"、比喻"像砂纸"不算）
# 校准依据：第1章实测 18 个命中里，真正属于"叙述下判断"的只有「沈砚知道」1 处，
# 其余"很轻/很深/像在数什么/像砂纸磨过"都是具体描写，不该报。
JUDGE = [
    "知道", "明白了", "意识到", "觉得", "感到", "心中", "心里想",
    "不忍", "忍不住", "不由得", "不禁", "仿佛明白", "似乎明白",
]
# 「像」只在"像+抽象名词/判断"时报，具体物象比喻不报
ABSTRACT_LIKE = re.compile(r"像(?:是)?[^，。；！？]{0,6}?(?:命运|注定|世界|人生|深渊|梦|幻觉|有什么|某种|一切)")
# S3 数字单位（能构成"目标/差距"的量）
NUM_UNIT = re.compile(r"[0-9０-９]+|[一二三四五六七八九十百千万两]{1,4}(?:文|两|钱|日|天|斤|户|枚|成|斗|石|匹)")
# S4 氛围句特征（章末若是纯氛围，判不合格）
MOOD = ["日头", "天色", "风", "云", "光", "影子", "暮色", "夜色", "凉", "暖"]


def body_and_quotes(t: str):
    quotes = re.findall(r"“([^”]*)”", t)
    body = re.sub(r"“[^”]*”", "", t)
    return body, quotes


# 2026-11-18 增：识别「只剩说话人标签」的空壳段。
#
# 起因（第1章实测）：把 “……” 改写成 「裴县令说：“……”」 之后，
# 该段不再以引号起首，S1 对白起首比从 36% 掉到 10%，
# 但含引号段落只从 59 减到 55——**指标被改写，结构没动**。
# structure_check 把它当普通叙述段计数，等于奖励这种写法。
SHELL = re.compile(
    r"^(?:沈砚|裴县令|吴掌柜|顾阿绫|他|她|师爷|王劭|陈阿满|皂隶|门房|老书商)"
    r"(?:说|问|答|道|喊|念|应|表示)?"
    r"(?:得快|得很短|得很慢|得很快|了一声|了一句)?"
    r"(?:[:：，,。、]|\s)*$"
)


def is_shell(line: str) -> bool:
    """该段去掉引号内容后，是否只剩"谁说了话"这个标签（无独立信息）"""
    s = re.sub(r"“[^”]*”", "", line).strip()
    s = s.strip("：:，,。、 \t")
    if not s:
        return True                      # 纯对白（本来就是对白段，不算壳）
    return bool(SHELL.match(s.strip()))


def check_one(p: Path):
    t = p.read_text(encoding="utf-8")
    lines = [l.strip() for l in t.split("\n") if l.strip() and not l.strip().startswith("#")]
    total = len(lines) or 1
    dlg_lines = sum(1 for l in lines if l.startswith("“"))
    # 空壳段（只剩"裴县令说："）既不算叙述、也不该算作了信息承担
    shells = [l for l in lines
              if "“" in l and not l.startswith("“") and is_shell(l)]
    shell_n = len(shells)
    # S1 两种口径都报：
    #   dlg_start_raw = 字面口径（以引号起首的段占比，历史口径，可对比）
    #   dlg_start     = 修正口径（字面 + 空壳一起算作"这段在说话"）
    # 修正口径才能防"把引语改成他说："这种指标改写。
    dlg_start_raw = dlg_lines / total * 100
    dlg_start = (dlg_lines + shell_n) / total * 100
    body, quotes = body_and_quotes(t)
    cn_all = len(CN.findall(t))
    dlg_cn = sum(len(CN.findall(q)) for q in quotes)
    judge_hits = [(w, body.count(w)) for w in JUDGE if w in body]
    judge_total = sum(n for _, n in judge_hits)
    like_abstract = len(ABSTRACT_LIKE.findall(body))
    judge_total += like_abstract
    if like_abstract:
        judge_hits.append(("像+抽象", like_abstract))
    nums = NUM_UNIT.findall(t)
    # 数字链：同段内 ≥2 个数字，且该段有「目标/差距」语境。
    #
    # 校准史（三次，都是为了不再发假绿灯）：
    #   v1（初版）：同段≥2个数字即算 → 第1章靠"工钱一日一结…三天前"就通过，
    #              第2章靠判词刑名"杖一百徒二年"就通过。判据失效。
    #   v2（过紧）：只认金额单位（文两钱贯石斗斤户枚匹）→ 第1章改成
    #              "今日三月十八，迎驾在三月二十六…八日…只剩七日。差一个人"
    #              这种合法期限倒计时也被判无链。**矫枉过正，责任在我。**
    #   v3（现行）：期限也认（硬约束原文写的是"钱、日数、斤两、户数"），
    #              但要求同段有"差/还/剩/到/够/欠/需/要"这类目标语境词，
    #              且该段不能是纯刑名段（去掉刑名后仍有数字才算）。
    GOAL_CONTEXT = re.compile(r"差|还差|还剩|剩|够|欠|要到|到那一?日|到期|需|要寻|要凑|只差")
    # 金额/数量单位：本身即"目标/账目"语境，不需再配目标词
    MONEY_UNIT = re.compile(r"[0-9０-９一二三四五六七八九十百千万半]+\s*[文两钱贯石斗斤户枚匹]")
    PENALTY = re.compile(r"杖[一二三四五六七八九十百千]+|徒[一二三四五六七八九十]+年"
                         r"|流[一二三四五六七八九十]+里")
    chain = 0
    chain_para = ""
    for para in re.split(r"\n\s*\n", t):
        if len(NUM_UNIT.findall(para)) < 2:
            continue
        # 去掉刑名后必须仍有 ≥2 个数字（纯刑罚段不算）
        rest = PENALTY.sub("", para)
        if len(NUM_UNIT.findall(rest)) < 2:
            continue
        # 两种合格情形：
        #   a) 有金额/数量单位 → 账目链（第8章"四十七斤/十六文一斤/一百钱一张"）
        #   b) 有目标/差距语境词 → 期限倒计时（第1章"三月十八…三月二十六…只剩七日。差一个人"）
        if MONEY_UNIT.search(rest) or GOAL_CONTEXT.search(rest):
            chain += 1
            chain_para = chain_para or para.strip()[:40]
    tail = "".join(lines[-2:]) if len(lines) >= 2 else "".join(lines)
    has_num_tail = bool(NUM_UNIT.search(tail))
    mood_tail = any(w in tail for w in MOOD) and not has_num_tail
    return {
        "file": p.name, "cn": cn_all,
        "dlg_ratio": (dlg_cn / cn_all * 100) if cn_all else 0,
        "dlg_start": dlg_start,
        "dlg_start_raw": dlg_start_raw,
        "shell": shell_n,
        "judge": judge_total, "judge_hits": judge_hits,
        "nums": len(nums), "chain": chain, "chain_para": chain_para,
        "tail": tail[:40], "num_tail": has_num_tail, "mood_tail": mood_tail,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="信息承担结构检查（只报不判）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append", default=[])
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    bd = BOOKS / a.book / "chapters" / "定稿归档"
    # 2026-11-23：书2 未归档的章在 chapters 根，不能只看定稿归档
    roots = [bd, BOOKS / a.book / "chapters"]
    # 2026-11-26 C37：章目录布局（chapters/第NN章/第NN章.md）也要扫，别整章漏看
    chap_dirs = sorted((BOOKS / a.book / "chapters").glob("第??章"))
    if not any(r.exists() for r in roots):
        print(f"[错误] 找不到正文目录：{bd}", file=sys.stderr)
        return 2
    # 两书定稿名统一为 第NN章.md；旧后缀同时收，免得漏网的旧文件被当成没文件而空跑出 P1:0
    if a.all or not a.chapter:
        files = sorted({p for r in roots if r.exists()
                        for pat in ("第??章.md", "第??章_最终定稿.md", "第?章.md", "第?章_最终定稿.md")
                        for p in r.glob(pat)})
        files = sorted(set(files) | {p for d in chap_dirs for p in d.glob("第*章*.md")})
    else:
        cands = []
        for n in a.chapter:
            # 2026-11-26 C37：先问统一取稿入口（章目录 chapters/第NN章/第NN章.md 也认）
            try:
                import sys as _s
                import pathlib as _pl
                _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
                from chapter_locator import locate as _locate
                _hit = _locate(a.book, int(n))
                if _hit is not None:
                    cands.append(_hit)
            except Exception:  # noqa: BLE001
                pass
            for r in roots:
                cands += [r / f"第{n:02d}章.md", r / f"第{n:02d}章_最终定稿.md"]
        files = [f for f in cands if f.exists()]
    if not files:
        print(f"[错误] 没有匹配的章节文件：{bd}", file=sys.stderr)
        return 2

    p2 = 0
    print("=== 信息承担结构 · 对照《手法硬约束_信息承担.md》 ===")
    print("硬判据：叙述判断词≤8处｜数字链≥1组｜章末须有量化或动作")
    print("参考值：对白起首行占比（2026-11-18 起**不再是红线**，见文件头说明）\n")
    for p in files:
        r = check_one(p)
        flags = []
        # S1 已按用户裁决降级为参考值，不再计入 flags
        if r["judge"] > 8:
            flags.append(f"S2判断词{r['judge']}>8")
        if r["chain"] < 1:
            flags.append("S3无数字链")
        if r["mood_tail"]:
            flags.append("S4章末纯氛围")
        mark = "✗" if flags else "✓"
        print(f"{mark} {r['file']}｜字数{r['cn']}｜对白{r['dlg_ratio']:.1f}%"
              f"｜判断词{r['judge']}｜数字{r['nums']}(链{r['chain']})")
        print(f"    参考·对白起首{r['dlg_start']:.0f}%"
              f"（字面{r['dlg_start_raw']:.0f}% + 空壳{r['shell']}段）"
              f"　←不拦阻，仅提示")
        if r["shell"] >= 8:
            p2 += 1
            print(f"    → S1b空壳标签{r['shell']}段：问一句「拆掉这些标签，"
                  f"问答结构有没有变」；变了就是真改，没变就只是排版")
        if flags:
            p2 += len(flags)
            print(f"    → {'；'.join(flags)}")
            if r["judge_hits"]:
                print(f"    → 判断词明细：{dict(r['judge_hits'])}")
            print(f"    → 章末：{r['tail']}")
    print(f"\n合计 P1: 0  P2: {p2}（只报不判；结构问题不等同缺陷，须人眼结合细纲判）")
    print("（本查不评文笔；本查绿 ≠ 这一章有戏——「有没有戏」目前只能人眼看）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
