# -*- coding: utf-8 -*-
"""四拍改造 v2：支持断点续改（在已有产物基础上继续改剩余叙述段）。

与 v1 的差别：
  v1 每次从原文重来，改固定前 N 段。
  v2 读已有产物，只改「还不含转折标记」的叙述段，进度可累积、可中断续跑。

用法：
  python four_beats_rewrite2.py --book 我在南梁写死法 --chapter 1 --batch 8
"""
from __future__ import annotations
import argparse, pathlib, re, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
WORK = WB / "_four_beats_work.md"       # 累积产物
PROGRESS = WB / "_four_beats_progress.json"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"
HAN = re.compile(r"[\u4e00-\u9fff]")
TURN = re.compile(r"(却|但|可|反而|偏偏|倒|竟|居然|不对劲|奇怪|反常|异样|不对|谁知|不料|"
                  r"没想|竟然|哪知|岂|殊|反是|倒是|恁|并非|而非|本该|本应|不应|不合|不像|"
                  r"说明|可见|意味着|想必|怕是|恐怕)")


def han(s): return len(HAN.findall(s))


def load_src(book, n):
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
                             0.8, 1200, timeout=150)
            if r.get("ok"):
                return r["text"]
            last = r.get("error", "")
            time.sleep(0.5)
    return None


SYS = """你是小说改稿助手。重写下面这段叙述，让它符合「四拍法」。

四拍：
  ①看见：具体物件/动作
  ②不对劲：这东西哪里反常（**必须有，这是整段的发动机**）
  ③推出去：所以我推出什么判断
  ④落到我：这对人物是个什么代价

硬约束（违反即作废）：
- **保持第三人称**，原文用"他/沈砚"，绝不改写成"我"
- **不许发明原文没有的内容**：不新增物件/情节/人物/悬念；推理必须从这段已有细节出发
- **不许过度修饰**：禁止空泛比喻和宏大词（"像一把钝刀""生死之重""暗无天日"），
  判断要短、准、干
- **不要用"并非…而是…""不是…而是…"这种翻案腔句式**表达转折；
  要用**具体的反常细节**（一个动作/一处不对劲），而不是靠连接词硬转
- **绝对不要把「①看见」「②不对劲」这类标签写进正文**。四拍是给你自己检查用的，
  读者看到的必须是连续的小说文字，不许出现任何编号、冒号标签、括号说明。
- 篇幅控制原文的 1.0~1.5 倍（**不要为了凑四拍而灌水**）
- 只输出重写后的这一段正文，不要任何解释

【上一段（衔接用）】
{before}

【要重写的段落】
{selected}

【下一段（衔接用）】
{after}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--batch", type=int, default=8, help="本次最多改几段")
    ap.add_argument("--reset", action="store_true", help="丢弃进度，从原文重来")
    a = ap.parse_args()

    src = load_src(a.book, a.chapter)
    if not src:
        print("找不到章节"); sys.exit(2)

    if a.reset or not WORK.is_file():
        text = src.read_text(encoding="utf-8")
    else:
        text = WORK.read_text(encoding="utf-8")

    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    # 找还没含转折的叙述段
    todo = [i for i, p in enumerate(paras)
            if han(p) >= 25 and "“" not in p and not TURN.search(p)]

    print(f"当前 {len(paras)} 段 / {han(text)} 汉字")
    print(f"叙述段待改（不含转折）: {len(todo)} 个")
    if not todo:
        print("全部叙述段已含转折，无需再改")
        return

    pick = todo[:a.batch]
    print(f"本次改 {len(pick)} 个：段号 {[i+1 for i in pick]}\n")

    changed = 0
    for k, i in enumerate(pick, 1):
        before = paras[i-1] if i > 0 else ""
        after = paras[i+1] if i+1 < len(paras) else ""
        print(f"[{k}/{len(pick)}] 段{i+1} {han(paras[i])}字 …", end=" ")
        r = call(SYS.format(before=before[-180:] or "（无）",
                            selected=paras[i],
                            after=after[:180] or "（无）"))
        if not r:
            print("失败")
            continue
        t = r.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
        t = t.strip()
        if not t or han(t) < 20:
            print("产物过短，跳过")
            continue
        paras[i] = t
        changed += 1
        ok = "✓转折" if TURN.search(t) else "✗仍无"
        print(f"→ {han(t)}字 {ok}")
        # 每段即时落盘，可中断续跑
        WORK.write_text("\n\n".join(paras), encoding="utf-8", newline="\n")

    out = "\n\n".join(paras)
    WORK.write_text(out, encoding="utf-8", newline="\n")
    narr = [p for p in paras if han(p) >= 25 and "“" not in p]
    hit = sum(1 for p in narr if TURN.search(p))
    print(f"\n本次改 {changed} 段")
    print(f"累计：叙述段 {len(narr)}，含转折 {hit}，转折率 {hit/len(narr)*100:.1f}%")
    print(f"产物：{WORK.name}")


if __name__ == "__main__":
    main()
