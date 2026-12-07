#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""番茄「投稿前必查」机检（2026-12-07 立）

来源：番茄作家助手《投稿前必查：告别“文风呆板”和“错误排版”》
https://fanqienovel.com/writer/zone/article/7706791304272805913

这一查只做**能确定性判**的排版/句式项，不假装能判“比喻贴切度”：
  1) 乱分行：行尾是逗号/顿号/分号/冒号，下一行却另起；行首直接是标点
  2) 短句排比：连续 3 句长度接近、结构相近的短句
  3) 清单罗列：连续 3 行以上的项目符号/编号，或连续短行堆叠
  4) 特殊符号/空格：中文正文里的 ASCII 标点、emoji、控制符、汉字间空格
  5) 章末断句：最后一行停在逗号/冒号/分号，像被截断

全部只报 P2：这些是“投稿前建议”，不是硬伤；硬伤仍由 chapter_hygiene /
dialogue_wall / ai_tone 等既有判据负责。P2 不阻塞 gate。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HAN = r"\u4e00-\u9fff"
RE_CN_SPACE = re.compile(rf"[{HAN}][ \t\u00a0\u3000]+[{HAN}]")
RE_ASCII_PUNCT = re.compile(r"[A-Za-z0-9\u4e00-\u9fff][,.;:?!](?=[\s\u4e00-\u9fff]|$)")
RE_EMOJI = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U00002600-\U000027BF" "\U0001F1E6-\U0001F1FF" "]+"
)
RE_CTRL = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
RE_BULLET = re.compile(r"^\s*(?:[-*·•]\s+|\d{1,3}[.、)]\s*|[一二三四五六七八九十]+[、.]\s*)")
RE_DIVIDER = re.compile(r"^\s*(?:\*{3,}|-{3,}|={3,}|＿{3,})\s*$")
RE_LINE_END_CONT = re.compile(r"[，,、；;：:]\s*$")
RE_LINE_START_PUNCT = re.compile(r"^\s*[，,、；;：:。！？!?]")
RE_SENT = re.compile(r"[^。！？!?\n]+[。！？!?]?")


def _clean_lines(text: str) -> list[str]:
    out = []
    for raw in (text or "").splitlines():
        s = raw.rstrip()
        if not s.strip():
            out.append("")
            continue
        if s.lstrip().startswith("#") or "写作元信息" in s or s.lstrip().startswith("date_in_story"):
            continue
        out.append(s)
    return out


def check(text: str) -> list[dict]:
    """返回 P2 问题清单。空列表 = 未发现可确定性判的问题。"""
    issues: list[dict] = []
    lines = _clean_lines(text)
    body = "\n".join(lines)

    def add(kind: str, detail: str, hint: str) -> None:
        clean = re.sub(r"\s*\n\s*", "⏎", detail).strip()
        issues.append({"level": "P2", "kind": kind, "detail": clean[:120], "hint": hint})

    # 1) 乱分行
    nonempty = [(i, s.strip()) for i, s in enumerate(lines) if s.strip()]
    for pos, (idx, s) in enumerate(nonempty[:-1]):
        nxt = nonempty[pos + 1][1]
        if RE_LINE_END_CONT.search(s) and not RE_LINE_START_PUNCT.search(nxt):
            # 下一行是对话/新场景标记时，允许（说话人换行是正常排版）
            if nxt.startswith(("“", "「", "-", "*", "·")) or nxt.startswith("第"):
                continue
            add("乱分行", f"行尾停在「{s[-1]}」，下一行另起：{s[-24:]}",
                "一句话没写完就回车；并回上一行，或把逗号改句号")
            break
    for idx, s in nonempty:
        if RE_LINE_START_PUNCT.search(s):
            add("乱分行", f"行首直接是标点：{s[:24]}", "把标点并回上一行句尾")
            break

    # 2) 短句排比：连续 3 句都短（4–14 字），且至少两句同头/同尾
    sentences = []
    for m in RE_SENT.finditer(body):
        s = m.group(0).strip()
        if not s or len(s) < 4 or len(s) > 14:
            continue
        if s.startswith(("“", "「", "”")):
            continue
        sentences.append(s)
    run = []
    for s in sentences:
        if run and abs(len(s) - len(run[-1])) <= 2:
            run.append(s)
        else:
            run = [s]
        if len(run) >= 3:
            heads = [x[:1] for x in run[-3:]]
            tails = [x[-3:] for x in run[-3:]]
            if len(set(heads)) == 1 or len(set(tails)) == 1:
                add("短句排比", "连续短句：" + " / ".join(run[-3:]),
                    "三段同长度短句会像排比；打散一句，或合并成复句")
                break

    # 3) 清单罗列：连续 3 行项目符号/编号
    bullet_run = 0
    for _, s in nonempty:
        if RE_BULLET.search(s):
            bullet_run += 1
            if bullet_run >= 3:
                add("清单罗列", f"连续 {bullet_run} 行项目符号/编号：{s[:32]}",
                    "正文不要用清单体；改成叙述句，系统面板/任务列表除外")
                break
        else:
            bullet_run = 0
    # 连续短行堆叠（每行 < 14 字、非对话、无句末标点）
    short_run = 0
    for _, s in nonempty:
        if len(s) < 14 and not s.startswith(("“", "「")) and not s.endswith(("。", "！", "？", "”", "」")):
            short_run += 1
            if short_run >= 4:
                add("清单罗列", f"连续 {short_run} 行短句堆叠：{s[:32]}",
                    "像清单/提纲；合并成有主谓的叙述段")
                break
        else:
            short_run = 0

    # 4) 特殊符号/空格
    m = RE_CN_SPACE.search(body)
    if m:
        add("特殊符号/空格", f"汉字之间夹空格：{body[max(0, m.start()-12):m.end()+12]}",
            "中文正文汉字之间不留空格")
    m = RE_ASCII_PUNCT.search(body)
    if m:
        add("特殊符号/空格", f"中文里用了半角标点：{body[max(0, m.start()-12):m.end()+12]}",
            "统一用中文全角标点")
    m = RE_EMOJI.search(body)
    if m:
        add("特殊符号/空格", f"正文出现 emoji/符号：{m.group(0)}", "正文不要 emoji，删掉")
    m = RE_CTRL.search(body)
    if m:
        add("特殊符号/空格", f"正文有不可见控制符 U+{ord(m.group(0)):04X}", "删掉零宽字符/方向控制符")

    # 5) 章末断句
    if nonempty:
        last = nonempty[-1][1]
        if RE_LINE_END_CONT.search(last):
            add("章末断句", f"最后一行停在「{last[-1]}」：{last[-36:]}",
                "章末要收句；要么补完，要么把逗号改句号并留钩子")

    # 6) 分割线：只提示确认，不当错误
    for _, s in nonempty:
        if RE_DIVIDER.match(s):
            add("转场分割线", "正文出现 *** / --- / === 分割线",
                "确认只用于场景/时间跳转；普通段落切换用空行")
            break

    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="番茄投稿前必查（P2 建议级）")
    ap.add_argument("--book", default="")
    ap.add_argument("--chapter", type=int, action="append")
    ap.add_argument("--file")
    args = ap.parse_args()

    paths: list[Path] = []
    if args.file:
        p = Path(args.file)
        paths = [p if p.is_absolute() else Path(args.book) / "chapters" / p]
    elif args.book and args.chapter:
        # 与 chapter_locator 同口径：优先统一取稿入口，找不到再扫常见路径
        for n in args.chapter:
            found = None
            try:
                import sys as _s
                from pathlib import Path as _P
                _s.path.insert(0, str(_P(__file__).resolve().parents[2]))
                from chapter_locator import locate as _locate
                found = _locate(args.book, int(n))
            except Exception:
                found = None
            if found is None:
                bd = Path(args.book)
                for c in (bd / "chapters" / f"第{n:02d}章.md",
                          bd / "chapters" / "定稿归档" / f"第{n:02d}章.md"):
                    if c.is_file():
                        found = c
                        break
            if found is None:
                print(f"[错误] 第{n}章正文找不到", file=sys.stderr)
                return 2
            paths.append(found)
    else:
        print("[错误] 需要 --file 或 --book/--chapter", file=sys.stderr)
        return 2

    total = 0
    for p in paths:
        t = p.read_text(encoding="utf-8", errors="replace")
        issues = check(t)
        print(f"=== 番茄必查 · {p.name} ===")
        for i in issues:
            print(f"  P2 {i['kind']}：{i['detail']}（{i['hint']}）")
        if not issues:
            print("  未发现可确定性判的排版/句式问题")
        print(f"P2 建议: {len(issues)}")
        total += len(issues)
    print(f"合计 P2: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
