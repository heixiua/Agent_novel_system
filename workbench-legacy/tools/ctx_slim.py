# -*- coding: utf-8 -*-
"""ctx_slim.py —— 按章裁剪注入（照马良 entity-context 的做法）

## 为什么
2026-11-27 实测：writer 注入 20 件 / 140KB ≈ 46.8K tokens。
其中 characters.json 23KB 含 22 个人物，但写第 2 章只需 7 个在场 +
少数"即将出场"的。另外 10 个人物是第 130~750 章才登场的
（郑叟231 / 东宫库吏136 / 杜七166 / 船夫176 / 阿桑191 / 出城小校346 /
 校书郎426 / 王氏宗主436 / 清流名士556 / 掌印女官561 / 求团圆者646）
—— 写第 2 章时注入他们纯属浪费，还会稀释作家注意力。

马良的 entity-context 技能就是干这个的：
> 设置全书「当前进度卷」和每个实体的「适用卷」，
> 不属于当前卷的资料自动进同类目录下的 归档/

**它同时做了"何时不该用图谱"的判断**（100章以下直接 grep 更快），
说明它的每个机制都带"什么时候不用"的边界。

## 裁剪规则
1. 人物：保留 `debut <= 当前章 + 前置窗口(默认10)` 的（再往前留少量即将出场的）
2. 伏笔：保留 `planted_chapter <= 当前章` 且 (`planned_recover_chapter IS NULL`
   或 `planned_recover_chapter >= 当前章 - 回收窗口(默认5)`）
   —— 已回收很久的、还没埋的，都不给
3. 输出"注入摘要"，让作家知道被裁剪了什么（不静默）

用法：
  python ctx_slim.py --book 我在南梁写死法 --chapter 2          # 看裁剪效果
  python ctx_slim.py --book 我在南梁写死法 --chapter 2 --write  # 写出裁剪后的注入文件
"""
from __future__ import annotations
import argparse, json, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
OUT = WB / "_slim"


def debut_chapter(c: dict) -> int:
    """取人物登场章。debut 可能是 int 也可能是 dict（含 chapter）。"""
    d = c.get("debut")
    if isinstance(d, int):
        return d
    if isinstance(d, dict):
        v = d.get("chapter")
        return v if isinstance(v, int) else 9999
    if isinstance(d, str):
        try:
            return int(d)
        except Exception:
            return 9999
    return 9999


def keep_char(c: dict, at: int, ahead: int) -> tuple[bool, str]:
    deb = debut_chapter(c)
    tier = c.get("tier")
    if deb <= at + ahead:
        return True, f"debut={deb} ≤ {at}+{ahead}"
    return False, f"debut={deb} > {at}+{ahead}（后段角色，本章不注入）"


def keep_foreshadow(f: dict, at: int, back: int, ahead: int = 5) -> tuple[bool, str]:
    """保留：①已埋未收的 ②即将埋的（ahead 窗口内，让作家能提前铺垫）
    裁掉：①已回收的 ②远在后面的（不许提前用）
    """
    planted = f.get("planted_chapter") or 0
    recover = f.get("planned_recover_chapter")
    status = f.get("status") or ""
    if "已回收" in status:
        return False, "已回收，不再注入"
    if planted > at + ahead:
        return False, f"planted={planted} > {at}+{ahead}（远期，不许提前用）"
    if planted > at:
        return True, f"planted={planted}（{at}+{ahead} 内将埋，可提前铺垫）"
    if recover and recover < at - back:
        return False, f"planned_recover={recover} < {at}-{back}（该收未收，另作提醒）"
    return True, f"planted={planted} recover={recover}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--ahead", type=int, default=10, help="人物前置窗口（章）")
    ap.add_argument("--back", type=int, default=5, help="伏笔回收窗口（章）")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    bd = BOOKS / a.book
    at = a.chapter

    # 人物
    cj = bd / "canon" / "characters.json"
    chars = json.loads(cj.read_text(encoding="utf-8")).get("characters", [])
    keep_c, drop_c = [], []
    for c in chars:
        ok, why = keep_char(c, at, a.ahead)
        (keep_c if ok else drop_c).append((c.get("id"), why))

    # 伏笔
    ff = bd / "canon" / "foreshadow.json"
    fs = json.loads(ff.read_text(encoding="utf-8")).get("items", [])
    keep_f, drop_f = [], []
    for f in fs:
        ok, why = keep_foreshadow(f, at, a.back)
        (keep_f if ok else drop_f).append((f.get("id"), why))

    def size(objs):
        return len(json.dumps(objs, ensure_ascii=False).encode())

    c_all = size(chars)
    c_keep = size([c for c in chars if c.get("id") in {x[0] for x in keep_c}])
    f_all = sz = len(ff.read_bytes())
    f_keep = size([f for f in fs if f.get("id") in {x[0] for x in keep_f}])

    print(f"=== 第 {at} 章 注入裁剪 ===")
    print(f"\n【人物】保留 {len(keep_c)} / {len(chars)}"
          f"｜{c_keep}B / {c_all}B（省 {100 - c_keep / c_all * 100:.0f}%）")
    for n, why in keep_c:
        print(f"  ✓ {n:<10} {why}")
    print(f"  —— 裁掉 {len(drop_c)} 个 ——")
    for n, why in drop_c:
        print(f"  ✗ {n:<10} {why}")

    print(f"\n【伏笔】保留 {len(keep_f)} / {len(fs)}"
          f"｜{f_keep}B / {f_all}B（省 {100 - f_keep / f_all * 100:.0f}%）")
    for n, why in keep_f[:12]:
        print(f"  ✓ {n:<10} {why}")
    if len(keep_f) > 12:
        print(f"  … 还有 {len(keep_f) - 12} 条")
    print(f"  —— 裁掉 {len(drop_f)} 条 ——")
    for n, why in drop_f:
        print(f"  ✗ {n:<10} {why}")

    total_save = (c_all - c_keep) + (f_all - f_keep)
    print(f"\n合计省 {total_save}B ≈ {int(total_save/3)} tokens")

    if a.write:
        OUT.mkdir(exist_ok=True)
        slim_c = {"characters": [c for c in chars if c.get("id") in {x[0] for x in keep_c}],
                  "_slim": {"at_chapter": at, "ahead": a.ahead,
                            "dropped": [n for n, _ in drop_c]}}
        slim_f = {"items": [f for f in fs if f.get("id") in {x[0] for x in keep_f}],
                  "_slim": {"at_chapter": at, "back": a.back,
                            "dropped": [n for n, _ in drop_f]}}
        (OUT / f"characters_ch{at}.json").write_text(
            json.dumps(slim_c, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        (OUT / f"foreshadow_ch{at}.json").write_text(
            json.dumps(slim_f, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        print(f"\n已写 {OUT}/characters_ch{at}.json、foreshadow_ch{at}.json")


if __name__ == "__main__":
    main()
