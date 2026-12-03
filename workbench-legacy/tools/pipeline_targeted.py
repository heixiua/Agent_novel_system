# -*- coding: utf-8 -*-
"""精准改造（方案B）：只改 N 个核心叙述段，控制字数。

## 依据（神作实测，2500~3200字章节）
| 书 | 叙述段中位 | 含转折段中位 |
|---|---|---|
| 冒姓琅琊 | 8 | **5** |
| 剑来 | 11 | **6** |
| 绍宋 | 14 | **11** |
| 雪中悍刀行 | 8 | **5** |

汇总（145 章）：**含转折段数 中位=6，p95=16**

→ 3000 字章不需要"每段都四拍"，只需要 **6~10 个段落有转折**。
→ 这样既能过第33查（6/8=75% 或 6/12=50%），又不会字数爆炸。

## 策略
1. 原章合并（不改字，省段数）
2. 挑「最需要四拍」的 N 段改写：
   优先级 = 段落在章首/章末（开头立威胁、结尾定决定） > 段长适中(30~80字)
3. 其余段保持原样（作为过渡）
4. 改写时严格限制篇幅 ≤ 原文 1.6 倍

用法：
  python pipeline_targeted.py --book 我在南梁写死法 --chapter 1 --targets 8 --reset
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
WORK = WB / "_targeted_work.md"
STATE = WB / "_targeted_state.json"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"
HAN = re.compile(r"[\u4e00-\u9fff]")
TURN = re.compile(r"(却|但|可|反而|偏偏|倒|竟|居然|不对劲|奇怪|反常|异样|不对|谁知|不料|"
                  r"没想|竟然|哪知|岂|殊|反是|倒是|恁|并非|而非|本该|本应|不应|不合|不像|"
                  r"说明|可见|意味着|想必|怕是|恐怕)")


def han(s): return len(HAN.findall(s))


def call(prompt, retries=2):
    env = ac.load_env()
    keys = [env[k] for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2",
                             "AGNES_API_KEY3", "AGNES_API_KEY4") if env.get(k)]
    last = ""
    for k in keys:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k, [{"role": "user", "content": prompt}],
                             0.8, 1000, timeout=150)
            if r.get("ok"):
                return r["text"]
            last = r.get("error", "")
            time.sleep(0.5)
    return None


SYS = """重写这段小说叙述，加一个「不对劲」——让人物察觉到一个反常的细节，并推出判断与代价。

写法（四步，但必须融成一段**自然的小说文字**）：
1. 一个具体物件/动作
2. 它哪里反常
3. 由此推出什么
4. 这对人物是什么代价

硬约束（违反即作废）：
- 保持第三人称（"他/沈砚"，不能写成"我"）
- **不许发明原文没有的内容**：不新增物件/情节/人物/悬念
- **绝对不许出现「判断：」「代价：」「说明：」「据此：」这类分析标签**，
  也不许用"这说明""这意味着"之外的元语言。四步要融进叙事里，读者看不出你在按模板写
- **不许重复上一段已经写过的内容**（下面给了上一段，换个观察点）
- 不许过度修饰（禁空泛比喻、宏大词）
- 不许用「并非…而是…」句式硬转
- **不要把「①看见」这类标签写进正文**
- 篇幅 100~{max_len} 字
- 只输出重写后的这一段

【上一段（已定稿，不要重复它写过的内容）】
{before}

【要重写的段落（{orig_len} 字）】
{selected}

【下一段】
{after}
"""


def pick_targets(paras, n, min_len=55, max_len=100):
    """挑最值得改的 n 段。
    实测规律（2026-11-27）：含转折的段平均 86 字，未含转折的平均 55 字；
    **段长 <55 字物理上装不下四拍**（看见/不对劲/推出去/落到我）。
    所以只挑 [min_len, max_len] 区间内的段。
    """
    cand = [(i, han(p)) for i, p in enumerate(paras)
            if min_len <= han(p) <= max_len and "“" not in p]
    if not cand:
        return []
    total = len(paras)
    def score(item):
        i, h = item
        s = 0
        if i < 3: s += 100          # 章首最重要
        if i >= total - 3: s += 90  # 章末
        # 越接近 80 字越好改（四拍刚好放得下又不啰嗦）
        s += 40 - abs(h - 80) * 0.5
        s -= abs(i - total / 2) * 0.1
        return -s
    cand.sort(key=score)
    return [i for i, _ in cand[:n]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--targets", type=int, default=8, help="改几段（神作中位6，p95=16）")
    ap.add_argument("--merge-max", type=int, default=90)
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()

    d = BOOKS / a.book / "chapters"
    src = d / f"第{a.chapter:02d}章.md"
    if not src.is_file():
        print("找不到原章"); sys.exit(2)

    if a.reset or not WORK.is_file():
        text = src.read_text(encoding="utf-8")
        paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
        out, buf = [], ""
        for para in paras:
            is_dialog = "“" in para or "”" in para
            h = han(para)
            if is_dialog or h > a.merge_max:
                if buf.strip(): out.append(buf.strip())
                buf = ""
                out.append(para); continue
            if buf:
                sep = "" if buf.rstrip()[-1:] in "。！？…”』」" else "。"
                if han(buf) + h <= a.merge_max:
                    buf = buf.rstrip() + sep + para; continue
                out.append(buf.strip()); buf = ""
            buf = para
        if buf.strip(): out.append(buf.strip())
        WORK.write_text("\n\n".join(out), encoding="utf-8", newline="\n")
        STATE.write_text(json.dumps({"done": []}), encoding="utf-8")
        print(f"合并：{len(paras)} → {len(out)} 段 / {han(text)} 汉字")

    text = WORK.read_text(encoding="utf-8")
    paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
    st = json.loads(STATE.read_text(encoding="utf-8"))
    done = set(st.get("done", []))

    tg = [i for i in pick_targets(paras, a.targets) if i not in done]
    print(f"当前 {len(paras)} 段 / {han(text)} 汉字｜本次改 {len(tg)} 段：{[i+1 for i in tg]}\n")

    changed = 0
    for k, i in enumerate(tg, 1):
        before = paras[i-1] if i > 0 else ""
        after = paras[i+1] if i+1 < len(paras) else ""
        orig_len = han(paras[i])
        # 目标长度固定 70~95 字（四拍正好放得下）；不是相对原文倍数
        max_len = max(95, orig_len + 25)
        print(f"[{k}/{len(tg)}] 段{i+1} {orig_len}字(上限{max_len}) …", end=" ")
        r = call(SYS.format(before=before[-200:] or "（无）",
                            selected=paras[i],
                            after=after[:200] or "（无）",
                            orig_len=orig_len, max_len=max_len))
        done.add(i)
        if not r:
            print("失败"); continue
        t = r.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
        t = re.sub(r"^[①②③④]\s*(看见|不对劲|推出去|落到我)[：:]\s*", "", t.strip()).strip()
        if not t or han(t) < 20:
            print("过短跳过"); continue
        # 硬性拒绝超长
        if han(t) > max_len * 1.15:
            print(f"拒收（{han(t)}字 > 上限{max_len}）")
            continue
        paras[i] = t
        changed += 1
        flag = "✓" if TURN.search(t) else "✗"
        print(f"→ {han(t)}字 {flag}")
        WORK.write_text("\n\n".join(paras), encoding="utf-8", newline="\n")
        STATE.write_text(json.dumps({"done": sorted(done)}), encoding="utf-8")

    out = "\n\n".join(paras)
    WORK.write_text(out, encoding="utf-8", newline="\n")
    narr = [p for p in paras if han(p) >= 25 and "“" not in p]
    hit = sum(1 for p in narr if TURN.search(p))
    print(f"\n改 {changed}｜总计 {han(out)} 字｜叙述段 {len(narr)} 含转折 {hit}"
          f" ({hit/len(narr)*100:.1f}%)")


if __name__ == "__main__":
    main()
