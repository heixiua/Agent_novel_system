#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cliches_check.py —— 第35查：认知动词与陈词滥用（2026-11-27 新增）

## 为什么要有这一件

`ai_tone_check.py` 只查 8 条**结构性**规则（翻案腔/破折号/提示语冒号/序数词…），
**不查词汇层面的 AI 腔**。

2026-11-27 用改好的 writer.md 实测写作，产出里有：
> 「沈砚盯着那支朱笔，**眼神空洞**。**他想起**早晨在狱中听见的更夫敲梆声。」
> 「吴掌柜身子一僵，**汗珠顺着鬓角滚下来**」「**喉结滚动了一下**」

跑 ai_tone_check → **P0=0 P1=0，全过**。**守卫静默失效。**

## 实测基准（12 万字随机切片 × 五本神作）

| 对象 | 认知动词/万字 | 陈词/万字 |
|---|---|---|
| 冒姓琅琊 | **0.00** | 0.85 |
| 剑来 | 0.29 | 0.00 |
| 绍宋 | 0.10 | 0.00 |
| 那年那蝉 | 0.57 | 0.19 |
| 雪中悍刀行 | 0.48 | 0.48 |
| 参考样本 B | **0.00** | **0.00** |
| **writer 新规程实测产出** | **22.94** | **45.87** |

→ 神作上限 0.57，我们实测产出 22.94，**差 40 倍**；陈词差 54 倍。
分离度极高，可放心判。

## 判据

**认知动词**（规程明令禁止但无判据）：
`他/她/人名 + (0~3字) + 想起|明白|意识到|发现|注意到|感觉到|察觉到|恍然`
- > **2.0 /万字** → P1
- > **1.0 /万字** → P2

**陈词**（公式化身体反应）：
`眼神空洞|眼神复杂|眼神深邃|眼神闪烁|喉结滚动|喉结上下|嘴角勾起|嘴角上扬|
 瞳孔骤缩|瞳孔收缩|倒吸一口凉气|心头一凛|心中一沉|后背发凉|冷汗直流`
- > **3.0 /万字** → P1
- > **1.5 /万字** → P2

（阈值取神作上限的 2~3 倍，保证不误杀；神作实测最高仅 0.85/万字）

## 退出码
0 通过｜1 有P1｜2 无正文（fail-closed）
"""
from __future__ import annotations
import argparse, re, sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))
from paths import PATHS  # noqa: E402


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1]
ROOT = HERE.parents[2]
sys.path.insert(0, str(ENGINE))
try:
    from chapter_locator import locate as _locate
except Exception:
    _locate = None

BOOKS = PATHS.library
HAN = re.compile(r"[\u4e00-\u9fff]")

# 认知动词：主语 + 最多3字 + 认知动词
# 2026-12-08：人物名不再写死。原来只认 5 个旧书人名，换一本书（陆簿评）
# 整条判据静默失效 —— 和「prompt 里写了、代码没实现」同类。
# 现在默认名单留给 CLI，服务侧按 characters.json 传真实人名。
DEFAULT_NAMES = ["沈砚", "顾阿绫", "吴掌柜", "裴县令", "徐昭"]


def _cog_re(names=None):
    names = [n for n in (names or []) if n and n not in ("他", "她")]
    head = "他|她"
    if names:
        head += "|" + "|".join(re.escape(n) for n in names)
    return re.compile(
        "(" + head + r")[^，。！？；、]{0,3}"
        r"(想起|明白|意识到|发现|注意到|感觉到|察觉到|恍然|醒悟|省悟)"
    )
# 公式化身体反应（陈词）
CLICHE = re.compile(
    r"(眼神(?:空洞|复杂|深邃|闪烁|涣散)|喉结(?:滚动|上下|动了动)|嘴角(?:勾起|上扬|一勾)|"
     r"瞳孔(?:骤缩|收缩|一缩)|倒吸一口凉气|心头一凛|心中一沉|后背发凉|冷汗直流|"
     r"汗珠顺着[^，。]{0,8}滚下|冷汗涔涔|如遭雷击|像被[^，。]{0,6}击中)"
)

P1_COG, P2_COG = 2.0, 1.0
P1_CLI, P2_CLI = 3.0, 1.5
BASE_COG, BASE_CLI = 0.57, 0.85     # 神作上限


def han(s): return len(HAN.findall(s))


def locate(book, n):
    if _locate:
        try:
            f = _locate(book, n)
            if f:
                return Path(f)
        except Exception:
            pass
    d = BOOKS / book / "chapters"
    for name in (f"第{n:02d}章.md", f"第{n:02d}章_最终定稿.md"):
        p = d / name
        if p.is_file():
            return p
    return None


def check(text, names=None):
    """对一段正文跑认知动词/陈词判据（2026-12-08 抽出，供 gate_service 调用）。

    names：本书人物名列表；不传则用 DEFAULT_NAMES（CLI 兼容行为）。
    返回 {p0,p1,p2,issues,chars,cog,cli,cog_per_k,cli_per_k,note}。
    """
    text = text or ""
    H = han(text)
    if H < 200:
        return {"p0": 0, "p1": 0, "p2": 0, "chars": H, "issues": [],
                "cog": 0, "cli": 0, "cog_per_k": 0.0, "cli_per_k": 0.0,
                "note": f"正文仅 {H} 汉字，样本过小不判"}
    cog_re = _cog_re(names)
    cogs = cog_re.findall(text)
    clis = CLICHE.findall(text)
    cog_pk = len(cogs) / H * 10000
    cli_pk = len(clis) / H * 10000
    short = H < 2000
    cog_free = short and len(cogs) <= 2
    cli_free = short and len(clis) <= 2
    issues = []

    if cog_pk > P1_COG and not cog_free:
        issues.append({"level": "P1", "kind": "认知动词",
                       "detail": f"{len(cogs)} 处（{cog_pk:.2f}/万字，上限 {P1_COG}）",
                       "samples": [m.group(0) for m in cog_re.finditer(text)][:6],
                       "hint": "认知动词外化为动作：\"他想起更夫敲梆\"→\"梆声还在耳膜里\""})
    elif cog_pk > P2_COG and not cog_free:
        issues.append({"level": "P2", "kind": "认知动词偏多",
                       "detail": f"{len(cogs)} 处（{cog_pk:.2f}/万字）",
                       "samples": [m.group(0) for m in cog_re.finditer(text)][:6],
                       "hint": "能删就删，改动作或环境"})
    if cli_pk > P1_CLI and not cli_free:
        issues.append({"level": "P1", "kind": "公式化陈词",
                       "detail": f"{len(clis)} 处（{cli_pk:.2f}/万字，上限 {P1_CLI}）",
                       "samples": clis[:6],
                       "hint": "陈词换具体生理细节：\"眼神空洞\"→\"他的眼没跟着笔动\""})
    elif cli_pk > P2_CLI and not cli_free:
        issues.append({"level": "P2", "kind": "陈词偏多",
                       "detail": f"{len(clis)} 处（{cli_pk:.2f}/万字）",
                       "samples": clis[:6], "hint": "同类身体反应不要复用一个模板"})

    p1 = sum(1 for i in issues if i["level"] == "P1")
    p2 = sum(1 for i in issues if i["level"] == "P2")
    return {"p0": 0, "p1": p1, "p2": p2, "chars": H, "issues": issues,
            "cog": len(cogs), "cli": len(clis),
            "cog_per_k": round(cog_pk, 2), "cli_per_k": round(cli_pk, 2),
            "note": "短章各类 ≤2 处只提示不判" if short else ""}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book")
    ap.add_argument("--chapter", type=int)
    ap.add_argument("--file")
    a = ap.parse_args()

    f = Path(a.file) if a.file else (locate(a.book, a.chapter) if a.book and a.chapter else None)
    if not f or not f.is_file():
        print("[P0] 找不到正文文件（fail-closed）")
        print("P0: 1  P1: 0  P2: 0")
        return 2

    text = f.read_text(encoding="utf-8", errors="replace")
    res = check(text)
    H = res["chars"]
    print(f"=== 认知动词与陈词 · {f.name} ===")
    print(f"汉字 {H}｜认知动词 {res['cog']}（{res['cog_per_k']:.2f}/万字，神作上限 {BASE_COG}）"
          f"｜陈词 {res['cli']}（{res['cli_per_k']:.2f}/万字，神作上限 {BASE_CLI}）")
    if res["note"]:
        print(f"  （{res['note']}）")
    for it in res["issues"]:
        print(f"[{it['level']}] {it['kind']} {it['detail']}")
        for s in it.get("samples") or []:
            print(f"     …{s}…")
        if it.get("hint"):
            print(f"     改法：{it['hint']}")
    if res["p1"]:
        print(f"P0: 0  P1: {res['p1']}  P2: {res['p2']}")
        return 1
    if res["p2"]:
        print(f"P0: 0  P1: 0  P2: {res['p2']}")
        return 0
    print("OK 在神作区间内")
    print("P0: 0  P1: 0  P2: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
