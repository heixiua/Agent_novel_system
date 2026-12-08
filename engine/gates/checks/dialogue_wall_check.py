"""第十三查：对答墙与复读机（2026-11-18 新建）

为什么必须有这一查：readability_check v3 把「台词句占比 30–50%」当口径，
第1章实测 36%——落在区间里，工具全绿。可读者读到的是复读机。
原因：旧口径只数"台词句占总句数的比例"，不数**连续多少轮一问一答**、
不数**每轮多短**。36% 可以由 96 行里 35 行对答凑出来，其中 22 行是四五个字。
比例合规，墙照样立着——这就是"指标被单向优化"的第二次现形。

四条判据：
  R1 对答墙：连续 ≥3 轮对答，且其中 ≥2 轮 ≤12 汉字 → P1（这是"复读机"的骨架）
  R2 短答比：≤12 汉字的对答行 占全部对答行 >40% → P2
  R3 句内复读：同一句里 4–6 汉字片段出现 2 次（"还不上。还不上"） → P2
                （不判 P1：账数、对仗、口头禅会在这里命中，一律 P1 会误杀，
                 必须先人判）
  R4 邻行复读：相邻两行共有 ≥4 汉字片段 → P2
本查只判"读起来是不是机器"，不判内容对不对。

【行号口径】报的是**文件真实行号**（含空行计数），不是非空行序号。
2026-11-23 修：原来报非空行序号，返修照 L37 去翻文件第 37 行会落空，
指行失效等于没指。
"""
import argparse, json, re, sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


SYS = Path(__file__).resolve().parents[3]        # novel_engine 根
BOOKS = PATHS.library
# 对答行：整行以引号开头（纯对白段），或「某某说：“」式
DLG = re.compile(r"^[“「]|(说|问|答|道|骂|喊|叫)[，：]?[“「]")


def han(s):
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def ngrams(s, n):
    s = re.sub(r"[^\u4e00-\u9fff]", "", s)
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def load_waivers(book, ch):
    """人判豁免。2026-11-24 新增。

    背景：人 2026-11-23 写了 07_资料/研究资料/dialogue_wall人判豁免_除名碑第1章.md，
    逐条点了 4 段「合理复述」，但本检查器零处读它 → P1 恒 4 → REVISION 死循环。
    现在正式落点是 canon/waivers.json（结构化，机器可读），md 文书留作证据。
    段落行号会随改稿漂移，所以按「条数」扣减，不按行号匹配。
    """
    p = BOOKS / book / "canon" / "waivers.json"
    if not p.is_file():
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for w in d.get("waivers", []):
        try:
            same_ch = int(w.get("chapter")) == int(ch)
        except Exception:
            same_ch = str(w.get("chapter")) == str(ch)
        if same_ch and w.get("check") == "dialogue_wall":
            out.append(w)
    return out


def check_text(text, chapter=0, max_run=3, max_short=40.0):
    """对一段正文跑 R1–R4（2026-12-08 抽出，供 gate_service 直接调用）。

    原来只有 main() 能跑，体检接线只能调子进程读磁盘，编辑器未保存的稿检不到。
    chapter 只用于消息标签，0 表示“当前稿”。
    """
    lines = [(i + 1, s.strip()) for i, s in enumerate(text.split("\n")) if s.strip()]
    texts = [s for _, s in lines]
    idx = [k for k, (_, s) in enumerate(lines) if DLG.search(s)]
    label = f"第{chapter}章" if chapter else "当前稿"
    p1, p2 = [], []

    # R1
    runs, cur = [], []
    prev = None
    for i in idx:
        if prev is not None and i == prev + 1:
            cur.append(i)
        else:
            if cur:
                runs.append(cur)
            cur = [i]
        prev = i
    if cur:
        runs.append(cur)
    for r in runs:
        short = sum(1 for i in r if han(texts[i]) <= 12)
        if len(r) >= max_run and short >= 2:
            p1.append(f"[R1 P1] {label} L{lines[r[0]][0]}–L{lines[r[-1]][0]} "
                      f"连续 {len(r)} 轮对答，其中 {short} 轮 ≤12 汉字"
                      f"（短答成墙，读起来是复读机）")

    # R2
    short_all = sum(1 for i in idx if han(texts[i]) <= 12)
    ratio = short_all / len(idx) * 100 if idx else 0
    if ratio > max_short:
        p2.append(f"[R2 P2] {label} 短答（≤12 汉字）"
                  f"{short_all}/{len(idx)}＝{ratio:.0f}%，超 {max_short:.0f}%")

    # R3 句内复读（真实行号）
    for no, l in lines:
        s = re.sub(r"[^\u4e00-\u9fff]", " ", l)
        for k in range(len(s)):
            for L in (6, 5, 4):
                frag = s[k:k + L]
                if len(frag) == L and frag.count(" ") == 0 and s.count(frag) >= 2:
                    p2.append(f"[R3 P2] {label} L{no} 同句内「{frag}」重复 "
                              f"{s.count(frag)} 次（账数/对仗/口头禅多见，人判）｜{l[:30]}")
                    break
            else:
                continue
            break

    # R4 邻行复读（真实行号）
    for k in range(1, len(lines)):
        cm = ngrams(texts[k - 1], 4) & ngrams(texts[k], 4)
        if cm:
            p2.append(f"[R4 P2] {label} L{lines[k-1][0]}→L{lines[k][0]} "
                      f"相邻两行共有「{'、'.join(sorted(cm))}」｜{texts[k][:26]}")

    return {"p1": p1, "p2": p2, "lines": len(lines), "dialogue": len(idx), "label": label}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, action="append", required=True)
    ap.add_argument("--max-run", type=int, default=3)
    ap.add_argument("--max-short", type=float, default=40.0)
    a = ap.parse_args()
    p1, p2, missing_ch = [], [], []
    for n in a.chapter:
        f = None
        # 2026-11-26 C37 收口：先走统一取稿入口（章目录稿也能看见）
        try:
            import sys as _s
            import pathlib as _pl
            _s.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
            from chapter_locator import locate as _locate
            f = _locate(a.book, int(n))
        except Exception:  # noqa: BLE001
            f = None
        for c in (BOOKS / a.book / "chapters" / f"第{n:02d}章.md",
                  BOOKS / a.book / "chapters" / f"第{n:02d}章_最终定稿.md",
                  BOOKS / a.book / "chapters" / "定稿归档" / f"第{n:02d}章.md",
                  BOOKS / a.book / "chapters" / "定稿归档" / f"第{n:02d}章_最终定稿.md"):
            if c.exists():
                f = c
                break
        if not f:
            missing_ch.append(n)
            continue
        res = check_text(f.read_text(encoding="utf-8"), n, a.max_run, a.max_short)
        print(f"=== 对答墙 · 第{n:02d}章 · {f.name} ===")
        print(f"  非空行 {res['lines']}｜对答行 {res['dialogue']}"
              f"（{res['dialogue']/max(res['lines'],1)*100:.0f}%）｜行号为文件真实行号")
        p1.extend(res["p1"])
        p2.extend(res["p2"])

        # 人判豁免扣减（2026-11-24）：按 waiver 声明的条数，从本章新增的 P1 里扣
        for w in load_waivers(a.book, n):
            k = int(w.get("p1_waived") or 0)
            if k <= 0:
                continue
            this_ch = [x for x in p1 if f"第{n}章" in x]
            drop = this_ch[-k:] if len(this_ch) >= k else this_ch
            for x in drop:
                p1.remove(x)
            p2.append(f"[已豁免 P1×{len(drop)}] 第{n}章 dialogue_wall"
                      f"｜依据 {w.get('evidence','')}｜人判 {w.get('at','')}｜{w.get('reason','')}")

    print()
    for x in p1:
        print("  " + x)
    for x in p2:
        print("  " + x)
    if missing_ch:
        from _chapter_guard import missing
        return missing(a.book, missing_ch[0], f"本次共 {len(missing_ch)} 章找不到：{missing_ch}")
    print(f"\n合计 P1: {len(p1)}  P2: {len(p2)}  exit={1 if p1 else 0}")
    print("（本查判的是'读起来是不是机器'，不判内容对不对；R3/R4 命中含专名、账数的必要复现，人判）")
    return 1 if p1 else 0


if __name__ == "__main__":
    sys.exit(main())
