# -*- coding: utf-8 -*-
"""reviewer.py —— 审查 agent（照马良 review + correction）

## 马良的定义（代码里挖出来的）
- **章节诊断（review）**：诊断章节质量并给出可执行的修改建议：
  开篇抓力、冲突与节奏、爽点密度、章末钩子、人物言行、与章纲和设定是否矛盾。
  **作者同意后再按建议修改。**
- **去AI味（correction）**：**只做减法**，不改剧情、不加细节。

## 关键：这不是机器判据
我们有 35 个检查器，但都只查**确定性**问题（重复/声纹/座次/字数）。
**语义质量机器判不了**（这是本项目 20 轮实验的结论：五本神作全被 ai_tone 判 P0）。

所以审查 agent 做的是：
- **不打分**（判据绿≠好文章，已验证）
- **只给具体意见**：问题 → 原文依据 → 对阅读的影响 → 一个最小修改建议
- **分三类**：明确冲突 / 需作者确认 / 表达建议
- **交人判断**，不自动改

## 禁区（违反即作废）
- **不打分**（不给"85分"这种东西）
- **不改正文**（只输出意见，改不改由人定）
- **不为凑数挑毛病**（优先列影响理解的少量问题）
- **每条必须附原文句子 + 依据**，没依据不判错

## 用法
  python reviewer.py --book 我在南梁写死法 --chapter 3
  python reviewer.py --book 我在南梁写死法 --chapter 3 --write
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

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


def load_context(bd: pathlib.Path, n: int) -> str:
    parts = []
    # 上一章档案
    p = bd / "档案" / f"第{n-1:02d}章.md"
    if p.is_file():
        parts.append("【上一章档案】\n" + p.read_text(encoding="utf-8")[:1500])
    # 本章章纲
    for d in (bd / "outlines", bd / "outlines" / "01_大纲与规划"):
        for f in d.glob(f"*第{n:02d}章*"):
            parts.append(f"【章纲 {f.name}】\n" + f.read_text(encoding="utf-8")[:1500])
    # 本章史实卡的禁写
    p = bd / "materials" / "史实卡" / f"第{n:02d}章.md"
    if p.is_file():
        s = p.read_text(encoding="utf-8")
        m = re.search(r"## 五、本章禁写.*", s, re.S)
        if m:
            parts.append("【本章考据禁写】\n" + m.group(0)[:800])
    return "\n\n".join(parts)


SYS = """你是这本书的**审查 agent**（不是改稿 agent）。

## 你的职责
诊断这一章的质量，给出**可执行的修改意见**。

## 你的禁区（违反即作废）
- **绝对不打分**（不写"85分""质量中等"这种话）。判据绿≠好文章，分数是骗人的。
- **绝不改正文**：你只输出意见，改不改由作者决定。
- **不为凑数挑毛病**：优先列影响理解的少量问题，没有大问题就说"这一章没有需要改的硬伤"。
- **每条意见必须有依据**：附本章原句 + 为什么这是问题。没依据不判错。
- 不重复机器判据能查的东西（错别字/字数/重复句/声纹），那些有专门检查器。

## 你要看的五个维度（这是本章唯一要判断的）
1. **开篇抓力**：前 300 字有没有具体的人/威胁/反常？还是空泛描写？
2. **冲突与节奏**：这场戏的目标是什么？局面有没有变？还是原地夯实同一件事？
3. **人物言行**：角色说的话，是不是他此刻不得不说的？有没有替作者解释背景？
4. **知情状态**：有没有人说出他不该知道的？（对照上一章档案）
5. **章末钩子**：结尾落在人物的决定/新冒出的事上，还是落在风景/情绪上？

## 输出格式（严格照抄，每条意见四行）
```
### 意见 N：【明确冲突｜需确认｜建议】一句话标题
- 原句：「…」（必须来自本章正文）
- 依据：为什么这是问题（一句话）
- 影响：对读者理解的影响（一句话）
- 最小改法：一句具体建议（不改剧情，只调这一处）
```

最后加一段：
```
## 总体
（2~3 句：这一章最值得保留的是什么，最该改的是什么，哪些可以不动。不打分。）
```

只输出 Markdown，不要解释。"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--focus", default="", help="只审某个维度，如「章末钩子」")
    a = ap.parse_args()

    bd = BOOKS / a.book
    text = load_chapter(bd, a.chapter)
    if not text:
        print(f"找不到第{a.chapter}章正文"); sys.exit(2)
    ctx = load_context(bd, a.chapter)

    print(f"=== 审查 agent · 第{a.chapter}章 ===")
    print(f"正文 {han(text)} 汉字｜上下文 {han(ctx)} 汉字")
    prompt = f"""请审查第 {a.chapter} 章。

【上下文（章纲/上一章档案/考据禁写）】
{ctx or '（无）'}

【本章正文】
{text[:9000]}

{f'本次只审：{a.focus}' if a.focus else '请审全部五个维度。'}
按 system 给的格式输出。"""
    r = chat(prompt, role="critic", system=SYS,
             temperature=0.3, max_tokens=3000, timeout=300)
    if not r.get("ok"):
        print(f"失败：{r.get('error')}"); sys.exit(1)
    md = r["text"].strip()
    if md.startswith("```"):
        md = md.split("\n", 1)[-1].rsplit("```", 1)[0]
    print(f"→ {r['latency']}s via {r['via']}｜审稿 {han(md)} 汉字\n")
    print("=" * 50)
    print(md[:3000])

    if a.write:
        dest = bd / "evidence" / f"审稿_第{a.chapter:02d}章.md"
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(md, encoding="utf-8", newline="\n")
        print(f"\n已写 {dest}（意见稿，未改正文）")


if __name__ == "__main__":
    main()
