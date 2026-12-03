# -*- coding: utf-8 -*-
"""四拍完整度分析（先做统计，不做判据）——校准用。

四拍：
  ①看见   具体物件/动作（名词+量词、可指认的实体）
  ②不对劲  反常/对比标记（却/但/反而/偏偏/倒/不对劲/奇怪/反常/竟）
  ③推出去  推断标记（说明/可见/意味着/想必/大概/怕是/这才/原来/总不会）
  ④落到我  代价落到人（我/他/她 + 命/死/代价/背/落到/活/保/命值/账）

先跑五本神作 + 马良章 + 我们章，看各拍的分布，
再决定能不能做判据（避免又一次拍阈值）。
"""
from __future__ import annotations
import re, pathlib, statistics, sys, random

HAN = re.compile(r"[\u4e00-\u9fff]")
TOC = re.compile(r"^(第[一二三四五六七八九十百零〇\d]+[章节回卷]|目录|Contents|楔子|序章|尾声)")
META = re.compile(r"^(作者|简介|内容简介|出版社|字数|更新)")

# ① 看见：具体名词/量词（粗筛：有量词或具体物）
SEE = re.compile(r"[一二三四五六七八九十几半]\s*[个只条张页本册块方管枚道件份把碗片寸尺步炷]"
                 r"|(砚|笔|纸|册|账|名录|砖|绳|灯|墨|印|门|窗|阶|檐|袖|手|指|眼|脸|领|袄|毡|"
                 r"饼|蛋|汤|钱|铜|布|雪|雨|水|风|光|影|灰|灰烬|木|石|铁|刀|锁|闩)")
# ② 不对劲：反常/对比
ODD = re.compile(r"(却|但|可|反而|偏偏|倒|竟|居然|不对劲|奇怪|反常|异样|不对|反常|"
                 r"偏偏|谁知|不料|没想|竟然)")
# ③ 推出去：推断
INFER = re.compile(r"(说明|可见|意味着|想必|大概|怕是|恐怕|这才|原来|总不会|一定是|必是|"
                   r"看来|想必是|可见得|分|推|所以|因此|就是说)")
# ④ 落到我：代价落到人
STAKE = re.compile(r"(命|死|活|代价|背|落到|值(多少|不值)|账|还|欠|赔|保|完|废|"
                   r"这口锅|坐实|典|徒|杖|斩|流|刑)")


def han(s: str) -> int:
    return len(HAN.findall(s))


def clean(text: str) -> str:
    """去 BOM / 目录行 / 元数据行。
    关键：过滤掉的行要**整行删除**（不是替换成空行），否则会造出假段落边界。
    """
    out = []
    for l in text.split("\n"):
        s = l.lstrip("\ufeff").strip()
        if not s:
            out.append("")
            continue
        if TOC.match(s) or META.match(s):
            continue                    # 整行删除，不留空位
        out.append(l)
    return "\n".join(out)


def paras_of(t: str):
    """切段。
    语料有两种排版：①空行分段 ②单换行分行（无空行）。
    判据：若「空行分段数」明显少于「非空行数/3」，说明是第②种或空行稀疏，改用累加切分。
    """
    blocks = [b.strip() for b in re.split(r"\n\s*\n", t) if b.strip()]
    lines = [l.strip() for l in t.split("\n") if l.strip()]
    # 空行稀疏（或没有）→ 累加到约 60 汉字算一段
    if not blocks or len(blocks) < max(3, len(lines) // 3):
        merged, buf, cnt = [], [], 0
        for l in lines:
            buf.append(l)
            cnt += han(l)
            if cnt >= 60:
                merged.append("".join(buf))
                buf, cnt = [], 0
        if buf:
            merged.append("".join(buf))
        return merged
    return blocks


def beats_of(para: str) -> dict:
    """返回该段命中了哪几拍。"""
    return {
        "see": bool(SEE.search(para)),
        "odd": bool(ODD.search(para)),
        "infer": bool(INFER.search(para)),
        "stake": bool(STAKE.search(para)),
    }


def analyze(text: str, label: str, min_han: int = 25):
    t = clean(text)
    paras = paras_of(t)
    # 只看叙述段（>=min_han 字，排除短对白行）
    narr = [p for p in paras if han(p) >= min_han and '“' not in p]
    if not narr:
        return None
    full4 = 0
    counts = {"see": 0, "odd": 0, "infer": 0, "stake": 0}
    for p in narr:
        b = beats_of(p)
        if all(b.values()):
            full4 += 1
        for k in counts:
            if b[k]:
                counts[k] += 1
    n = len(narr)
    return {
        "label": label, "narr_paras": n,
        "full4": full4, "full4_ratio": full4 / n * 100,
        **{f"{k}_ratio": v / n * 100 for k, v in counts.items()},
    }


def main():
    CORPUS = pathlib.Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\novel_engine_local\07_资料\研究资料\蒸馏语料")
    random.seed(5)
    print("=== 神作随机切片（各约 3 万汉字）===")
    print(f'{"书":<14}{"叙述段":>7}{"四拍全":>7}{"全%":>7}{"看见%":>7}{"不对劲%":>8}{"推测%":>7}{"代价%":>7}')
    allr = []
    for f in sorted(CORPUS.glob("*.txt")):
        for enc in ("utf-8", "gb18030"):
            try:
                s = f.read_text(encoding=enc); break
            except Exception:
                continue
        # 用字符长度定位，不混用汉字数
        L = len(s)
        if L < 60000:
            seg = s
        else:
            st = random.randint(0, L - 60000)
            seg = s[st:st + 60000]
        r = analyze(seg, f.stem)
        if r:
            allr.append(r)
            print(f'{r["label"]:<14}{r["narr_paras"]:>7}{r["full4"]:>7}{r["full4_ratio"]:>6.1f}%'
                  f'{r["see_ratio"]:>6.1f}%{r["odd_ratio"]:>7.1f}%{r["infer_ratio"]:>6.1f}%{r["stake_ratio"]:>6.1f}%')
        else:
            print(f'{f.stem:<14}  (无叙述段)')

    # 马良章
    ml = pathlib.Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\novel_engine_local\马良系统第一章.txt")
    if ml.is_file():
        r = analyze(ml.read_text(encoding="utf-8"), "马良章")
        if r:
            print(f'{r["label"]:<14}{r["narr_paras"]:>7}{r["full4"]:>7}{r["full4_ratio"]:>6.1f}%'
                  f'{r["see_ratio"]:>6.1f}%{r["odd_ratio"]:>7.1f}%{r["infer_ratio"]:>6.1f}%{r["stake_ratio"]:>6.1f}%')

    # 我们各章
    CH = pathlib.Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\novel_engine_local\02_书库\我在南梁写死法\chapters")
    for f in sorted(CH.glob("第*.md")):
        r = analyze(f.read_text(encoding="utf-8"), f.stem)
        if r:
            print(f'{r["label"]:<14}{r["narr_paras"]:>7}{r["full4"]:>7}{r["full4_ratio"]:>6.1f}%'
                  f'{r["see_ratio"]:>6.1f}%{r["odd_ratio"]:>7.1f}%{r["infer_ratio"]:>6.1f}%{r["stake_ratio"]:>6.1f}%')

    if allr:
        print("\n=== 神作四拍全比例分布 ===")
        v = sorted(r["full4_ratio"] for r in allr)
        print(f"  min={v[0]:.1f}%  中位={v[len(v)//2]:.1f}%  max={v[-1]:.1f}%")


if __name__ == "__main__":
    main()
