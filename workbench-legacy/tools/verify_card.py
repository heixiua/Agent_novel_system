# -*- coding: utf-8 -*-
"""设定卡事实校验：拿 AI 补全结果比对《口径表》，抓出史实/设定冲突。

为什么必须做：实测 fill_character.py 生成的沈砚卡里，
  era 写成「南齐建武年间」（我书是南梁大同十一年）
  identity 写成「墨池斋」（我书是顾氏书铺）
即使 prompt 里写了「既定资料不要改动」，AI 仍会编。
→ 所以补全结果**必须过这道闸**才能进 characters.json。

这是我们相对马良的护城河：我们有权威口径表，它没有。

用法：
  python verify_card.py                      # 校验全部候选
  python verify_card.py --name 沈砚
  python verify_card.py --name 沈砚 --json
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOK = ROOT / "novel_engine_local" / "02_书库" / "我在南梁写死法"
KOUJING = BOOK / "canon" / "口径表.md"
CAND = WB / "_character_candidates.json"

# 从口径表抽出的硬事实（也可解析 koujing 文件，这里先用正则兜底）
# 格式：(字段名, 禁止出现的词, 正确值, 依据)
FORBIDDEN = [
    ("era", ["南齐", "建武", "宋齐", "齐建武"], "南梁·大同十一年（三月）",
     "口径表一：起算日＝大同十一年三月二十"),
    ("era", ["永明", "天监", "普通"], "南梁·大同十一年（三月）", "同上"),
    ("identity", ["墨池斋", "墨香斋", "西州府"], "顾氏书铺（建康·秦淮南）",
     "canon/characters.json 顾阿绫 debut + 口径表四"),
    ("identity", ["东晋"], "南梁（不是东晋）", "我书朝代是梁"),
]

# 必须出现的朝代词（用于反查：如果卡里完全没提梁，也算可疑）
SHOULD = [("era", ["梁"], "应明确写南梁/梁")]


def load_koujing_facts() -> dict:
    """从口径表读关键事实，作为校验基准。"""
    facts = {}
    try:
        s = KOUJING.read_text(encoding="utf-8")
    except Exception:
        return facts
    # 期限
    m = re.search(r"寻陈阿满作证\s*\|\s*\*\*(\S+?)\*\*", s)
    if m:
        facts["期限"] = m.group(1)
    # 起算日
    m = re.search(r"起算日\s*\|\s*\*\*([^*]+)\*\*", s)
    if m:
        facts["起算日"] = m.group(1).strip()
    # 刑罚
    if "杖一百、徒二年" in s or "杖一百，徒二年" in s:
        facts["刑罚"] = "杖一百、徒二年"
    # 保人
    if "顾阿绫" in s and "纸号" in s:
        facts["保人"] = "顾阿绫（纸号作押）"
    return facts


def verify(card: dict, kf: dict) -> list[dict]:
    issues = []
    for field, bad_words, correct, why in FORBIDDEN:
        val = str(card.get(field, ""))
        for w in bad_words:
            if w in val:
                issues.append({
                    "level": "P1", "field": field,
                    "found": val[:80], "bad_word": w,
                    "correct": correct, "why": why,
                })
                break
    for field, must_words, hint in SHOULD:
        val = str(card.get(field, ""))
        if val and not any(w in val for w in must_words):
            issues.append({
                "level": "P2", "field": field,
                "found": val[:80], "bad_word": "",
                "correct": hint, "why": "未明确朝代",
            })
    # 数值类：如果卡里出现与口径冲突的期限
    if kf.get("期限"):
        for field in ("detail", "goal"):
            val = str(card.get(field, ""))
            if "十日" in val or "一旬" in val or "十四日" in val:
                issues.append({
                    "level": "P1", "field": field, "found": val[:80],
                    "bad_word": "十日/一旬", "correct": f"七日（口径表一）",
                    "why": "期限口径唯一为七日",
                })
    return issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if not CAND.is_file():
        print("没有候选文件，先跑 fill_character.py --write"); sys.exit(2)
    cands = json.loads(CAND.read_text(encoding="utf-8"))
    kf = load_koujing_facts()
    print(f"口径表关键事实：{kf}\n")

    names = [a.name] if a.name else list(cands.keys())
    allres = {}
    for n in names:
        card = cands.get(n, {})
        iss = verify(card, kf)
        allres[n] = iss
        if a.json:
            continue
        print(f"=== {n}（{len(card)} 字段）===")
        if not iss:
            print("  ✓ 未发现与口径表冲突")
        for i in iss:
            mark = "✗" if i["level"] == "P1" else "!"
            print(f"  {mark} [{i['level']}] {i['field']}")
            print(f"      现在：{i['found']}")
            print(f"      应为：{i['correct']}（{i['why']}）")
        print()
    if a.json:
        print(json.dumps(allres, ensure_ascii=False, indent=1))
    total = sum(len(v) for v in allres.values())
    p1 = sum(1 for v in allres.values() for i in v if i["level"] == "P1")
    print(f"合计 {total} 条问题（P1={p1}）")
    print("→ P1 必须人工修正后才能合并进 characters.json")


if __name__ == "__main__":
    main()
