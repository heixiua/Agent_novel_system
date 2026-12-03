# -*- coding: utf-8 -*-
"""pre_research.py —— 写前考据（照马良"先考据再动笔"，2026-11-27 新增）

## 为什么（出资人的核心质问）
> "马良写作的时候，你投喂了什么内容给它？它生成的第一章明显质量更好"
> "为什么在我们这里就不行？"

**实测答案**：给马良 56 字，它自己做了三件事：
1. 查太清元年 / 侯景于547年正月降梁 / 梁武帝纳侯景（朱异主纳）
2. 查市籍制度（南朝商贾有市籍，市籍之家不得入仕）
3. 选定"乱世前夜"这个有张力的时间点，先设计章末，再写

**我们有 354KB 原始史料 + 4 篇考据卡，但从没在"动笔前"用过。**
作家拿到的只有大纲里"侯景""台城"两个词。

## 这个脚本做三件事
1. **按本章场景选史料**：从 `materials/原文/_index.json` 的 why 字段，
   挑出与本章场景相关的 2~3 部（如公堂戏 → 世说新语·言语 + 南史侯景传）
2. **捞出本章可用的具体史实**：让考据模型从史料片段里抽
   「人名 / 官职 / 制度 / 器物 / 时间点 / 一句原话语感」，**必须给原文出处**
3. **输出"本章史实卡"**：300~500 字，随任务卡一起给作家

## 禁区（照马良的技能边界）
- **只给史实，不给情节设计**（情节是作家/总控的事）
- **每条必须能指出原文位置**，找不到就不写
- **不许把后世制度套到梁代**（考据卡 02 的使用边界明写）
- 不写正文、不改大纲

## 用法
  python pre_research.py --book 我在南梁写死法 --chapter 3 --scene "公堂审案"
  python pre_research.py --book 我在南梁写死法 --chapter 3 --write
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


def load_index(bd: pathlib.Path) -> dict:
    p = bd / "materials" / "原文" / "_index.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("fetched", {})


def pick_sources(idx: dict, scene: str, chapter: int, k: int = 3) -> list[tuple[str, dict]]:
    """按场景挑史料：用 index 里的 why/label 做关键词匹配。"""
    KEY = {
        "公堂": ["言语", "文学传", "侯景"],
        "审": ["言语", "文学传"],
        "书铺": ["文学传", "德行"],
        "抄": ["文学传", "德行"],
        "士人": ["德行", "言语"],
        "对白": ["言语", "德行"],
        "侯景": ["侯景"],
        "战": ["侯景"],
        "萧": ["萧宏"],
        "令仪": ["萧宏"],
        "官": ["文学传"],
        "诏": ["文学传", "全梁文"],
        "制": ["文学传"],
    }
    keys = set()
    for kw, srcs in KEY.items():
        if kw in scene:
            keys.update(srcs)
    scored = []
    for name, meta in idx.items():
        if meta.get("status") != "ok" or not meta.get("file"):
            continue
        txt = f"{meta.get('label','')} {meta.get('why','')}"
        score = sum(2 if k in txt else 0 for k in keys)
        # 言语/德行永远对语感有用，给底分
        if "世說新語" in name:
            score += 1
        scored.append((score, name, meta))
    scored.sort(key=lambda x: -x[0])
    return [(n, m) for _, n, m in scored[:k]]


def excerpt(path: pathlib.Path, max_chars: int = 6000) -> str:
    s = path.read_text(encoding="utf-8", errors="replace")
    return s[:max_chars]


SYS = """你是这本书的**考据员**。

## 你的唯一职责
从给你的史料片段里，捞出**这一章真正能用的具体史实**，做成"本章史实卡"。
作家拿着它能写出有质感、不出错的细节。

## 你的禁区（违反即作废）
- **只给史实，不给情节设计**（情节由作家和总控定，不许替他们编戏）
- **每一条必须能指出原文出处**（哪部书、哪句原话）。找不到就不写，绝不"合理推测"。
- **不许把后世（唐以后）的官名、科举用语套到梁代**
- 不写正文、不改大纲、不评价文笔

## 输出格式（严格照抄）
# 本章史实卡 · 第NN章

## 一、本章能用的人与官职
| 人/职 | 史实（一句） | 原文出处 |
|---|---|---|

## 二、制度与器物（能落进细节的）
| 项 | 史实 | 原文出处 |
|---|---|---|

## 三、时间点与天时
（年号/月份/节气/天气，注明"史书明载"或"据XX推"）

## 四、一句可参照的语感原话
> 「原文一句」（出处）
（说明这句的语感特征：句式/用词/节奏，供作家学语域，**不许照抄情节**）

## 五、本章禁写（考据边界）
（根据史料，哪些东西这个时代还没有/不该出现）
"""


def build_prompt(scene: str, chapter: int, sources: list[tuple[str, dict]],
                 excerpts: list[tuple[str, str]], task_card: str, kaoju: str) -> str:
    src_block = "\n\n".join(
        f"【{name}（{meta.get('label','')}｜{meta.get('why','')}）】\n{ex}"
        for (name, meta), (_, ex) in zip(sources, excerpts))
    return f"""请为第 {chapter} 章做写前考据。

【本章场景】{scene}

【已知考据卡（权威，优先采信）】
{kaoju[:2500]}

【任务卡（了解这章要写什么，但你不许替它设计情节）】
{task_card[:1500]}

【史料原文片段（从这里捞，每条都要标出处）】
{src_block}

请按 system 里给的格式输出"本章史实卡"。只输出 Markdown，不要解释。"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--scene", default="", help="本章场景关键词，如「公堂审案」")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--k", type=int, default=3, help="挑几部史料")
    a = ap.parse_args()

    bd = BOOKS / a.book
    idx = load_index(bd)
    if not idx:
        print("找不到 materials/原文/_index.json"); sys.exit(2)

    scene = a.scene or "公堂"
    sources = pick_sources(idx, scene, a.chapter, a.k)
    print(f"=== 写前考据 · 第{a.chapter}章 ===")
    print(f"场景关键词：{scene}")
    print(f"选中史料 {len(sources)} 部：")
    excerpts = []
    for name, meta in sources:
        p = bd / "materials" / "原文" / meta["file"]
        ex = excerpt(p, 5000)
        excerpts.append((name, ex))
        print(f"  ✓ {meta.get('label','')}（{han(ex)}汉字）— {meta.get('why','')}")

    # 考据卡
    kaoju = ""
    kd = bd / "materials" / "考据卡"
    if kd.is_dir():
        for f in sorted(kd.glob("*.md")):
            kaoju += f.read_text(encoding="utf-8") + "\n\n"

    # 任务卡
    task = ""
    for p in [bd / "chapters" / f"第{a.chapter:02d}章" / "任务卡.md",
              bd / "chapters" / f"第{a.chapter:02d}章.md"]:
        if p.is_file():
            task = p.read_text(encoding="utf-8")[:2000]
            break

    prompt = build_prompt(scene, a.chapter, sources, excerpts, task, kaoju)
    print(f"\n调用考据模型（researcher 角色）…")
    r = chat(prompt, role="researcher", system=SYS,
             temperature=0.3, max_tokens=2500, timeout=300)
    if not r.get("ok"):
        print(f"失败：{r.get('error')}"); sys.exit(1)
    md = r["text"].strip()
    if md.startswith("```"):
        md = md.split("\n", 1)[-1].rsplit("```", 1)[0]
    print(f"→ {r['latency']}s via {r['via']}｜史实卡 {han(md)} 汉字\n")
    print("=" * 50)
    print(md[:2200])

    if a.write:
        dest = bd / "materials" / "史实卡" / f"第{a.chapter:02d}章.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(md, encoding="utf-8", newline="\n")
        print(f"\n已写 {dest}")


if __name__ == "__main__":
    main()
