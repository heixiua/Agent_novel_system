# -*- coding: utf-8 -*-
"""伏笔信息差标注：照马良"伏笔时间卡"的核心维度——分开「读者已知」与「作者答案」。

为什么需要：
  我们的 foreshadow.json 只有 planted_chapter / planned_recover_chapter / status，
  **没有"读者此刻知道什么、作者手里握着什么答案"**。
  而这个维度决定了：写某章时，该让读者知道多少、该瞒多少。
  马良的"伏笔回收局"就是干这个的。

三个字段（写进每条 item 的 info_gap 下）：
  reader_known  读者已知：到当前章，读者能看到/推出的事实（不是全部真相）
  author_answer 作者答案：真相是什么（可能要到回收章才揭）
  reveal_chapter 真相揭示章：作者答案变成读者已知的那一章

用法：
  python foreshadow_gap.py --book 我在南梁写死法            # 看缺口
  python foreshadow_gap.py --book 我在南梁写死法 --init     # 生成待填模板（不改原文件）
  python foreshadow_gap.py --book 我在南梁写死法 --report   # 按章列"读者该知道什么"
"""
from __future__ import annotations
import argparse, json, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
TEMPLATE = WB / "_foreshadow_gap_template.json"


def load(book: str):
    p = BOOKS / book / "canon" / "foreshadow.json"
    return p, json.loads(p.read_text(encoding="utf-8"))


def gap_of(item: dict) -> dict:
    """返回该条的信息差状态。兼容多种写法。"""
    g = item.get("info_gap") or {}
    text = f"{item.get('content','')} {item.get('notes','')}"
    # 兼容老写法：notes 里显式标注
    if not g:
        rk = author = None
        if "读者已知：" in text:
            rk = text.split("读者已知：", 1)[1].split("｜")[0].strip()
        if "作者答案：" in text:
            author = text.split("作者答案：", 1)[1].split("｜")[0].strip()
        if rk or author:
            g = {"reader_known": rk, "author_answer": author}
    return {
        "reader_known": g.get("reader_known"),
        "author_answer": g.get("author_answer"),
        "reveal_chapter": g.get("reveal_chapter"),
        "complete": bool(g.get("reader_known") and g.get("author_answer")),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--init", action="store_true", help="生成待填模板")
    ap.add_argument("--report", action="store_true", help="按章输出读者应知")
    a = ap.parse_args()

    path, d = load(a.book)
    items = d.get("items", [])

    if a.init:
        tpl = {}
        for x in items:
            g = gap_of(x)
            tpl[x["id"]] = {
                "_content": (x.get("content") or "")[:120],
                "_notes": (x.get("notes") or "")[:200],
                "_type": x.get("type"),
                "_planted": x.get("planted_chapter"),
                "_recover": x.get("planned_recover_chapter"),
                "reader_known": g["reader_known"] or "",
                "author_answer": g["author_answer"] or "",
                "reveal_chapter": g["reveal_chapter"] or x.get("planned_recover_chapter"),
            }
        TEMPLATE.write_text(json.dumps(tpl, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已生成待填模板：{TEMPLATE.name}（{len(tpl)} 条）")
        print("填好 reader_known / author_answer 后，用 --apply 合并回 foreshadow.json")
        return

    missing, done = [], []
    for x in items:
        g = gap_of(x)
        (done if g["complete"] else missing).append((x, g))

    print(f"=== 《{a.book}》伏笔信息差 ===")
    print(f"完整标注 {len(done)} 条 / 缺 {len(missing)} 条（共 {len(items)}）\n")

    if missing:
        print("缺标注的：")
        for x, g in missing:
            lack = []
            if not g["reader_known"]:
                lack.append("读者已知")
            if not g["author_answer"]:
                lack.append("作者答案")
            print(f"  {x['id']:<8} 埋{x.get('planted_chapter')} 收{x.get('planned_recover_chapter')}"
                  f"  缺：{'/'.join(lack)}")
            print(f"      {(x.get('content') or '')[:70]}")

    if a.report:
        print("\n=== 按章：读者在第N章应该知道什么（只列已标注的）===")
        # 按 planted 排序，标注 reveal_chapter
        rows = []
        for x in items:
            g = gap_of(x)
            if not g["complete"]:
                continue
            rows.append({
                "id": x["id"],
                "planted": x.get("planted_chapter") or 0,
                "reveal": g["reveal_chapter"] or x.get("planned_recover_chapter") or 9999,
                "reader_known": g["reader_known"],
                "author_answer": g["author_answer"],
            })
        rows.sort(key=lambda r: r["planted"])
        for r in rows:
            print(f"\n{r['id']}  埋于{r['planted']} → 揭示于{r['reveal']}")
            print(f"  读者已知：{r['reader_known']}")
            print(f"  作者答案：{r['author_answer']}")
        if not rows:
            print("（还没有完整标注的条目）")


if __name__ == "__main__":
    main()
