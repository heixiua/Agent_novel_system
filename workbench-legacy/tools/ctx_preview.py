# -*- coding: utf-8 -*-
"""ctx_preview.py —— 上下文装配可视化（照马良"发送前看到花费"）

## 马良的原文（官方博客）
> **省钱的前提是先能"看见"花费。马良写作在你发送前就实时估算这套装配大概要花多少 token。**
> 不用等扣了积分才后悔。

## 我们的现状
writer 注入 20+ 件 / 38.6K tokens，但作家完全看不到"这章到底装了什么"。
之前是出资人问起来，我手工 grep 才发现 22 个人物只用到 7 个、354KB 史料 0 引用。

## 这个工具做什么
发送前打印一张"装配清单"：
```
=== 第3章 · 上下文装配 ===
| 类别     | 文件                  | 字数  | 占比 | 状态 |
|---------|---------------------|-------|------|------|
| 规则     | canon/口径表.md       | 1200  | 3%   | 必读 |
| 考据     | 考据卡/01_侯景...     | 828   | 2%   | 新增 |
| 事实     | characters.json(裁剪10/22) | 3169 | 8% | 裁剪 |
| 档案     | 档案/第02章.md        | 680   | 2%   | 接章 |
| ...     |
合计 12,846 汉字 ≈ 19,269 tokens
```
- 标出**哪些是裁剪后省掉的**（让"减负"看得见）
- 标出**哪件最占地方**（找下一个该砍的）
- 标出**缺件**（文件不存在）

## 用法
  python ctx_preview.py --book 我在南梁写死法 --chapter 3
  python ctx_preview.py --book 我在南梁写死法 --chapter 3 --role qc
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
ENG = ROOT / "novel_engine_local" / "01_引擎"
sys.path.insert(0, str(ENG))
import roles

HAN = re.compile(r"[\u4e00-\u9fff]")
def han(s): return len(HAN.findall(s))


def categorize(rel: str) -> str:
    if "考据卡" in rel or "史实卡" in rel:
        return "考据"
    if rel.startswith("档案/"):
        return "档案"
    if "口径表" in rel or "硬约束" in rel or "规范" in rel or "风格范式" in rel:
        return "规则"
    if "characters" in rel or "foreshadow" in rel or "state" in rel or "clock" in rel:
        return "数据"
    if "卷纲" in rel or "卷弧" in rel or "总纲" in rel:
        return "大纲"
    if "正面样本" in rel or "DNA" in rel or "fingerprint" in rel:
        return "语感"
    return "其他"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--role", default="writer")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    bd = BOOKS / a.book
    files = roles.CTX_FILES.get(a.role, [])
    vol = roles._current_volume(bd, a.chapter)
    prev = (a.chapter - 1) if a.chapter > 1 else None

    rows = []
    total = 0
    for rel0 in files:
        rel = rel0.replace("{vol}", str(vol))
        if "{ch2}" in rel:
            rel = rel.replace("{ch2}", f"{a.chapter:02d}")
        if "{prev}" in rel:
            if prev is None:
                continue
            rel = rel.replace("{prev}", f"{prev:02d}")
        p = bd / rel
        if not p.is_file():
            rows.append({"cat": categorize(rel), "rel": rel, "han": 0, "status": "缺件"})
            continue
        s = p.read_text(encoding="utf-8", errors="replace")
        n = han(s)
        total += n
        status = "必读"
        note = ""
        if "考据卡" in rel or "史实卡" in rel or "档案/" in rel:
            status = "新增"
        # 裁剪标记
        if "characters.json" in rel:
            try:
                d = json.loads(s)
                cs = d.get("characters", [])
                status = f"全量{len(cs)}人"
                note = "建议用 ctx_slim 裁剪"
            except Exception:
                pass
        if "foreshadow.json" in rel:
            try:
                d = json.loads(s)
                status = f"全量{len(d.get('items',[]))}条"
                note = "建议用 ctx_slim 裁剪"
            except Exception:
                pass
        rows.append({"cat": categorize(rel), "rel": rel, "han": n,
                     "status": status, "note": note})

    # 按类别汇总
    by_cat = {}
    for r in rows:
        by_cat.setdefault(r["cat"], {"han": 0, "n": 0})
        by_cat[r["cat"]]["han"] += r["han"]
        by_cat[r["cat"]]["n"] += 1

    if a.json:
        print(json.dumps({"book": a.book, "chapter": a.chapter, "role": a.role,
                          "total_han": total, "tokens_est": int(total * 1.5),
                          "by_cat": by_cat, "rows": rows}, ensure_ascii=False, indent=1))
        return

    print(f"╔═══ 上下文装配 · 《{a.book}》第{a.chapter}章 · {a.role} ═══")
    print(f"║ 共 {len(rows)} 件 / {total:,} 汉字 ≈ {int(total*1.5):,} tokens\n")
    print(f"{'类别':<8}{'汉字':>7}{'占比':>7}  文件")
    print("─" * 78)
    for cat, v in sorted(by_cat.items(), key=lambda x: -x[1]["han"]):
        pct = v["han"] / total * 100 if total else 0
        print(f"{cat:<8}{v['han']:>7,}{pct:>6.1f}%  ({v['n']} 件)")
    print("\n" + "─" * 78)
    print(f"{'状态':<12}{'汉字':>7}  文件")
    for r in sorted(rows, key=lambda x: -x["han"]):
        st = r["status"]
        mark = "⚠" if "全量" in st or st == "缺件" else ("+" if st == "新增" else " ")
        note = f"  ← {r['note']}" if r.get("note") else ""
        print(f"{mark}{st:<11}{r['han']:>7,}  {r['rel']}{note}")

    biggest = max(rows, key=lambda x: x["han"]) if rows else None
    print("\n=== 诊断 ===")
    if biggest:
        print(f"  最占地方：{biggest['rel']}（{biggest['han']:,}字，"
              f"{biggest['han']/total*100:.0f}%）")
    waste = [r for r in rows if "全量" in r["status"]]
    if waste:
        print(f"  ⚠ {len(waste)} 件仍全量注入，可裁剪省 token：")
        for r in waste:
            print(f"     {r['rel']}（{r['han']:,}字）")
    missing = [r for r in rows if r["status"] == "缺件"]
    if missing:
        print(f"  ⚠ {len(missing)} 件缺件（第1章无档案属正常）：")
        for r in missing:
            print(f"     {r['rel']}")


if __name__ == "__main__":
    main()
