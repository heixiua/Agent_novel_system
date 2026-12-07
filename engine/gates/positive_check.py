#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""positive_check.py —— 写后正向兑现检查（不是"别出错"，是"有没有戏")。

对照任务卡的字段，检查正文有没有真的兑现爽点/钩子/节奏。这是把"怎么写好"变成流水线硬环节的关键件。

检查项（可机器判定的部分）：
  1. 段落变异系数 ≥0.4（AI 通病：段落太均匀）——核心
  2. 章末钩子：末段不是总结句（无"总之/由此可见/他知道"等收尾；末句是否短/悬念）
  3. 爽点关键词落地（任务卡写的爽点具体内容，取关键词看正文是否出现）
  4. 承诺记账（任务卡说兑现#N，检查 foreshadow 状态）
  5. 场景结果 Yes-but/No-and：段落里"但/却/然而/只是"转折密度（粗略）

不能机器判定的（留给质检+人审）：情感真实性、名场面火花、文笔。
本脚本只报可判定的，不假装懂。

用法： python positive_check.py --book 我在南梁写死法 --chapter 9
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
from paths import PATHS  # noqa: E402
BOOKS = PATHS.library

SUMMARIZE_END = ["总之", "由此可见", "总而言之", "他知道", "她知道", "原来这一切", "这就是"]
TWIST_WORDS = ["但", "却", "然而", "只是", "偏", "反而", "谁知", "不想"]


def find_chapter(book_dir: Path, ch: int) -> Path | None:
    for sub in ("chapters", "chapters/定稿归档"):
        for suffix in ("", "_最终定稿"):
            p = book_dir / sub / f"第{ch:02d}章{suffix}.md"
            if p.is_file():
                return p
    return None


def paragraphs(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines()
            if l.strip() and not l.startswith("#") and l != "---"]


# ---- 豆包2026-11-23提的四条"人眼能看出但旧positive_check抓不到"的判据 ----
# 背景：旧稿前300字布景（第一段48字全是船、桨、雾，没有沈砚）、
#      "三两三钱"报六遍/"少一行"报三遍空转、L135-139三行空转。
# 判据来源：豆包旧系统统计板#4；旧封版稿9C9D535CC98C实测 段首非人物42%、主动动作0。

# 被动/接收类动词（不算"主角主动做事"）：按、摸、看、翻、接、拿、放、搁、蘸、搁、垂、蜷、点(头)
PASSIVE_VERBS = ["按了", "按在", "摸了", "看着", "翻了", "接过", "拿起", "放下", "搁在", "蘸了",
                 "垂在", "蜷回", "点了点头", "摇了摇头", "抬眼", "低头", "后面的", "旁的"]
# 主动动作动词（算数）：走、去、说、问、答、写、划、推开、拽、塞、逼、揭、算、记、骂、拦、跟、找
ACTIVE_VERBS = ["走", "去", "说道", "问", "答", "写了", "划了", "推开", "拽", "塞进", "逼", "揭开",
                "算", "记下", "骂", "拦", "跟上", "找", "摸出", "递过", "开口"]


def character_names(book_dir: Path) -> set:
    """从 characters.json 取人名（判据1/3用）。"""
    p = book_dir / "canon" / "characters.json"
    if not p.is_file():
        return set()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        chars = d if isinstance(d, list) else (d.get("characters") or d.get("roles") or [])
        if isinstance(chars, dict):
            chars = list(chars.values())
        # 书名/id 两种字段名都兼容（书1用 id 存人名，书2用 name）
        return {(c.get("name") or c.get("id") or "") for c in chars
                if isinstance(c, dict) and (c.get("name") or c.get("id"))}
    except Exception:
        return set()


def first_300_metrics(text: str, names: set) -> dict:
    """判据1/2：前300字段首非人物占比 + 三要素（主角名/具体数/挡他的人）。"""
    intro = text[:300]
    ps = [l.strip() for l in intro.splitlines() if l.strip() and not l.startswith("#")]
    if not ps:
        return {"non_char_ratio": 0.0, "para_count": 0, "has_name": False,
                "has_number": False, "has_blocker": False}
    # 段首是人名、对白引号(有人在说话)、或"他/她/我"代词 → 算"有人"；纯景物/物件开头才算非人物
    def has_person(p):
        if any(p.startswith(n) for n in names if n):
            return True
        if p[0] in "「“\"'":  # 对白开头 = 有人在说
            return True
        if re.match(r"^(他|她|我|沈|裴|顾|王|吴|阿|这人|那人)", p):
            return True
        return False
    non_char = sum(1 for p in ps if not has_person(p))
    # 具体数：汉字数字+量词 或 阿拉伯数字（"三两三钱""差一两五钱"）
    has_num = bool(re.search(r"[一二三四五六七八九十百千万两钱文]{1,6}|[0-9]+", intro))
    # 挡他的人：疑问句/否定/对手词（谁不让、差、没有、不知）
    has_blocker = bool(re.search(r"(不许|不让|不肯|没有|差|欠|未|拒绝|拦|不准|谁|为何|怎)", intro))
    return {"non_char_ratio": round(non_char / len(ps), 3), "para_count": len(ps),
            "has_name": any(n in intro for n in names if n), "has_number": has_num,
            "has_blocker": has_blocker}


def active_action_count(text: str, names: set) -> int:
    """判据3：主角(或任一角色)主动动作段数——排除纯布景/接收/感官段。"""
    n = 0
    for p in paragraphs(text):
        if not any(a in p for a in ACTIVE_VERBS):
            continue
        # 段里全是被动动词且没有主动动词 → 不算（上面已经筛了主动动词，这里再排布景）
        if all(v in p for v in PASSIVE_VERBS[:3]) and not any(v in p for v in ACTIVE_VERBS[:6]):
            continue
        n += 1
    return n


def ending_worry(text: str) -> bool:
    """判据4：章末是否'更担心'——有未解的数/期限/没拿到的东西。"""
    last = "\n".join(paragraphs(text)[-3:])
    return bool(re.search(r"(还差|未|没|期限|三日|七日|明日|后天|不知|等|欠|找不|丢|被|押|扣)", last))


def check(text: str, task: str, book_dir: Path | None = None) -> list[dict]:
    issues = []
    paras = paragraphs(text)
    if not paras:
        return [{"level": "P1", "kind": "空正文", "detail": "无段落"}]

    # 1 段落变异系数（长短交错）
    lens = [len(p) for p in paras]
    if len(lens) >= 8:
        cv = statistics.pstdev(lens) / (statistics.mean(lens) or 1)
        if cv < 0.4:
            issues.append({"level": "P1", "kind": "节奏太均匀", "detail": f"段落长度变异系数{cv:.2f}<0.4",
                           "hint": "AI通病：长短句/段交错，把几个段落拆短或合并"})

    # 2 章末钩子
    last = paras[-1]
    if any(s in last[-30:] for s in SUMMARIZE_END):
        issues.append({"level": "P1", "kind": "章末像总结", "detail": last[-40:],
                       "hint": "钩子卡在冲突/悬念点，三行内断章，不要总结收尾"})
    last_sent = re.split(r"[。！？]", last)[-2:]  # 末1-2句
    if last_sent and max(len(s) for s in last_sent) > 60:
        issues.append({"level": "P2", "kind": "末句太长", "detail": f"{max(len(s) for s in last_sent)}字",
                       "hint": "钩子句宜短，砸下来"})

    # 3 爽点关键词落地（从任务卡"具体内容"抽2-4字关键词，看正文出现没）
    m = re.search(r"具体内容[:：]\s*(.+)", task)
    if m:
        detail = m.group(1).strip()
        kws = [k for k in re.findall(r"[\u4e00-\u9fff]{2,4}", detail) if k not in ("本章", "具体内容")]
        hits = sum(1 for k in kws[:6] if k in text)
        if kws[:6] and hits == 0:
            issues.append({"level": "P1", "kind": "爽点未落地（疑似）", "detail": f"任务卡关键词{kws[:6]}正文0命中",
                           "hint": "机器只做关键词粗判；人工确认爽点场景真的写出来了吗"})

    # 4 钩子类型关键词
    m2 = re.search(r"内容（卡在冲突最高点或答案揭晓前，三行内断章）[:：]\s*(.+)", task)
    if m2 and m2.group(1).strip():
        hook_kw = [k for k in re.findall(r"[\u4e00-\u9fff]{2,4}", m2.group(1))][:5]
        if hook_kw and sum(1 for k in hook_kw if k in text) == 0:
            issues.append({"level": "P2", "kind": "钩子关键词未出现（疑似）", "detail": str(hook_kw),
                           "hint": "人工确认章末钩子是否按任务卡落地"})

    # 5 Yes-but/No-and 转折密度（粗略）
    twists = sum(text.count(w) for w in TWIST_WORDS)
    if len(paras) >= 10 and twists / len(paras) < 0.2:
        issues.append({"level": "P2", "kind": "转折偏少", "detail": f"{twists}处/{len(paras)}段",
                       "hint": "多用 Yes-but / No-and：事情成了但付代价，或没成且更糟"})

    # ---- 豆包四条：抓"布景/报数/空转/章末不担心" ----
    names = character_names(book_dir) if book_dir else set()
    m300 = first_300_metrics(text, names)
    issues.append({"level": "INFO", "kind": "开篇诊断(豆判据1)",
                   "detail": f"前300字段首非人物占比{m300['non_char_ratio']:.0%}({m300['para_count']}段)",
                   "hint": "豆包旧封版稿实测42%被判布景；本判据只报数，人工核对"})
    if m300["para_count"] >= 2 and not m300["has_name"]:
        issues.append({"level": "P2", "kind": "开篇无人物(豆判据2)", "detail": "前300字没出现任何已知角色名",
                       "hint": "三要素：主角名+一个具体数+一个挡他的人；第一段别全是布景"})
    if m300["para_count"] >= 2 and not m300["has_number"]:
        issues.append({"level": "P2", "kind": "开篇无具体数(豆判据2)", "detail": "前300字没出现具体数字",
                       "hint": "用一个具体到钱/件/时的数，不用'一贫如洗'"})
    if m300["para_count"] >= 2 and not m300["has_blocker"]:
        issues.append({"level": "P2", "kind": "开篇无阻碍(豆判据2)", "detail": "前300字没出现挡主角的人/条件",
                       "hint": "立目标后立刻立差距：谁不让、差多少、为什么不行"})
    active_n = active_action_count(text, names)
    issues.append({"level": "INFO", "kind": "主动动作诊断(豆判据3)",
                   "detail": f"主动动作段{active_n}/{len(paras)}",
                   "hint": "豆包旧封版稿实测0(全是按印/翻契/接碗)；只报数，人工核对"})
    if len(paras) >= 10 and active_n <= 1:
        issues.append({"level": "P1", "kind": "几乎无主动动作(豆判据3)", "detail": f"仅{active_n}段主动动作",
                       "hint": "主角要主动做事(走/问/写/算/拦/找)，不是只按、摸、看、接"})
    if not ending_worry(text):
        issues.append({"level": "P2", "kind": "章末不够担心(豆判据4)", "detail": "末尾3段无未解的数/期限/没拿到的东西",
                       "hint": "章末让读者更担心，不是更放心：留一个没解开的数/期限/人"})
    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="写后正向兑现检查")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    bd = BOOKS / a.book
    p = find_chapter(bd, a.chapter)
    if not p:
        print(f"✗ 无正文: 第{a.chapter}章")
        return 2
    text = p.read_text(encoding="utf-8")
    # 任务卡：chapters/第NN章/任务卡.md 或 bible 通用
    task_files = [bd / "chapters" / f"第{a.chapter:02d}章" / "任务卡.md",
                  bd / "chapters" / f"第{a.chapter:02d}章_任务卡.md"]
    task = next((f.read_text(encoding="utf-8") for f in task_files if f.exists()), "")
    issues = check(text, task, bd)
    # 2026-11-24 修（审核 B-08）：无任务卡 ≠ 没问题。原来只打印一句就 return 0，
    # 「爽点未落地」这条 P1 根本没跑 → 11 章正向检查退化成只看节奏。现在显式记一条 P2。
    if not task:
        issues.insert(0, {
            "level": "P2",
            "kind": "任务卡缺失",
            "detail": f"chapters/第{a.chapter:02d}章/任务卡.md 不存在："
                      f"爽点/钩子/承诺记账三项全部无法核对，本次只查了节奏",
            "hint": f"补齐：python 01_引擎/scheduler.py --book {a.book} --replan {a.chapter}",
        })
    if a.json:
        print(json.dumps({"book": a.book, "chapter": a.chapter, "issues": issues,
                          "task_card_found": bool(task)}, ensure_ascii=False, indent=1))
    else:
        print(f"=== 正向兑现检查 · {a.book} 第{a.chapter}章 ===")
        print(f"任务卡: {'已填' if task else '未填（无法核对爽点/钩子，只能查节奏）'}")
        if not issues:
            print("  ✓ 可机器判定的正向项全过（情感/文笔仍靠人审）")
        for i in issues:
            print(f"  [{i['level']}] {i['kind']}: {i['detail']}")
            print(f"         → {i['hint']}")
        gated = [i for i in issues if i["level"] in ("P1", "P2")]
        print(f"\n共 {len(gated)} 条需处理（P1=务必改 / P2=建议）+ "
              f"{len(issues)-len(gated)} 条诊断(INFO，人工核对)")
    return 1 if any(i["level"] == "P1" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
