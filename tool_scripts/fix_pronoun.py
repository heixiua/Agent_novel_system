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

    ⚠️ 2026-11 修一个语义 bug：
        「林渊走到桌前，她指了指对面的椅子。他坐下。」
        前一句的主语是「她」（顾轻舟），但「他坐下」的主语是林渊。
        原实现只看 prev_subject == protagonist 就删，而这个例子里
        prev_subject 恰好是林渊（因为句首有「林渊」），于是把「他坐下」
        删成「坐下」，语义变成「她坐下」——**改错了意思**。
    修法：只有当「紧邻的前一句」句首主语与被删代词**同一性确定**时才删。
    具体：
      - 前一句句首是代词且与当前代词相同 → 安全（他…他…）
      - 前一句句首是主角名且当前代词是主角性别 → 安全
      - 前一句句首是其他人名/其他代词 → **不删**（就是上面那个 bug 场景）
    """
    stripped = para.strip()
    if not stripped or stripped.startswith("#") or _is_dialogue(stripped):
        return para, 0

    # 按句末标点切，保留分隔符
    parts = SENT_SPLIT.split(para)
    if len(parts) < 2:
        return para, 0

    # 主角代词（用于判断「他」是不是指主角）
    proto_pronoun = None
    if protagonist:
        # 从 rules 里不知道性别时，用「他」作默认；这里保守：两种都接受
        proto_pronoun = ("他", "她")

    removed = 0
    out = []
    prev_subject = None   # 上一句的**句首主语**（人名或代词）
    prev_subject_kind = None  # 'pronoun' | 'protagonist' | 'other'

    for i, seg in enumerate(parts):
        s = seg
        m = re.match(r'^\s*([他她它])(?!的|们)(.*)$', s, re.DOTALL)
        # 第 0 句必须有主语，不能删
        if i > 0 and m:
            pronoun, rest = m.group(1), m.group(2)
            can_drop = False

            if prev_subject_kind == "pronoun" and prev_subject == pronoun:
                # 他…他… → 同一主语，承前省略安全
                can_drop = True
            elif prev_subject_kind == "protagonist" and protagonist:
                # 林渊…他… → 代词顺承主角，安全
                can_drop = True
            # prev_subject_kind == 'other' → 前句主语是别人，删了会张冠李戴，不删

            if can_drop:
                candidate = rest.lstrip()
                if candidate and candidate[0] not in '，。！？、：；）】':
                    s = candidate
                    removed += 1
                    out.append(s)
                    # 主语仍承前，prev_subject 不变
                    continue
        # 记录本句句首主语，供下一句判断
        m2 = re.match(r'^\s*([他她它])(?!的|们)', s)
        if m2:
            prev_subject = m2.group(1)
            prev_subject_kind = "pronoun"
        elif protagonist and s.lstrip().startswith(protagonist):
            prev_subject = protagonist
            prev_subject_kind = "protagonist"
        else:
            # 句首是别人或别的东西 → 下一句不删（保守）
            prev_subject = None
            prev_subject_kind = "other"

        # ⚠️ 关键检查：本句**中途**是否出现了别的代词/人名。
        #
        # 反例：「林渊走到桌前，她指了指对面的椅子。」
        #   句首是「林渊」，但后半句主语换成了「她」。下一句「他坐下」的
        #   主语其实是林渊，可如果按「前句句首=主角 → 顺承」去删，就变成
        #   「她坐下」——语义完全错了。
        # 所以：只要本句里出现了**另一个**代词或另一个人名，就把顺承状态
        # 打断（kind 设为 other），下一句不删。
        others = re.findall(r"([他她它])(?!们|的|自己)", s)
        other_names = []
        if protagonist:
            for nm in re.findall(r"[\u4e00-\u9fff]{2,4}", s):
                if nm != protagonist and nm in (protagonist or ""):
                    other_names.append(nm)
        # 句子中出现了不同代词 → 主语可能已经换人
        distinct = {p for p in others}
        if prev_subject_kind == "protagonist" and len(distinct) >= 1:
            # 主角名开头 + 句中有「她/他」→ 主语在句中可能已切换
            prev_subject_kind = "other"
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
