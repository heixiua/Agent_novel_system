# -*- coding: utf-8 -*-
"""整章四拍改造：逐段重写叙述段，拼回，再跑第33查验证转折率。

策略（控成本 + 保结构）：
  1. 只改"叙述段"（≥25汉字且不含对白）——对白行原样保留
  2. 每段单独调 AI（带前后文各200字做衔接）
  3. 段数多时只改前 N 段（默认 8），避免烧光额度
  4. 产物写 99_临时/_four_beats_rewrite.md，不覆盖正文

用法：
  python four_beats_rewrite.py --book 我在南梁写死法 --chapter 1 --max 8 --dry
  python four_beats_rewrite.py --book 我在南梁写死法 --chapter 1 --max 8 --write
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
OUT = WB / "_four_beats_rewrite.md"

sys.path.insert(0, str(ENG))
sys.path.insert(0, str(HERE))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"
HAN = re.compile(r"[\u4e00-\u9fff]")


def han(s): return len(HAN.findall(s))


def load_ch(book, n):
    d = BOOKS / book / "chapters"
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = d / name
        if p.is_file():
            return p
    return None


def call(prompt, retries=2):
    env = ac.load_env()
    keys = [env[k] for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2",
                             "AGNES_API_KEY3", "AGNES_API_KEY4") if env.get(k)]
    last = ""
    for k in keys:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k, [{"role": "user", "content": prompt}],
                             0.75, 1200, timeout=150)
            if r.get("ok"):
                return r["text"]
            last = r.get("error", "")
            time.sleep(0.5)
    return None


SYS = """你是小说改稿助手。重写下面这一段叙述，让它符合「四拍法」。

四拍（每段都要走完）：
  ①看见：具体物件/动作
  ②不对劲：这东西哪里反常（这是整段的发动机，必须有）
  ③推出去：所以我推出什么判断
  ④落到我：这对人物是个什么代价

硬约束（违反即作废）：
- **保持第三人称**，原文用"他/沈砚"，绝不能改写成"我"
- **不许发明原文没有的内容**：不许新增物件/情节/人物/悬念；
  "推出去"必须从这段已有细节推出来
- **不许过度修饰**：禁止空泛比喻、宏大词（如"目光像钝刀""生死之重""暗无天日"），
  判断要短、准、干
- 篇幅控制在原文的 1.2~1.8 倍
- 只输出重写后的这一段，不要解释

【上一段（衔接用，不要重写）】
{before}

【要重写的段落】
{selected}

【下一段（衔接用，不要重写）】
{after}
"""


def rewrite_para(sel, before, after):
    txt = call(SYS.format(before=before[-200:] or "（无）",
                          selected=sel,
                          after=after[:200] or "（无）"))
    if not txt:
        return None
    t = txt.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
    return t.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--max", type=int, default=8, help="最多重写几个叙述段")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    f = load_ch(a.book, a.chapter)
    if not f:
        print("找不到章节"); sys.exit(2)
    text = f.read_text(encoding="utf-8")
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    print(f"原文 {f.name}：{len(paras)} 段，{han(text)} 汉字")

    # 挑可改的叙述段
    targets = []
    for i, p in enumerate(paras):
        if han(p) >= 25 and "“" not in p:
            targets.append(i)
    pick = targets[:a.max]
    print(f"叙述段 {len(targets)} 个，本次改前 {len(pick)} 个")
    if not pick:
        print("没有可改的叙述段"); return

    newparas = list(paras)
    changed = 0
    for k, i in enumerate(pick, 1):
        before = paras[i-1] if i > 0 else ""
        after = paras[i+1] if i+1 < len(paras) else ""
        print(f"\n[{k}/{len(pick)}] 段{i+1} 原 {han(paras[i])}字 …", end=" ")
        r = rewrite_para(paras[i], before, after)
        if not r:
            print("失败，保留原文"); continue
        newparas[i] = r
        changed += 1
        print(f"→ {han(r)}字")
        print("   " + r.replace("\n", " ")[:150])

    out = "\n\n".join(newparas)
    print(f"\n完成：改 {changed}/{len(pick)} 段，{han(text)} → {han(out)} 汉字")
    if a.write:
        OUT.write_text(out, encoding="utf-8", newline="\n")
        print(f"已写 {OUT.name}")


if __name__ == "__main__":
    main()
