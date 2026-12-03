#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""verify_inject.py —— 会话级"注入是否生效"验证器（豆包写作配套）。

核心认知（用户铁律2026-11-25）：一切都不能靠AI自觉。大模型中间注意力衰减、
压缩丢内容、注入的skill/prompt可能没用上。代码看不到AI是否真读，但能用两招验证：
  1) 哨兵题：从材料随机抽具体条款，开工答一次、完工再答一次——照抄格式骗不过随机题
  2) 产物分析：完工从落盘正文算客观指标（句长/对白/钩子/引号），这是"范式有没有落地"的硬证据

用法（人跑，把输出整段粘给豆包）：
  python verify_inject.py --book 我在南梁写死法 --chapter 9 --mode open    # 开工契约卡
  python verify_inject.py --book 我在南梁写死法 --chapter 9 --mode check   # 完工验收单

不调模型、不改文件（除可选写审计），纯打印。UTF-8。
"""
from __future__ import annotations
import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE
SYS = ENGINE.parent
BOOKS = SYS / "02_书库"
sys.path.insert(0, str(HERE))
import engine_io as io  # noqa: E402

# 契约卡"本章必守规格"分两段：所有书通用的两条 + 按书取的本条（2026-11-25 改）
# 旧版把南梁的两条写死，书2 开工时会带出"现代梗只有沈砚能说""改得了记载改不了史实"，属串书。
SPEC_COMMON = [
    "- 正文只用中文弯引号“”，不许直角引号「」或 ASCII \"；不许 Markdown **/* 强调。",
    "- 对白占比：引号内中文÷全章中文；本书见 books.json 的 dialogue_baseline。",
]

# 2026-11-27 去南梁化（出资人第 2 条：系统很多地方绑死南梁）：
# 原先 SPEC_BY_BOOK / SENTINEL_POOL 两个 dict 把每本书的规格与哨兵题写在代码里——
# 换书要改代码，等于系统只服务这一本。
# 现在真源是每书自己的 02_书库/<书>/canon/book_spec.json，
# 本文件只在读不到时给一份中性兜底（不写任何具体书名）。
#
# 哨兵题里的对白基线不再写死数字：统一用 __DIALOGUE_BASELINE__ 占位，
# 由 books.json 的 dialogue_baseline 在运行时填。原因：原先题面写死「34±12」，
# 一旦 books.json 改了基线（本次就把字数改了），哨兵题会跟真源对不上，
# 变成"考人的答案本身是过期的"——这比没有哨兵更坏。
DIALOGUE_PLACEHOLDER = "__DIALOGUE_BASELINE__"
BOOK_SPEC_REL = ("canon", "book_spec.json")

SPEC_FALLBACK = [
    "- 本书没有登记专有条文；一切以该书 canon/口径表.md 与 bible/风格范式.md 为准。",
]


def _books_cfg() -> dict:
    try:
        return json.loads((ROOT / "03_配置" / "books.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def dialogue_baseline_text(book: str) -> str:
    """把 dialogue_baseline 渲染成题面用的文字，缺配置就给中性说法（不编数字）。"""
    bl = ((_books_cfg().get("books") or {}).get(book) or {}).get("dialogue_baseline") or {}
    if not bl:
        return "见 books.json 的 dialogue_baseline（本书未配置）"
    tgt, tol = bl.get("target"), bl.get("tolerance")
    if tgt is None:
        return "见 books.json 的 dialogue_baseline"
    return f"引号内中文÷全章中文，{tgt}±{tol}" if tol is not None else f"引号内中文÷全章中文，{tgt}"


def _load_book_spec(book: str) -> dict:
    p = BOOKS / book / BOOK_SPEC_REL[0] / BOOK_SPEC_REL[1]
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return {}


def book_spec(book: str) -> list[str]:
    """本书专有条文。缺失时给中性兜底，绝不带出别书的条文（防串书）。"""
    spec = _load_book_spec(book).get("spec")
    return list(spec) if spec else SPEC_FALLBACK


# 开写四问（源自旧"写作范式八条"，用户2026-11-25确认有用，恢复到主线）
OPEN_QUESTIONS = [
    "① 这一章主角想拿到什么？（具体、可被剥夺，不是泛泛的'活下去'）",
    "② 谁挡着？他怎么动手？代价是什么？（对手+主动动作+代价，三样都要有）",
    "③ 章末读者多知道了什么、还想知道什么？（钩子=新信息，不是总结）",
    "④ 这一章结束时，什么变了？（关系/处境/认知/筹码，至少一样发生翻转）",
]
ACCEPT_QUESTIONS = [
    "① 我改的点，相关区间全扫了吗？（同类问题全章同类扫，不是只改被指的那处）",
    "② 工具绿了，但读者能感觉到吗？（P1=0≠人物立住、戏到位）",
    "③ 这个场景在它自己设定的制度/史料里成立吗？（待决犯能否自由见人、物价、时段）",
]

# 哨兵题候选：真源在每书 canon/book_spec.json 的 sentinels 字段（2026-11-27 抽出）。
def _sentinel_pool(book: str) -> list[tuple[str, str, str]]:
    raw = _load_book_spec(book).get("sentinels") or []
    bl = dialogue_baseline_text(book)
    out = []
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        a, q, ans = row[0], row[1], row[2]
        if isinstance(ans, str) and ans == DIALOGUE_PLACEHOLDER:
            ans = bl
        out.append((str(a), str(q), str(ans)))
    return out


def chapter_text(book: str, ch: int) -> str:
    bd = BOOKS / book / "chapters"
    for sub in ("", "定稿归档"):
        for suf in ("", "_最终定稿"):
            p = bd / sub / f"第{ch:02d}章{suf}.md"
            if p.is_file():
                return p.read_text(encoding="utf-8")
    return ""


def pick_sentinels(book: str, ch: int, n: int = 3) -> list[tuple[str, str, str]]:
    pool = _sentinel_pool(book)
    if not pool:
        return []
    seed = f"{book}-{ch}-20261125"
    rnd = random.Random(hashlib.md5(seed.encode()).hexdigest())
    return rnd.sample(pool, min(n, len(pool)))


def mode_open(book: str, ch: int) -> int:
    sents = pick_sentinels(book, ch, 3)
    out = [
        f"===== 【开工契约卡 · {book} 第{ch}章】代码生成，整段粘给豆包 =====",
        "",
        "【铁律·写完只做一件事】你只输出正文（或按清单改稿/出质检清单）。",
        "所有校验/落盘/回填由人跑命令完成，不要你自觉，也不要你跑命令。",
        "",
        "【本章必守规格（从真源抽出，不是我编的）】",
        SPEC_COMMON[0],
    ]
    out += book_spec(book)
    out += [
        SPEC_COMMON[1],
        "",
        "【开写四问（动笔前先自答，答不出不许写；把答案写在正文前面发我）】",
    ]
    out += OPEN_QUESTIONS
    out += [
        "",
        "【注入哨兵·开工答（随机抽3题，证明你真拿到材料了）】",
        "请逐题只答结论，不要展开：",
    ]
    for i, (cat, q, _a) in enumerate(sents, 1):
        out.append(f"  哨兵{i}[{cat}]：{q}")
    out += [
        "",
        "等你答完四问+三哨兵，人确认后再开始写正文。任一项答不出=注入没生效，先补材料。",
        f"===== 开工契约卡结束 · seed={book}-ch{ch} =====",
    ]
    print("\n".join(out))
    return 0


def mode_check(book: str, ch: int) -> int:
    text = chapter_text(book, ch)
    if not text:
        print(f"✗ 第{ch}章无正文，无法验收")
        return 2
    han_all = len(re.findall(r"[\u4e00-\u9fff]", text))
    quoted = "".join(re.findall(r"“([^”]*)”", text))
    han_q = len(re.findall(r"[\u4e00-\u9fff]", quoted))
    ratio = han_q / han_all * 100 if han_all else 0
    paras = [p.strip() for p in text.splitlines() if p.strip()]
    lens = [len(re.findall(r"[\u4e00-\u9fff]", p)) for p in paras]
    lens_sorted = sorted(lens)
    median = lens_sorted[len(lens_sorted)//2] if lens_sorted else 0
    short = sum(1 for x in lens if x <= 8)
    last = paras[-1] if paras else "（无）"
    bad_ascii = text.count('"')
    bad_corner = text.count("「") + text.count("」")
    bad_md = text.count("**")
    # gate 摘要
    gate_line = ""
    cp = io.run([sys.executable, str(GATES := ENGINE / "gates" / "gate.py"),
                 "--book", book, "--chapter", str(ch)], timeout=120)
    for l in (cp.stdout or "").splitlines():
        if "合计" in l or "结论" in l:
            gate_line += l.strip() + "  "
    sents = pick_sentinels(book, ch, 3)
    out = [
        f"===== 【完工验收单 · {book} 第{ch}章】代码算客观项，AI只答哨兵 =====",
        "",
        "【客观产物分析（代码读正文得出，不是AI自述）】",
        f"- 汉字数：{han_all}",
        f"- 段落数：{len(paras)}；段长中位：{median} 汉字（<20 提示电报体）；≤8字段：{short}（占比 {short/len(paras)*100:.0f}%）",
        f"- 对白占比（引号内中文÷全章）：{ratio:.1f}%",
        f"- 章末句（钩子）：{last[:60]}",
        f"- 坏标记：ASCII直引号 {bad_ascii} 处 / 直角引号 {bad_corner} 处 / Markdown加粗 {bad_md} 处（应全为0）",
        f"- 闸门：{gate_line or '（未取到）'}",
        "",
        "【主观哨兵·完工复问（把这3题再问豆包一次，看压缩后还记不记得）】",
    ]
    for i, (cat, q, _a) in enumerate(sents, 1):
        out.append(f"  复问{i}[{cat}]：{q}")
    out += [
        "",
        "【收工前三问（贴给豆包自答，回执要有）】",
    ] + ACCEPT_QUESTIONS + [
        "",
        f"===== 验收单结束 · seed={book}-ch{ch}（哨兵与开工同一批才算数）=====",
    ]
    print("\n".join(out))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="会话级注入验证器（开工契约卡/完工验收单）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--mode", choices=["open", "check"], default="open")
    a = ap.parse_args()
    return mode_open(a.book, a.chapter) if a.mode == "open" else mode_check(a.book, a.chapter)


if __name__ == "__main__":
    sys.exit(main())
