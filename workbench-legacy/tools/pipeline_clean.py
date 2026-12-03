# -*- coding: utf-8 -*-
"""干净的完整流程：原章 → 合并 → 四拍重写（每段只改一次，带防重复检查）。

与前几版的关键差别：
  1. **从原章开始**，不在已改文件上迭代（避免重复叠加）
  2. 记录「已改过的段内容哈希」，跳过改过的
  3. 每段改完立即检查是否与相邻段高度重复（字符级 3-gram 重合率 > 50% 报警）

用法：
  python pipeline_clean.py --book 我在南梁写死法 --chapter 1 --merge-max 90 --batch 10
"""
from __future__ import annotations
import argparse, hashlib, json, pathlib, re, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
WORK = WB / "_clean_work.md"
STATE = WB / "_clean_state.json"

sys.path.insert(0, str(ENG))
sys.path.insert(0, str(HERE))
import api_client as ac
import merge_paras as mp

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"
HAN = re.compile(r"[\u4e00-\u9fff]")
TURN = re.compile(r"(却|但|可|反而|偏偏|倒|竟|居然|不对劲|奇怪|反常|异样|不对|谁知|不料|"
                  r"没想|竟然|哪知|岂|殊|反是|倒是|恁|并非|而非|本该|本应|不应|不合|不像|"
                  r"说明|可见|意味着|想必|怕是|恐怕)")


def han(s): return len(HAN.findall(s))


def three_grams(s):
    s = re.sub(r"[^\u4e00-\u9fff]", "", s)
    return {s[i:i+3] for i in range(len(s) - 2)}


def overlap(a, b):
    ga, gb = three_grams(a), three_grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


def call(prompt, retries=2):
    env = ac.load_env()
    keys = [env[k] for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2",
                             "AGNES_API_KEY3", "AGNES_API_KEY4") if env.get(k)]
    last = ""
    for k in keys:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k, [{"role": "user", "content": prompt}],
                             0.8, 1400, timeout=150)
            if r.get("ok"):
                return r["text"]
            last = r.get("error", "")
            time.sleep(0.5)
    return None


SYS = """重写下面这段小说叙述，按「四拍」组织：

①看见：具体物件或动作
②不对劲：这东西哪里反常（**必须有，是整段的发动机**）
③推出去：由此推出什么判断
④落到我：这对人物是什么代价

硬约束（违反即作废）：
- 保持第三人称（原文用"他/沈砚"，绝不能写成"我"）
- **不许发明原文没有的内容**：不新增物件/情节/人物/悬念，推理必须从这段已有细节出发
- **不许重复相邻段已经写过的内容**（下面给了上一段，不要重写它写过的观察）
- **不许过度修饰**：禁止空泛比喻和宏大词；判断要短、准、干
- 不要用「并非…而是…」句式硬转，要靠具体反常细节
- **绝对不要把「①看见」这类标签写进正文**
- 篇幅为原文的 0.9~1.4 倍
- 只输出重写后的这一段正文

【上一段（已定稿，不要重复它的内容）】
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
    ap.add_argument("--merge-max", type=int, default=90)
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()

    d = BOOKS / a.book / "chapters"
    src = None
    for name in (f"第{a.chapter:02d}章.md",):
        p = d / name
        if p.is_file():
            src = p; break
    if not src:
        print("找不到原章"); sys.exit(2)

    if a.reset or not WORK.is_file():
        # 从原章合并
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
        print(f"已从原章合并：{len(paras)} → {len(out)} 段 / {han(text)} 汉字")

    text = WORK.read_text(encoding="utf-8")
    paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
    st = json.loads(STATE.read_text(encoding="utf-8"))
    done = set(st.get("done", []))

    todo = [i for i, p in enumerate(paras)
            if han(p) >= 25 and "“" not in p and not TURN.search(p) and i not in done]
    print(f"当前 {len(paras)} 段 / {han(text)} 汉字｜待改 {len(todo)} 个")
    if not todo:
        print("已全部改完")
        return

    pick = todo[:a.batch]
    changed = 0
    for k, i in enumerate(pick, 1):
        before = paras[i-1] if i > 0 else ""
        after = paras[i+1] if i+1 < len(paras) else ""
        print(f"[{k}/{len(pick)}] 段{i+1} {han(paras[i])}字 …", end=" ")
        r = call(SYS.format(before=before[-200:] or "（无）",
                            selected=paras[i],
                            after=after[:200] or "（无）"))
        done.add(i)
        if not r:
            print("失败"); continue
        t = r.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
        t = re.sub(r"^[①②③④]\s*(看见|不对劲|推出去|落到我)[：:]\s*", "", t.strip())
        t = t.strip()
        if not t or han(t) < 20:
            print("过短，跳过"); continue
        # 防重复：与前后段 3-gram 重合率
        ov = max(overlap(t, before), overlap(t, after)) if (before or after) else 0
        paras[i] = t
        changed += 1
        flag = "✓转折" if TURN.search(t) else "✗仍无"
        warn = f" ⚠重复{ov*100:.0f}%" if ov > 0.5 else ""
        print(f"→ {han(t)}字 {flag}{warn}")
        WORK.write_text("\n\n".join(paras), encoding="utf-8", newline="\n")
        STATE.write_text(json.dumps({"done": sorted(done)}), encoding="utf-8")

    out = "\n\n".join(paras)
    WORK.write_text(out, encoding="utf-8", newline="\n")
    narr = [p for p in paras if han(p) >= 25 and "“" not in p]
    hit = sum(1 for p in narr if TURN.search(p))
    print(f"\n本次改 {changed}｜累计 {han(out)} 字｜叙述段 {len(narr)} 含转折 {hit}"
          f" ({hit/len(narr)*100:.1f}%)")


if __name__ == "__main__":
    main()
