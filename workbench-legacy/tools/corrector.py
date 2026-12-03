# -*- coding: utf-8 -*-
"""corrector.py —— 矫正 agent（照马良 de-ai-rewrite）

## 马良的定义（代码原文）
> **去AI味**：给章节去AI味：按降 AI 指纹 V4 **只做减法**——
> 清掉统计异常的标点与虚词、重构对称问答/总结升华/平滑动作链等 AI 结构、
> 删黑名单套话、改掉无用的章尾，**不改剧情、不加细节**；
> 作者选了档位（轻度/标准/强力）时交给去AI味改写服务。

**关键：只做减法。不加细节、不改剧情。**

## 我们的判据已经能量化"什么是 AI 味"（20轮实测的成果）
- 第31查 悬空设景（只写景不推进）
- 第33查 转折率（0% = 静物陈列）
- 第35查 认知动词/陈词
- 翻案腔（ai_tone_check）

所以矫正 agent 做的是：**拿着审稿意见 + 判据结果，只删不改**。

## 禁区（违反即作废）
- **只做减法**：删、压、合并。不许新增任何内容。
- **不改剧情**：人物、事件、结局不许动
- **不加细节**：不许添加原文没有的描写
- **保持字数不增**：改完字数必须 ≤ 原文
- 保持第三人称视角、人名、时间口径不变

## 三档（照马良）
- 轻度：只删黑名单套话、认知动词
- 标准：+ 合并碎段、删悬空设景
- 强力：+ 重构对称问答

## 用法
  python corrector.py --book 我在南梁写死法 --chapter 3 --level standard
  python corrector.py --book 我在南梁写死法 --chapter 3 --review evidence/审稿_第03章.md
"""
from __future__ import annotations
import argparse, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
sys.path.insert(0, str(HERE))
from model_pool import chat

HAN = re.compile(r"[\u4e00-\u9fff]")


def han(s): return len(HAN.findall(s))


def load_chapter(bd: pathlib.Path, n: int):
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = bd / "chapters" / name
        if p.is_file():
            return p.read_text(encoding="utf-8")
    return None


SYS_LIGHT = """你是**矫正 agent**。对这一章**只做减法**。

## 绝对禁区（违反即作废）
- **只删不改**：删除套话、认知动词、冗余标点。**不许新增任何字句**。
- **不许改剧情、人物、结局、人名、时间**。
- **保持第三人称视角**，不许换主语。
- **改完字数必须 ≤ 原文**。
- 输出全文，不是 diff，不是解释。

## 轻度档：只删这些
- 认知动词：「他想起」「他明白」「他意识到」「他发现」「他捕捉到」——删掉整句或改成动作
- 陈词：「眼神空洞」「喉结滚动」「嘴角勾起」「心头一凛」「如遭雷击」——删掉
- 翻案腔：「不是A，而是B」「并非…而是」——改成正面陈述
- 冗余虚词、重复的句号/省略号
- 形容词堆砌（去掉第二个修饰词）

逐句过，能删就删，不能删就原样保留。**只输出改后的全文。**"""

SYS_STANDARD = SYS_LIGHT + """

## 标准档追加（仍只做减法）
- **合并相邻碎段**：同场景、同时间的短段合成一段（不改字，只挪段落边界）
- **删悬空设景段**：只写景/只写动作、不推进局面的短段，删掉或并入相邻段
- **删无用的章尾**：若结尾只是风景/情绪，删掉那一句，停在人物的动作或决定上
- 对称问答：连续的"你说X""他说Y"压成一段叙述（减少段落数，**不减少信息**）"""

SYS_STRONG = SYS_STANDARD + """

## 强力档追加（仍不新增内容）
- 重构"平滑动作链"：连续的"他做了A，又做B，然后做C"压缩
- 删掉所有"总结升华"式的句子（把意义说给读者听的那种）
- 章末只留一个具体动作或一句台词"""

LEVELS = {"light": SYS_LIGHT, "standard": SYS_STANDARD, "strong": SYS_STRONG}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--level", choices=["light", "standard", "strong"], default="standard")
    ap.add_argument("--review", default="", help="审稿意见文件（可选，一起给）")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    bd = BOOKS / a.book
    text = load_chapter(bd, a.chapter)
    if not text:
        print(f"找不到第{a.chapter}章正文"); sys.exit(2)
    review = ""
    if a.review:
        p = pathlib.Path(a.review)
        if p.is_file():
            review = p.read_text(encoding="utf-8")[:3000]

    print(f"=== 矫正 agent · 第{a.chapter}章 · {a.level} ===")
    print(f"原文 {han(text)} 汉字｜审稿意见 {'有' if review else '无'}")
    prompt = f"""请矫正第 {a.chapter} 章。只做减法。

{('【审稿意见（只采纳其中"删/压"的部分，不许采纳"加"的建议）】\\n' + review) if review else ''}

【本章正文】
{text[:10000]}
"""
    r = chat(prompt, role="critic", system=LEVELS[a.level],
             temperature=0.2, max_tokens=int(han(text) * 2.5), timeout=600)
    if not r.get("ok"):
        print(f"失败：{r.get('error')}"); sys.exit(1)
    out = r["text"].strip()
    if out.startswith("```"):
        out = out.split("\n", 1)[-1].rsplit("```", 1)[0]
    out = out.strip()
    n0, n1 = han(text), han(out)
    print(f"→ {r['latency']}s via {r['via']}｜{n0} → {n1} 汉字（{n1-n0:+d}）")

    # 硬校验：字数不许增
    if n1 > n0:
        print(f"✗ 违规：字数增加了 {n1-n0}，拒绝采用（矫正只做减法）")
        sys.exit(1)

    print("=" * 50)
    print(out[:1800])

    if a.write:
        dest = WB / f"_ch{a.chapter}_corrected_{a.level}.md"
        dest.write_text(out, encoding="utf-8", newline="\n")
        print(f"\n已写 {dest}（矫正稿，未覆盖正文）")


if __name__ == "__main__":
    main()
