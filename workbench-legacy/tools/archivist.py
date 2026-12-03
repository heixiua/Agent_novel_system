# -*- coding: utf-8 -*-
"""archivist.py —— 档案员：按章记录事实（照马良 archive-keeping 技能）

## 马良的原话（这是设计依据，不是我编的）
> **整理档案**：把写好的章节整理进档案（档案/ 下按章的事实记录：
> 这一章实际发生了什么、角色与设定随章的变化、数值账、书中时间）。
> 档案员每写成一章后按它做；作者说「整理档案」「补档案」「更新档案」
> 「核对前后数值」时也用它。**只写 档案/，不改正文、章纲、角色、设定。**

**禁区是重点**：只写 档案/，不碰正文/章纲/角色/设定。

## 我们缺什么（实测）
- `character_state.json` 已有按章的 identity/condition/knows/unknown（还带行号，比马良细）
- **但缺**：① 没有 `档案/` 独立目录 —— 事实散在 6 个 canon 文件里，查一章要翻 6 处
  ② 没有「数值账」（items.json 有物品，没有"变化→结余"）
  ③ 没有按章时间线
  ④ **没有"这一章实际发生了什么"的独立叙事摘要**（现在只有结构化字段）

## 档案卡格式（照马良）
`02_书库/<书>/档案/第NN章.md`：
```markdown
# 档案 · 第NN章

## 这一章实际发生了什么
（3~6 句纯事实摘要，不评价、不抒情）

## 角色随章变化
| 人 | 章前 | 章后 | 依据 |
|---|---|---|---|

## 设定随章变化
（势力/地点/规则在正文里出现的新变化）

## 数值账
| 项 | 变化 | 结余 | 依据 |
|---|---|---|---|

## 书中时间
（日期 + 是正文写明还是推算）

## 待确认（正文与既有设定冲突）
（列出原句，交作者判断，不擅自改）
```

## 三种模式
- `--from-text`：从正文抽取（单个模型，快）
- `--from-diff`：对比上一章档案，只记变化（省 token）
- `--check`：只核对，不写（查"前后数值对不对"）

用法：
  python archivist.py --book 我在南梁写死法 --chapter 1 --from-text
  python archivist.py --book 我在南梁写死法 --chapter 1 --check
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
sys.path.insert(0, str(HERE))

from model_pool import chat

HAN = re.compile(r"[\u4e00-\u9fff]")


def han(s): return len(HAN.findall(s))


def load_chapter(bd: pathlib.Path, n: int):
    d = bd / "chapters"
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = d / name
        if p.is_file():
            return p.read_text(encoding="utf-8")
    return None


def load_prev_archive(bd: pathlib.Path, n: int):
    p = bd / "档案" / f"第{n-1:02d}章.md"
    return p.read_text(encoding="utf-8") if p.is_file() else None


def load_canon(bd: pathlib.Path) -> str:
    """档案员需要读的既有 canon（只读，不改）。"""
    parts = []
    for rel, cap in [("canon/口径表.md", 3000),
                     ("canon/character_state.json", 4000),
                     ("canon/items.json", 2000),
                     ("canon/clock.md", 2000)]:
        p = bd / rel
        if p.is_file():
            parts.append(f"【{rel}】\n{p.read_text(encoding='utf-8')[:cap]}")
    return "\n\n".join(parts)


SYS = """你是这本书的**档案员**。

## 你的唯一职责
把一章的正文整理成"这一章实际发生了什么"的事实记录，写进 `档案/第NN章.md`。

## 你的禁区（违反即作废）
- **只写 档案/，绝不允许改正文、章纲、角色、设定。**
- **只记正文写过的事**：正文没写的不补、不猜。
- **推不出来的数不编**：数值对不上时放进【待确认】，而不是凑一个结余。
- **冲突先列出来**：正文与既有设定矛盾时，列出原句，交作者决定以哪边为准，
  **不擅自改正文，也不擅自改设定**。
- 不评价文笔、不提修改建议——**那是章节诊断的活，不是你的**。

## 输出格式（严格照抄这个结构，不要加别的章节）
# 档案 · 第NN章

## 这一章实际发生了什么
（3~6 句纯事实：谁在哪做了什么、局面怎么变了。不评价、不抒情、不写"本节展现了…"）

## 角色随章变化
| 人 | 章前 | 章后 | 依据 |
|---|---|---|---|
（只列本章有变化的；章前栏若上一章档案没有，写"无档案"）

## 设定随章变化
（势力/地点/规则在正文里出现的新变化；没有就写"无"）

## 数值账
| 项 | 变化 | 结余 | 依据 |
|---|---|---|---|
（钱、物、期限这类可数的；对不上就写"对不上，待确认"）

## 书中时间
（日期 + 标注「正文写明」或「推算」）

## 待确认
（正文与既有设定的冲突，逐条列原句；没有就写"无"）
"""


def build_prompt(chapter_text: str, prev_archive: str | None, canon: str, n: int):
    if prev_archive:
        prev = f"\n【上一章档案（第{n-1}章）——用来算「章前」栏】\n{prev_archive[:2500]}\n"
    else:
        prev = "\n【上一章档案】无（本章是第 1 章）\n"
    return f"""请为第 {n} 章整理档案。

{prev}

【既有 canon（只读参考，不要改）】
{canon}

【第 {n} 章正文】
{chapter_text[:9000]}

请按 system 里给的格式输出档案卡。只输出 Markdown 档案本身，不要任何解释。"""


def parse_table_section(md: str, title: str) -> list[str]:
    """从档案卡里取某一节的行（用于 check）。"""
    m = re.search(rf"## {re.escape(title)}\s*\n(.*?)(?=\n## |\Z)", md, re.S)
    if not m:
        return []
    return [l.strip() for l in m.group(1).splitlines() if l.strip()]


def do_check(bd: pathlib.Path, n: int) -> dict:
    """核对：①档案卡齐全 ②数值账有没有"待确认" ③待确认节是否为空。"""
    p = bd / "档案" / f"第{n:02d}章.md"
    if not p.is_file():
        return {"ok": False, "error": f"第{n}章档案不存在"}
    md = p.read_text(encoding="utf-8")
    need = ["这一章实际发生了什么", "角色随章变化", "设定随章变化",
            "数值账", "书中时间", "待确认"]
    missing = [s for s in need if f"## {s}" not in md]
    values = parse_table_section(md, "数值账")
    pending = parse_table_section(md, "待确认")
    has_todo_num = any("待确认" in l or "对不上" in l for l in values)
    pending_real = [l for l in pending if l not in ("无", "（无）", "- 无")]
    return {"ok": not missing, "missing": missing,
            "数值待确认": has_todo_num,
            "冲突待确认": pending_real,
            "han": han(md), "path": str(p)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--from-text", action="store_true", help="从正文抽取（默认）")
    ap.add_argument("--check", action="store_true", help="只核对不写")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()

    bd = BOOKS / a.book
    n = a.chapter

    if a.check:
        r = do_check(bd, n)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return

    text = load_chapter(bd, n)
    if not text:
        print(f"找不到第{n}章正文"); sys.exit(2)
    prev = load_prev_archive(bd, n)
    canon = load_canon(bd)

    print(f"=== 档案员 · 第{n}章 ===")
    print(f"正文 {han(text)} 汉字｜上一章档案 {'有' if prev else '无'}"
          f"｜canon {han(canon)} 汉字")
    prompt = build_prompt(text, prev, canon, n)
    r = chat(prompt, role="archivist", system=SYS,
             temperature=0.2, max_tokens=3000, timeout=240)
    if not r.get("ok"):
        print(f"失败：{r.get('error')}"); sys.exit(1)
    md = r["text"].strip()
    if md.startswith("```"):
        md = md.split("\n", 1)[-1].rsplit("```", 1)[0]
    print(f"→ {r['latency']}s via {r['via']}｜档案 {han(md)} 汉字\n")

    # 校验结构完整
    need = ["这一章实际发生了什么", "角色随章变化", "设定随章变化",
            "数值账", "书中时间", "待确认"]
    missing = [s for s in need if f"## {s}" not in md]
    if missing:
        print(f"⚠ 档案缺节：{missing}")

    print("=" * 50)
    print(md[:2000])

    if a.write:
        dest = pathlib.Path(a.out) if a.out else bd / "档案" / f"第{n:02d}章.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(md, encoding="utf-8", newline="\n")
        print(f"\n已写 {dest}")


if __name__ == "__main__":
    main()
