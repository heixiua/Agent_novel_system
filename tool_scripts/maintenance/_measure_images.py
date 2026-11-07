"""量化第1-5章的意象使用密度，验证「意象打卡」是否由规则强制造成。"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BODY = Path(__file__).resolve().parents[2] / "书库" / "九曲锈河" / "02_正文" / "定稿归档"

IMAGES = {
    "糖纸": ["糖纸", "奶糖", "甜味"],
    "虎口伤疤": ["虎口", "伤疤", "黑线"],
    "豆浆": ["豆浆"],
    "铁锈味": ["铁锈", "锈味"],
    "稳定剂": ["稳定剂", "针管", "注射"],
}

print(f"{'章':<4}" + "".join(f"{k:<8}" for k in IMAGES) + "段落数  糖纸开头/结尾")
for n in range(1, 6):
    p = BODY / f"第0{n}章_最终定稿.md"
    text = p.read_text(encoding="utf-8")
    js = text.find("```json")
    if js > 0:
        text = text[:js]
    counts = {}
    for name, kws in IMAGES.items():
        counts[name] = sum(text.count(k) for k in kws)
    paras = [x.strip() for x in text.split("\n") if len(x.strip()) > 30]
    head = paras[0] if paras else ""
    tail = paras[-1] if paras else ""
    head_hit = [k for k, kws in IMAGES.items() if any(w in head for w in kws)]
    tail_hit = [k for k, kws in IMAGES.items() if any(w in tail for w in kws)]
    print(f"第{n}章 " + "".join(f"{counts[k]:<8}" for k in IMAGES)
          + f"{len(paras):<7}首{'/'.join(head_hit) or '—'} 尾{'/'.join(tail_hit) or '—'}")

print("\n每章「糖纸」出现次数（规则要求每章至少3个核心意象各≥1次）")
for n in range(1, 6):
    p = BODY / f"第0{n}章_最终定稿.md"
    text = p.read_text(encoding="utf-8")
    js = text.find("```json")
    if js > 0:
        text = text[:js]
    print(f"  第{n}章 糖纸={text.count('糖纸'):>3}  甜味={text.count('甜味'):>3}  "
          f"虎口={text.count('虎口'):>3}  铁锈={text.count('铁锈'):>3}")

print("\nrules.md 3.2 禁用词 vs 定稿实际出现次数")
BANNED = ["突然", "然后", "但是", "因此", "她感到", "他意识到"]
totals = {w: 0 for w in BANNED}
for n in range(1, 6):
    text = (BODY / f"第0{n}章_最终定稿.md").read_text(encoding="utf-8")
    js = text.find("```json")
    if js > 0:
        text = text[:js]
    row = []
    for w in BANNED:
        c = text.count(w)
        totals[w] += c
        row.append(f"{w}={c}")
    print(f"  第{n}章  " + "  ".join(row))
print("  合计    " + "  ".join(f"{w}={c}" for w, c in totals.items()))
