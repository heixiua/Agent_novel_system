# -*- coding: utf-8 -*-
"""真人基准带统计：照马良写作的两条文风规则，统计五本神作的每万字密度。

规则1  1-2字独词句：一个句子只有 1~2 个汉字（如「说。」「停住。」「蘸墨。」）
规则2  悬空设景短段：一个段落很短(<=25汉字)，且只写景/动作、不含对话、不推进
       （启发式：无引号对话 + 无转折/因果连词 + 无「决定/知道/明白/答应」类推进词）

输出：每本 + 合计的 每万字密度，并与我方章节对比。
用法：python style_baseline.py [--sample 万字]
"""
from __future__ import annotations
import argparse, json, re, pathlib, statistics

ROOT = pathlib.Path(__file__).resolve().parents[2]
CORPUS = ROOT / "novel_engine_local" / "07_资料" / "研究资料" / "蒸馏语料"
CHAPTERS = ROOT / "novel_engine_local" / "02_书库" / "我在南梁写死法" / "chapters"
OUT = pathlib.Path(__file__).resolve().parent.parent / "_style_baseline.json"

HAN = re.compile(r"[\u4e00-\u9fff]")
# 句子切分：先按句末标点切，但保留引号内容完整（对白里的句号不切）
SENT_SPLIT = re.compile(r"[。！？…]+")

def strip_quotes(s: str) -> str:
    """去掉成对/不成的引号，用于判句长。"""
    return re.sub(r"[“”「」『』\"]", "", s).strip()

# 推进词：出现即认为该段在推进剧情，不算悬空设景
PROGRESS = set("决定 知道 明白 答应 拒绝 承认 发现 想到 记起 认出 猜 问 答 说 喊 叫 骂 "
               "拒 应 许 判 定 认 疑 信 怕 恨 爱 气 急 慌 惊 恐 怒 笑 哭".split())
# 转折/因果连词
CONNECT = set("但 却 可 所以 因为 于是 于是乎 因此 然 而 反 倒 偏偏 竟 果然 原来".split())
DIALOG = re.compile(r"[“”「」『』\"]")
# 主动作动词：出现则视为在推进（不是纯设景）
ACTION = set("走 坐 站 跪 抬 推 拉 递 接 写 拿 放 起 落 转 回 开 关 进 出 奔 跑 停 靠 扶 按 扯 撕".split())
SPEECH = set("说 问 答 道 骂 喊 叫 应 喝 笑 哭 念".split())


def han_count(s: str) -> int:
    return len(HAN.findall(s))


def split_sentences(text: str):
    """切句：对白（引号内）整体算一句，不在引号内部按句号切。
    这样「“抄过。”他说。」会切成两句：`“抄过。”他说`，不会被切成 `“抄过`。
    另：长度为 0 的几个字（如单独的 `”`）不返回。
    """
    out = []
    buf = []
    depth = 0
    for ch in text:
        if ch in "“「『":
            depth += 1
        elif ch in "”」』":
            depth = max(0, depth - 1)
            buf.append(ch)
            continue
        if ch in "。！？…" and depth == 0:
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
            continue
        buf.append(ch)
    s = "".join(buf).strip()
    if s:
        out.append(s)
    return out


def split_paras(text: str):
    for p in re.split(r"\n\s*\n|\n", text):
        p = p.strip()
        if p:
            yield p


# 目录/元数据行：章节标题、Table of Contents 等，必须排除（否则被误判成短段）
TOC = re.compile(r"^(第[一二三四五六七八九十百零〇\d]+[章节回卷]|Table\s*Of\s*Contents|目录|Contents|楔子|序章|尾声)")
META = re.compile(r"^(作者|简介|内容简介|出版社|字数|更新)")


def clean_text(text: str) -> str:
    """去掉 BOM、目录行、元数据行。"""
    lines = []
    for l in text.split("\n"):
        s = l.lstrip("\ufeff").strip()
        if not s:
            lines.append("")
            continue
        if TOC.match(s) or META.match(s):
            continue
        lines.append(l)
    return "\n".join(lines)


def count_short_words(text: str) -> int:
    """1-2 字独词句：单句去掉引号后汉字数 1~2（对白整体算一句，不误判）"""
    n = 0
    for s in split_sentences(text):
        h = han_count(strip_quotes(s))
        if 1 <= h <= 2:
            n += 1
    return n


def count_dangling_paras(text: str, max_han: int = 16) -> int:
    """悬空设景短段（收紧版启发式）：
    只有同时满足才判：
      ① 段落汉字 <= max_han（很短）
      ② 该段是独立成段的（前后都是换行，不是长段的一部分）
      ③ 不含引号对白
      ④ 不含任何推进词 / 转折因果词
      ⑤ 不含人物主动动作的强动词（走/坐/站/跪/抬/推/拉/递/接/写/拿/放）
         ——这些动作往往在推进，不是纯设景
      ⑥ 段落里没有“说/问/答/道”这类言语动词
    """
    n = 0
    for p in split_paras(text):
        h = han_count(p)
        if not (1 <= h <= max_han):
            continue
        if DIALOG.search(p):
            continue
        if any(w in p for w in PROGRESS) or any(w in p for w in CONNECT):
            continue
        if any(w in p for w in ACTION):
            continue
        if any(w in p for w in SPEECH):
            continue
        n += 1
    return n


def analyze(text: str) -> dict:
    text = clean_text(text)
    h = han_count(text)
    if h == 0:
        return {"han": 0}
    sw = count_short_words(text)
    dp = count_dangling_paras(text)
    return {
        "han": h,
        "short_words": sw,
        "dangling": dp,
        "short_per_10k": round(sw / h * 10000, 2),
        "dangling_per_10k": round(dp / h * 10000, 2),
        "paras": sum(1 for _ in split_paras(text)),
        "sents": sum(1 for _ in split_sentences(text)),
    }


def read_text(p: pathlib.Path) -> str:
    for enc in ("utf-8", "gb18030", "utf-16"):
        try:
            return p.read_text(encoding=enc)
        except Exception:
            continue
    return p.read_text(encoding="utf-8", errors="replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0, help="每本取前 N 汉字（0=全本，耗时）")
    a = ap.parse_args()

    results = {}
    for f in sorted(CORPUS.glob("*.txt")):
        text = read_text(f)
        if a.sample:
            text = text[: a.sample * 2]  # 粗略：汉字约占一半字符
        r = analyze(text)
        results[f.stem] = r
        print(f"{f.stem:<16} 汉字{r['han']:>7}  独词句{r['short_words']:>5}"
              f" ({r['short_per_10k']:>6}/万字)  悬空段{r['dangling']:>5}"
              f" ({r['dangling_per_10k']:>6}/万字)")

    # 汇总真人基准带（中位数 + 区间）
    if results:
        sw_vals = [v["short_per_10k"] for v in results.values() if v.get("han")]
        dp_vals = [v["dangling_per_10k"] for v in results.values() if v.get("han")]
        summary = {
            "short_per_10k": {
                "min": min(sw_vals), "max": max(sw_vals),
                "median": round(statistics.median(sw_vals), 2),
            },
            "dangling_per_10k": {
                "min": min(dp_vals), "max": max(dp_vals),
                "median": round(statistics.median(dp_vals), 2),
            },
        }
        print("\n=== 真人基准带（五本神作）===")
        print(f"1-2字独词句   {summary['short_per_10k']['min']} ~ "
              f"{summary['short_per_10k']['max']} /万字（中位 "
              f"{summary['short_per_10k']['median']}）")
        print(f"悬空设景短段  {summary['dangling_per_10k']['min']} ~ "
              f"{summary['dangling_per_10k']['max']} /万字（中位 "
              f"{summary['dangling_per_10k']['median']}）")
        results["_summary"] = summary

    # 我方章节对比
    print("\n=== 我方章节 ===")
    mine = {}
    for f in sorted(CHAPTERS.glob("第*.md")):
        r = analyze(read_text(f))
        mine[f.stem] = r
        if r.get("han"):
            print(f"{f.stem:<10} 汉字{r['han']:>6}  独词句{r['short_words']:>4}"
                  f" ({r['short_per_10k']:>6}/万字)  悬空段{r['dangling']:>4}"
                  f" ({r['dangling_per_10k']:>6}/万字)")
    results["_mine"] = mine

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已存 {OUT}")


if __name__ == "__main__":
    main()
