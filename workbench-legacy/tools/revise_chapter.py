# -*- coding: utf-8 -*-
"""revise_chapter.py —— 章节返修一条命令（2026-11-27 验证通过的完整链路）

## 这条链路是被实测验证过的
第1章原稿：转折率 0% / 悬空设景 1.62倍 / 段落密度 10.45 → 三项全 P1
跑完本链路：转折率 80% / 悬空设景 0.00倍 / 段落密度 1.61 / 字数 3096 → 全绿

## 四个阶段
1. **重组段落**（resegment）：按叙事单元重排，台词+动作打包、相邻叙述段合并。
   **不改一个字**，但段落密度与悬空设景两项直接修好。
2. **四拍重写**（turn）：只改重组后 ≥55 字的叙述段。
   实测：含转折段平均 86 字，未含转折段平均 55 字 → **段长 <55 装不下四拍**。
3. **判据验收**：调三个检查器（turn / style_baseline / para_split）。
4. **人抽读**：把改动段的前后对照打印出来，**必须人看**（判据绿≠文章能用）。

用法：
  python revise_chapter.py --book 我在南梁写死法 --chapter 1 --dry
  python revise_chapter.py --book 我在南梁写死法 --chapter 1 --apply

产物：
  默认写 99_临时/第NN章_返修版.md，不覆盖原稿。
  --apply 才覆盖（会先备份到 98_归档/）。
"""
from __future__ import annotations
import argparse, json, pathlib, re, subprocess, sys, time
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
CHECKS = ENG / "gates" / "checks"
TMP = ROOT / "novel_engine_local" / "99_临时"
ARCH = ROOT / "novel_engine_local" / "98_归档"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"
HAN = re.compile(r"[\u4e00-\u9fff]")
TURN = re.compile(r"(却|但|可|反而|偏偏|倒|竟|居然|不对劲|奇怪|反常|异样|不对|谁知|不料|没想|"
                  r"竟然|哪知|岂|殊|反是|倒是|恁|并非|而非|本该|本应|不应|不合|不像|"
                  r"说明|可见|意味着|想必|怕是|恐怕)")
END = "。！？…”』」"
SCENE = re.compile(r"^(次日|翌日|天亮|天黑|夜里|当晚|第二天|后来|半晌|片刻后|"
                   r"堂外|堂上|屋里|院内|廊下|门外|街上|回到|走出|进了)")
META_LABEL = ["判断：", "代价：", "说明：", "据此：", "①看见", "②不对劲", "③推出去", "④落到我"]


def han(s): return len(HAN.findall(s))


def is_dialog(p): return "“" in p or "”" in p


# ---------- 阶段1：重组 ----------
def resegment(paras, max_len=110):
    out, buf = [], ""

    def flush():
        nonlocal buf
        if buf.strip():
            out.append(buf.strip())
        buf = ""

    for para in paras:
        h = han(para)
        if SCENE.match(para):
            flush(); buf = para; continue
        if h > max_len:
            flush(); out.append(para); continue
        if not buf:
            buf = para; continue
        if han(buf) + h <= max_len:
            sep = "" if buf.rstrip()[-1:] in END else "。"
            buf = buf.rstrip() + sep + para
            continue
        flush(); buf = para
    flush()
    return out


# ---------- 阶段2：四拍重写 ----------
SYS = """重写这段小说叙述，加一个「不对劲」——让人物察觉到一个反常的细节，并推出判断与代价。

四步（必须融成一段**自然的小说文字**）：
1. 一个具体物件/动作
2. 它哪里反常
3. 由此推出什么
4. 这对人物是什么代价

硬约束（违反即作废）：
- 保持第三人称（"他/沈砚"，不能写成"我"）
- **不许发明原文没有的内容**：不新增物件、不新增**事件/情节**、不新增人物。
  只要原文没写的事（如"纸张被调包""纸下垫了冷布"），一律不许出现
- **不许连续以同一主语开头**（上一段若以"沈砚"开头，这段换个起法：
  从物件、动作、声音、别人的反应起）
- **不许在段尾反复下总结**：禁止"失去了翻案的筹码/凭证/最后的机会"
  这类跟读者解释意义的句子。代价要**落在具体动作或身体反应上**
- **绝对不许出现「判断：」「代价：」「说明：」「据此：」这类分析标签**，
  四步要融进叙事里，读者看不出你在按模板写
- **不许重复上一段写过的内容**（换个观察点）
- 不许过度修饰（禁空泛比喻、宏大词）
- 不许用「并非…而是…」句式硬转
- 篇幅 100~{max_len} 字
- 只输出重写后的这一段

【上一段（已定稿）】
{before}

【要重写的段落（{orig_len} 字）】
{selected}

【下一段】
{after}
"""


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


def rewrite(paras, min_len=55, max_len=100, verbose=True):
    """只改 ≥min_len 的叙述段。返回改动记录。"""
    changed = []
    targets = [i for i, p in enumerate(paras) if han(p) >= min_len and not is_dialog(p)]
    if verbose:
        print(f"  可改叙述段 {len(targets)} 个")
    for k, i in enumerate(targets, 1):
        before = paras[i-1] if i > 0 else ""
        after = paras[i+1] if i+1 < len(paras) else ""
        ol = han(paras[i])
        ml = max(115, ol + 10)
        if verbose:
            print(f"  [{k}/{len(targets)}] 段{i+1} {ol}字 …", end=" ", flush=True)
        r = call(SYS.format(before=before[-180:] or "（无）", selected=paras[i],
                            after=after[:180] or "（无）", orig_len=ol, max_len=ml))
        if not r:
            if verbose: print("失败")
            continue
        t = r.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
        t = re.sub(r"^[①②③④]\s*(看见|不对劲|推出去|落到我)[：:]\s*", "", t.strip()).strip()
        t = t.replace("\n", "")
        for w in META_LABEL:
            t = t.replace(w, "")
        if not t or han(t) < 30:
            if verbose: print("过短跳过")
            continue
        if han(t) > ml * 1.12:
            if verbose: print(f"拒收({han(t)}字)")
            continue
        changed.append({"idx": i, "old": paras[i], "new": t,
                        "turn": bool(TURN.search(t))})
        paras[i] = t
        if verbose:
            print(f"→ {han(t)}字 {'✓' if TURN.search(t) else '✗'}")
    return paras, changed


# ---------- 阶段3：判据验收 ----------
def run_check(name, path):
    p = CHECKS / name
    if not p.is_file():
        return None
    r = subprocess.run([sys.executable, "-X", "utf8", str(p), "--file", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip(), r.returncode


def verify(path, verbose=True):
    """跑判据并给出结论。
    ⚠ 2026-11-27 修：原版只看第一个含"｜"的行就判 verdict，
    而 cliches_check 的表头行也含"｜"，导致 P1 被误显示成 OK（漏报）。
    现改为按检查器输出里真实的 "P1: 1" / "P2: 1" 汇总行判。
    """
    checks = [("turn_check.py", "转折率"),
              ("style_baseline_check.py", "悬空设景"),
              ("para_split_check.py", "段落密度"),
              ("cliches_check.py", "认知动词+陈词")]
    res = {}
    for fn, label in checks:
        out = run_check(fn, path)
        if not out:
            continue
        txt, code = out
        # verdict 只看汇总行。注意各检查器汇总行格式是
        # "P0: 0  P1: 1  P2: 0"（同一行），不是单行 "P1: 1"
        m1 = re.search(r"P1:\s*(\d+)", txt)
        m2 = re.search(r"P2:\s*(\d+)", txt)
        n1 = int(m1.group(1)) if m1 else 0
        n2 = int(m2.group(1)) if m2 else 0
        verdict = "P1（拦）" if n1 > 0 else ("P2" if n2 > 0 else "OK")
        # 详情行：优先取含"汉字"的那行（各检查器都有）
        line = next((l for l in txt.split("\n") if "汉字" in l), "")
        res[label] = {"line": line.strip(), "verdict": verdict}
        if verbose:
            mark = "✗" if verdict.startswith("P1") else ("!" if verdict == "P2" else "✓")
            print(f"  {mark} {label}: {verdict}")
            if line.strip():
                print(f"    {line.strip()}")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--merge-max", type=int, default=110)
    ap.add_argument("--min-len", type=int, default=55)
    ap.add_argument("--apply", action="store_true", help="覆盖原稿（会先备份）")
    ap.add_argument("--dry", action="store_true", help="只重组，不改写")
    ap.add_argument("--out")
    a = ap.parse_args()

    src = BOOKS / a.book / "chapters" / f"第{a.chapter:02d}章.md"
    if not src.is_file():
        print(f"找不到原章: {src}"); sys.exit(2)

    TMP.mkdir(exist_ok=True)
    text = src.read_text(encoding="utf-8")
    paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
    print(f"=== 原稿 {src.name}：{len(paras)} 段 / {han(text)} 汉字 ===")

    print("\n[1/4] 重组段落（不改字）")
    paras = resegment(paras, a.merge_max)
    narr = [p for p in paras if han(p) >= 25 and not is_dialog(p)]
    print(f"  → {len(paras)} 段｜叙述段 {len(narr)}"
          f"｜段长中位 {sorted(han(p) for p in narr)[len(narr)//2] if narr else 0}")

    if a.dry:
        dest = pathlib.Path(a.out) if a.out else TMP / f"第{a.chapter:02d}章_重组版.md"
        dest.write_text("\n\n".join(paras), encoding="utf-8", newline="\n")
        print(f"\n[dry] 已写 {dest}")
        verify(dest)
        return

    print("\n[2/4] 四拍重写")
    paras, changed = rewrite(paras, a.min_len)
    new = "\n\n".join(paras)
    print(f"  → {han(new)} 汉字｜改 {len(changed)} 段")

    dest = pathlib.Path(a.out) if a.out else TMP / f"第{a.chapter:02d}章_返修版.md"
    dest.write_text(new, encoding="utf-8", newline="\n")
    print(f"\n[3/4] 判据验收（{dest.name}）")
    verify(dest)

    print("\n[4/4] 人抽读（必须看）")
    for c in changed[:6]:
        print(f"\n  --- 段{c['idx']+1} {'✓转折' if c['turn'] else '✗无转折'} ---")
        print(f"  原：{c['old'][:90]}")
        print(f"  改：{c['new'][:110]}")
    print(f"\n  ⚠ 判据全绿 ≠ 文章能用。请逐段读一遍，确认是人话、无重复、无元语言。")
    print(f"  确认后再 --apply 覆盖，或用编辑器逐段采用。")

    if a.apply:
        ARCH.mkdir(exist_ok=True)
        bak = ARCH / f"第{a.chapter:02d}章_改造前_{datetime.now():%Y%m%d_%H%M%S}.md"
        bak.write_text(text, encoding="utf-8", newline="\n")
        dest.write_text(new, encoding="utf-8", newline="\n")
        src.write_text(new, encoding="utf-8", newline="\n")
        print(f"\n已覆盖原稿（备份 {bak.name}）")


if __name__ == "__main__":
    main()
