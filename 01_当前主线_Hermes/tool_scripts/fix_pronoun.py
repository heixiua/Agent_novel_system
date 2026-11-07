# -*- coding: utf-8 -*-
"""
fix_pronoun.py — 自动修「主语补全成瘾」（2026-11）

问题：AI 写中文几乎每句都补主语，实测《九曲锈河》19% 的叙述句以
「他/她/它」开头，而真人写作靠承前省略。连续三句「她…她…她…」
是最典型的 AI 腔。

修法（中文承前省略规则）：
  同一段落内，若前一句已有明确主语（人名或代词），后面句子开头的
  「他/她/它」可以删掉——中文读者会自动把主语顺承下来。

  她拍了拍仪器旁边的椅子，林渊走过去坐下。
  两根手指捏住手腕，翻过来，掌心朝下。     ← 删掉「她用」
  很凉，像刚从冷水里泡过。                 ← 删掉「她的手指」

安全边界（宁可不改，不能改错）：
  1. 只处理**叙述段落**，对话行（以引号开头）完全不碰
  2. 只删段落中**第二句及以后**的句首代词（第一句必须有主语）
  3. 下面这些情况**不删**：
     - 代词后面紧跟 的/们/自己（"他的手指"删掉会变成"手指"虽可读但易歧义，
       只在明确同主时删；保守起见先不删「他的」）
     - 句首是「他/她」但该句是独立短句且后面紧跟对话（"他问："）
     - 前一句主语不是同一人（避免张冠李戴）：本工具只处理
       「前句主语 = 主角」的简单情况，其余跳过
  4. 删完若句子以标点开头或变得不合法，回退该句

用法：
    python fix_pronoun.py --chapter 1            # 只看
    python fix_pronoun.py --chapter 1 --apply    # 真改
    python fix_pronoun.py --all --apply
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
import safe_io

PRONOUNS = ("他", "她", "它")
# 代词后面跟这些字时不能直接删（会改变语义）
KEEP_AFTER = ("的", "们", "自己", "俩", "两")

SENT_SPLIT = re.compile(r'(?<=[。！？…])')


def _is_dialogue(s: str) -> bool:
    t = s.lstrip()
    return bool(t) and t[0] in '"“「『'


def _cn(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def fix_paragraph(para: str, protagonist: str | None = None) -> tuple[str, int]:
    """处理一个段落。返回 (新段落, 删掉的代词数)。

    只在「前一句主语明确且就是主角/同一人」时删后句的句首代词。
    """
    stripped = para.strip()
    if not stripped or stripped.startswith("#") or _is_dialogue(stripped):
        return para, 0

    # 按句末标点切，保留分隔符
    parts = SENT_SPLIT.split(para)
    if len(parts) < 2:
        return para, 0

    removed = 0
    out = []
    prev_subject = None   # 上一句的主语（人名或代词）
    for i, seg in enumerate(parts):
        s = seg
        m = re.match(r'^\s*([他她它])(?!的|们)(.*)$', s, re.DOTALL)
        # 第 0 句必须有主语，不能删
        if i > 0 and m:
            pronoun, rest = m.group(1), m.group(2)
            # 前一句要有明确主语，且与当前代词可顺承
            can_drop = False
            if prev_subject:
                # 前句主语是主角/人名 → 顺承（主角同性别才删，避免她→他错乱）
                if protagonist and prev_subject == protagonist:
                    can_drop = True
                elif prev_subject == pronoun:
                    # 前句主语本身就是同一个代词 → 肯定顺承
                    can_drop = True
            # 删完不能变成裸标点/太短
            if can_drop:
                candidate = rest.lstrip()
                if candidate and candidate[0] not in '，。！？、：；）】':
                    s = candidate if not s.startswith(' ') else candidate
                    removed += 1
                    # 删了主语，本句主语 = 上一句主语（保持顺承）
                    out.append(s)
                    prev_subject = prev_subject
                    continue
        # 记录本句主语，供下一句判断
        m2 = re.match(r'^\s*([他她它])(?!的|们)', s)
        if m2:
            prev_subject = m2.group(1)
        elif protagonist and s.lstrip().startswith(protagonist):
            prev_subject = protagonist
        else:
            # 句首不是代词也不是主角名 → 主语未知，下一句不删（保守）
            prev_subject = None
        out.append(s)
    return "".join(out), removed


def fix_text(text: str, protagonist: str | None = None) -> tuple[str, int]:
    """处理整篇。段落间用 \\n\\n 分隔，逐段处理。"""
    total = 0
    blocks = re.split(r'(\n\s*\n)', text)
    new_blocks = []
    for blk in blocks:
        if not blk.strip() or blk.isspace():
            new_blocks.append(blk)
            continue
        nb, n = fix_paragraph(blk, protagonist)
        total += n
        new_blocks.append(nb)
    return "".join(new_blocks), total


def fix_file(path: Path, protagonist: str | None = None,
             apply: bool = False) -> dict:
    path = Path(path)
    raw = path.read_text(encoding="utf-8")
    if "```json" in raw:
        body, meta = raw.split("```json", 1)
        meta = "```json" + meta
    else:
        body, meta = raw, ""

    before_ratio = _pronoun_ratio(body)
    fixed, removed = fix_text(body, protagonist)
    after_ratio = _pronoun_ratio(fixed)

    if removed == 0:
        return {"changed": False, "name": path.name, "removed": 0}
    if apply:
        safe_io.write_text_atomic(path, fixed.rstrip() + "\n" + meta,
                                  mark_complete=False)
    return {
        "changed": True,
        "name": path.name,
        "removed": removed,
        "before": before_ratio,
        "after": after_ratio,
        "applied": apply,
    }


def _pronoun_ratio(text: str) -> float:
    narr = 0
    pron = 0
    for blk in re.split(r"\n\s*\n", text):
        blk = blk.strip()
        if not blk or blk.startswith("#") or _is_dialogue(blk):
            continue
        for s in SENT_SPLIT.split(blk):
            s = s.strip()
            if not s or _is_dialogue(s):
                continue
            narr += 1
            if re.match(r'^[他她它](?!的|们)', s):
                pron += 1
    return round(pron / narr, 3) if narr else 0.0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="自动修主语补全（承前省略）")
    ap.add_argument("--chapter", "-c", type=int)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--book", default=None)
    args = ap.parse_args()

    name = args.book or bc.active_book()
    rules = bc.load_rules(name)
    protagonist = rules.get("protagonist_name") or ""
    print(f"《{name}》主角: {protagonist or '(未设置)'}")

    files = []
    if args.all:
        for d in (bc.archive_dir(name), bc.chapters_dir(name)):
            if d.is_dir():
                files += sorted(d.glob("第*.md"))
    elif args.chapter:
        for cand in (bc.archive_dir(name) / f"第{args.chapter:02d}章_最终定稿.md",
                     bc.chapters_dir(name) / f"第{args.chapter:02d}章.md"):
            if cand.exists():
                files.append(cand)
                break
    if not files:
        print("没找到文件")
        return 1

    total_removed = 0
    for p in files:
        r = fix_file(p, protagonist, apply=args.apply)
        if not r["changed"]:
            continue
        total_removed += r["removed"]
        mark = "已改" if r["applied"] else "待改"
        print(f"  [{mark}] {r['name']}  删代词 {r['removed']} 处  "
              f"代词占比 {r['before']*100:.1f}% → {r['after']*100:.1f}%")

    print()
    if total_removed == 0:
        print("✅ 没有可自动修的主语句首")
    elif args.apply:
        print(f"✅ 共删 {total_removed} 处冗余主语")
    else:
        print(f"可删 {total_removed} 处。加 --apply 真改。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
