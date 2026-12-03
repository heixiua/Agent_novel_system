# -*- coding: utf-8 -*-
"""悬念时间线：照马良的形态，把 foreshadow.json 变成四色预警时间线。

四色状态（照马良实测）：
  已回收       status 显示已回收，或当前章 >= planned_recover_chapter
  待回收       还没到窗口，距离还远
  接近建议时间 距离建议回收章 <= 预警窗口（默认 5 章）
  超过建议时间 当前章 > planned_recover_chapter 且未回收 —— 该收了没收

另加一维（马良"伏笔时间卡"的精华）：读者已知 vs 作者答案
  从 notes/content 里人工标注【读者已知】/【作者答案】，未标注的提示补。

用法：
  python foreshadow_timeline.py --book 我在南梁写死法 --at 6
  python foreshadow_timeline.py --book 我在南梁写死法 --at 6 --json
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"

WARN_WINDOW = 5  # 距离建议回收章 N 章内算"接近"

COLORS = {
    "已回收": "#3f6b5b",
    "待回收": "#6b665d",
    "接近建议时间": "#b8863b",
    "超过建议时间": "#b5534a",
}


def load(book: str):
    p = BOOKS / book / "canon" / "foreshadow.json"
    return json.loads(p.read_text(encoding="utf-8"))


def classify(item: dict, at: int) -> dict:
    planted = item.get("planted_chapter")
    recover = item.get("planned_recover_chapter")
    status = item.get("status") or ""
    typ = item.get("type") or ""

    # through_object 类型按口径"不要求回收"，单独标
    if typ == "through_object" and not recover:
        state = "贯穿物（不要求回收）"
    elif "已回收" in status:
        state = "已回收"
    elif recover is None:
        state = "待回收" if "已埋" in status or (planted and planted <= at) else "未埋"
    elif at >= recover:
        state = "超过建议时间"
    elif recover - at <= WARN_WINDOW:
        state = "接近建议时间"
    else:
        state = "待回收"

    # 读者已知 vs 作者答案（兼容 info_gap 结构与 notes 内联写法）
    g = item.get("info_gap") or {}
    rk = g.get("reader_known")
    aa = g.get("author_answer")
    if not (rk and aa):
        text = f"{item.get('content','')} {item.get('notes','')}"
        if not rk and "读者已知：" in text:
            rk = text.split("读者已知：", 1)[1].split("｜")[0].strip()
        if not aa and "作者答案：" in text:
            aa = text.split("作者答案：", 1)[1].split("｜")[0].strip()
    info_gap = {
        "reader_known": bool(rk),
        "author_answer": bool(aa),
        "missing": not (bool(rk) and bool(aa)),
        "reader_text": (rk or "")[:80],
        "answer_text": (aa or "")[:80],
    }

    return {
        "id": item.get("id"), "type": typ, "status": status,
        "planted": planted, "recover": recover, "state": state,
        "color": COLORS.get(state, "#9aa0a3"),
        "distance": (recover - at) if recover else None,
        "content": (item.get("content") or "")[:90],
        "info_gap": info_gap,
    }


def build(book: str, at: int):
    d = load(book)
    rows = [classify(x, at) for x in d.get("items", [])]
    # 排序：超过建议时间 > 接近 > 待回收 > 已回收
    order = {"超过建议时间": 0, "接近建议时间": 1, "待回收": 2,
             "已回收": 3, "未埋": 4, "贯穿物（不要求回收）": 5}
    rows.sort(key=lambda r: (order.get(r["state"], 9), r["recover"] or 9999))
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"book": book, "at_chapter": at, "warn_window": WARN_WINDOW,
            "counts": counts, "rows": rows,
            "alerts": [r for r in rows if r["state"] == "超过建议时间"],
            "nearing": [r for r in rows if r["state"] == "接近建议时间"],
            "info_gap_missing": [r["id"] for r in rows if r["info_gap"]["missing"]]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--at", type=int, required=True, help="当前写到第几章")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    res = build(a.book, a.at)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1)); return

    print(f"=== 全书悬念时间线 · 《{a.book}》· 当前第 {a.at} 章 ===")
    print("埋设 → 回收；未回收延伸至当前章\n")
    print("状态统计：")
    for k, v in res["counts"].items():
        print(f"  {k}: {v}")

    if res["alerts"]:
        print(f"\n⚠ 超过建议时间（该收未收）{len(res['alerts'])} 条：")
        for r in res["alerts"]:
            print(f"  {r['id']} 埋于{r['planted']} 建议{r['recover']} 已超{-r['distance']}章")
            print(f"      {r['content']}")
    if res["nearing"]:
        print(f"\n◔ 接近建议时间（{WARN_WINDOW}章内）{len(res['nearing'])} 条：")
        for r in res["nearing"]:
            print(f"  {r['id']} 埋于{r['planted']} 建议{r['recover']}（还剩{r['distance']}章）")
            print(f"      {r['content']}")

    print(f"\n=== 全部记录（{len(res['rows'])} 条）===")
    for r in res["rows"]:
        d = f"距回收{r['distance']:+d}章" if r["distance"] is not None else "无回收章"
        gap = "" if not r["info_gap"]["missing"] else "  [缺:读者已知/作者答案]"
        print(f"  {r['id']:<8} {r['state']:<8} 埋{r['planted']} 收{r['recover']} {d}{gap}")

    if res["info_gap_missing"]:
        print(f"\n→ 有 {len(res['info_gap_missing'])} 条没标注「读者已知/作者答案」，"
              f"建议补（这是马良伏笔时间卡的核心维度）")


if __name__ == "__main__":
    main()
