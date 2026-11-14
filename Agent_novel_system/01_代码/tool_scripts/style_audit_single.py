#!/usr/bin/env python3
"""
文风单项校验工具 (Single Style Auditor)
========================================
整合原 batch_style_check.py 逻辑，支持单章/全卷打分。
纯本地分析，无API依赖。

用法:
  # 单章校验
  py style_audit_single.py --chapter 4

  # 全卷批量校验
  py style_audit_single.py --chapters 1,2,3,4,5

  # 输出报表
  py style_audit_single.py --chapters 1,2,3,4,5 --report
"""

import re, sys, argparse
from pathlib import Path
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
CHAPTERS_DIR = bc.archive_dir()
REPORT_DIR = PROJECT_ROOT / "03_报告与日志"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

FILE_PATTERNS = [
    "第{num:02d}章_最终定稿.md",
    "第{num:02d}章_场景润色.md",
    "第{num:02d}章_细节修复.md",
    "第{num:02d}章_伏笔注入.md",
    "第{num:02d}章_时序修复v2.md",
    "第{num:02d}章_统一版.md",
    "第{num:02d}章_精修版.md",
    "第{num:02d}章.md",
    "第{num}章.md",
]


def strip_dialogue(text: str) -> str:
    """去除引号内对话，仅保留旁白"""
    text = re.sub(r'「[^」]*」', '', text)
    text = re.sub(r'"[^"]*"', '', text)
    return text


def count_cn(text: str) -> int:
    return len(re.sub(r'[^\u4e00-\u9fff]', '', text))


def compute_metrics(text: str) -> dict:
    narration = strip_dialogue(text)

    mind_patterns = [
        "他感到", "他觉得", "他意识到", "他忽然明白", "他这才发现",
        "他猛然", "他心中", "他内心", "他隐约", "他似乎明白",
        "绝望", "凄凉", "苦涩", "恐惧", "嘲弄",
    ]
    mind_count = sum(1 for p in mind_patterns if p in narration)
    for kw in ["麻木", "空洞", "恐惧", "苦涩"]:
        for match in re.finditer(kw, narration):
            ctx = narration[match.end():match.end() + 6]
            if kw == "麻木" and any(c in ctx for c in "酸痛胀刺痛感地"): continue
            if kw == "空洞" and any(c in ctx for c in "回音声响感"): continue
            if kw == "恐惧" and ("比" in narration[max(0,match.start()-5):match.start()] and "更" in narration[match.end():match.end()+4]): continue
            if kw == "苦涩" and any(c in ctx for c in "涩味剂尖舌根余锈膜"): continue
            mind_count += 1

    god_patterns = ["他知道", "他意识到", "他忽然明白", "他这才发现", "他感到"]
    god_count = sum(1 for p in god_patterns if p in narration)

    template_patterns = [
        "心中一震", "心头一紧", "面色惨白", "五味杂陈", "空气仿佛凝固",
        "他忽然意识到", "他猛然发现", "他这才明白", "在这一刻", "像一把刀",
        "像一盆冷水", "像被雷劈", "像被抽空", "眼神闪烁", "嘴角抽搐",
        "瞳孔收缩", "脸色一变", "倒吸一口凉气", "心中一沉",
    ]
    # 与 world_check 拦截黑名单同源（style_rules），避免"拦截一套、算分一套"
    try:
        from style_rules import TEMPLATE_BLACKLIST
        template_patterns = sorted(set(template_patterns) | set(TEMPLATE_BLACKLIST))
    except ImportError:
        pass
    template_count = sum(1 for p in template_patterns if p in narration)

    image_checks = {
        "糖纸": ["糖纸", "奶糖", "甜味"],
        "虎口伤疤": ["虎口", "伤疤", "黑线"],
        "豆浆": ["豆浆"],
        "铁锈味": ["铁锈", "锈味"],
        "稳定剂": ["稳定剂", "针管", "注射"],
    }
    image_counts = {name: sum(1 for kw in keywords if kw in text) for name, keywords in image_checks.items()}
    # 精确计数用于过载检测（"至少出现1次"的 sum(1 for...) 只到1，测不出刷次数）
    image_freq = {name: sum(text.count(kw) for kw in keywords)
                  for name, keywords in image_checks.items()}
    total_images = sum(image_counts.values())

    # 意象打卡检测（用户反馈：1-5章"开头结尾全是糖纸"，8.4分≠满意）：
    # 章首/章尾 120 字内出现的意象数——首尾本应是钩子位，不该是打卡位
    head = text[:120]
    tail = text[-120:]
    head_images = [n for n, kws in image_checks.items() if any(k in head for k in kws)]
    tail_images = [n for n, kws in image_checks.items() if any(k in tail for k in kws)]

    lines = [l.strip() for l in text.split("\n") if l.strip()]
    short_lines = [l for l in lines if 1 <= len(l) <= 15]
    short_ratio = len(short_lines) / max(len(lines), 1) * 100

    sentences = re.split(r'[。！？]', text)
    sentences = [s.strip() for s in sentences if s.strip()]
    avg_sent_len = sum(len(s) for s in sentences) / max(len(sentences), 1)

    metaphor_count = len(re.findall(r'像|仿佛|如同|宛若|宛如', text))

    return {
        "word_count": count_cn(text),
        "mind_count": mind_count,
        "god_count": god_count,
        "template_count": template_count,
        "image_counts": image_counts,
        "image_freq": image_freq,
        "head_images": head_images,
        "tail_images": tail_images,
        "total_images": total_images,
        "short_ratio": round(short_ratio, 1),
        "avg_sent_len": round(avg_sent_len, 1),
        "metaphor_count": metaphor_count,
    }


def compute_score(metrics: dict, baseline: dict) -> dict:
    scores = {}
    mind_max = max(baseline.get("mind_count", 0) + 2, 2)
    scores["心理旁白"] = round(max(0, 2.5 * (1 - metrics["mind_count"] / mind_max)), 1)
    scores["上帝视角"] = 1.5 if metrics["god_count"] <= 1 else 0.5
    scores["AI模板句"] = round(1.5 if metrics["template_count"] <= 1 else max(0, 1.5 - metrics["template_count"] * 0.5), 1)
    image_count = sum(1 for v in metrics["image_counts"].values() if v > 0)
    # 2026-11-08 P0-2(A)：意象覆盖上限 2.0→1.2，改为中性（不再正向奖励堆意象）。
    # 原逻辑每章堆满意象就拿满 2.0，与「去打卡」方向相反。1.2 上限意味着
    # 出现 ≥3 个意象才拿满，且单章出现再多也不额外加分。
    scores["意象覆盖"] = round(min(1.2, image_count * 0.5), 1)
    short_diff = abs(metrics["short_ratio"] - baseline.get("short_ratio", 40))
    scores["短句占比"] = round(max(0, 1.5 * (1 - short_diff / 50)), 1)
    sent_diff = abs(metrics["avg_sent_len"] - baseline.get("avg_sent_len", 18))
    scores["平均句长"] = round(max(0, 1.0 * (1 - sent_diff / 10)), 1)

    # 意象打卡扣分（用户反馈：定稿"开头结尾全是糖纸"，意象当差事打卡）。
    # 只罚位置滥用（章首/章尾是钩子位，不是意象打卡位），每个意象扣 0.3，最多扣 1.2。
    stamping = len(metrics.get("head_images", [])) + len(metrics.get("tail_images", []))
    stamp_penalty = round(min(1.2, stamping * 0.3), 1)
    if stamp_penalty:
        scores["意象打卡扣分"] = -stamp_penalty

    scores["总分"] = round(sum(scores.values()), 1)
    return scores


def load_chapter(num: int) -> tuple:
    for fmt in FILE_PATTERNS:
        p = (CHAPTERS_DIR / fmt.format(num=num))
        if not p.exists():
            # 也尝试草稿目录（活动书）
            p = (bc.chapters_dir() / fmt.format(num=num))
        if p.exists():
            full = p.read_text(encoding="utf-8")
            js = full.find("```json")
            body = full[:js].strip() if js > 0 else full.strip()
            return body, p.name
    return "", "无文件"


def audit_chapter(num: int, baseline: dict = None) -> dict:
    body, source = load_chapter(num)
    if not body:
        return {"chapter": num, "source": "无", "error": "未找到章节"}
    metrics = compute_metrics(body)
    if baseline:
        scores = compute_score(metrics, baseline)
    else:
        scores = {"总分": 10.0}
    return {"chapter": num, "source": source, "metrics": metrics, "scores": scores}


def generate_report(results: list, baseline: dict):
    """生成验收报表"""
    lines = []
    lines.append("# 全卷文风验收报表\n")
    lines.append(f"- 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    lines.append(f"- 校验范围: 第{','.join(str(r['chapter']) for r in results)}章\n")
    lines.append(f"- 基准: 第1-2章均值\n\n")

    lines.append("## 一、综合指标对比\n\n")
    lines.append("| 章节 | 来源 | 字数 | 心理旁白 | 上帝视角 | AI模板 | 意象 | 短句比 | 句长 | 比喻 | 文风分 |")
    lines.append("|------|------|:----:|:------:|:------:|:------:|:----:|:------:|:----:|:----:|:------:|")
    for r in results:
        m = r["metrics"]
        s = r["scores"]
        status = "✅" if s["总分"] >= 8.0 else "⚠️"
        lines.append(f"| 第{r['chapter']}章 | {r['source']} | {m['word_count']} | {m['mind_count']} | {m['god_count']} | {m['template_count']} | {m['total_images']} | {m['short_ratio']}% | {m['avg_sent_len']} | {m['metaphor_count']} | {status} {s['总分']} |")

    lines.append(f"\n**基准线:** 心理旁白{baseline.get('mind_count',0)}处 | 短句占比{baseline.get('short_ratio',0)}% | 平均句长{baseline.get('avg_sent_len',0)}字\n")
    pass_count = sum(1 for r in results if r["scores"]["总分"] >= 8.0)
    lines.append(f"**通过率:** {pass_count}/{len(results)}章（≥8分）\n\n")

    lines.append("## 二、评分明细\n\n")
    lines.append("| 章节 | 心理旁白(2.5) | 上帝视角(1.5) | AI模板(1.5) | 意象覆盖(2.0) | 短句占比(1.5) | 平均句长(1.0) | **总分** |")
    lines.append("|------|:------------:|:------------:|:----------:|:------------:|:------------:|:------------:|:--------:|")
    for r in results:
        s = r["scores"]
        lines.append(f"| 第{r['chapter']}章 | {s['心理旁白']} | {s['上帝视角']} | {s['AI模板句']} | {s['意象覆盖']} | {s['短句占比']} | {s['平均句长']} | **{s['总分']}** |")

    lines.append("\n## 三、核心意象分布\n\n")
    lines.append("| 章节 | 糖纸 | 虎口伤疤 | 豆浆 | 铁锈味 | 稳定剂 | 总计 |")
    lines.append("|------|:----:|:------:|:----:|:------:|:------:|:----:|")
    for r in results:
        ic = r["metrics"]["image_counts"]
        lines.append(f"| 第{r['chapter']}章 | {ic['糖纸']} | {ic['虎口伤疤']} | {ic['豆浆']} | {ic['铁锈味']} | {ic['稳定剂']} | {r['metrics']['total_images']} |")

    report_path = REPORT_DIR / "全卷文风验收报表.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main():
    parser = argparse.ArgumentParser(description="文风单项校验工具")
    parser.add_argument("--chapter", type=int, help="单章校验")
    parser.add_argument("--chapters", type=str, help="批量校验，逗号分隔，如 1,2,3,4,5")
    parser.add_argument("--report", action="store_true", help="生成完整验收报表")
    args = parser.parse_args()

    if args.chapter:
        chapters = [args.chapter]
    elif args.chapters:
        chapters = [int(c.strip()) for c in args.chapters.split(",")]
    else:
        chapters = [1, 2, 3, 4, 5]

    print("=" * 50)
    print(f"文风校验: 第{','.join(str(c) for c in chapters)}章")
    print("=" * 50)

    # 计算基准（第1-2章）
    baseline_chapters = [1, 2]
    base_metrics = []
    for ch in baseline_chapters:
        body, _ = load_chapter(ch)
        if body:
            base_metrics.append(compute_metrics(body))

    baseline = {}
    if base_metrics:
        baseline["mind_count"] = round(sum(m["mind_count"] for m in base_metrics) / len(base_metrics), 1)
        baseline["short_ratio"] = round(sum(m["short_ratio"] for m in base_metrics) / len(base_metrics), 1)
        baseline["avg_sent_len"] = round(sum(m["avg_sent_len"] for m in base_metrics) / len(base_metrics), 1)
        print(f"基准: 心理旁白{baseline['mind_count']}处, 短句{baseline['short_ratio']}%, 句长{baseline['avg_sent_len']}字")

    results = []
    for ch in chapters:
        r = audit_chapter(ch, baseline)
        results.append(r)
        if "error" in r:
            print(f"  第{ch}章: ❌ {r['error']}")
        else:
            s = r["scores"]
            status = "✅" if s["总分"] >= 8.0 else "⚠️"
            m = r["metrics"]
            print(f"  第{ch}章 ({r['source']}): {status} {s['总分']}/10 | {m['word_count']}字 | 心理{m['mind_count']} | 意象{m['total_images']}")

    if args.report and len(results) >= 2:
        path = generate_report(results, baseline)
        print(f"\n报表: {path}")

    pass_count = sum(1 for r in results if r.get("scores", {}).get("总分", 0) >= 8.0)
    print(f"\n通过: {pass_count}/{len(results)}章")


if __name__ == "__main__":
    main()