#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
style_consistency_check.py — 文风一致性轻量校验（本地正则+统计，无需调用云端模型）

检查维度：
1. 核心意象复用频率（糖纸/虎口/豆浆/铁锈味/稳定剂）
2. 心理旁白占比（直白心理句数 / 总句数）
3. 长短句配比（短句≤15字 vs 长句>15字）
4. 叙事视角漂移检测（上帝视角句数）
5. 人物专属微动作覆盖率

输出：文风波动报告，超标标记人工复核
"""

import re
import sys
from pathlib import Path
from collections import Counter
from typing import Dict, List, Tuple


def count_sentences(text: str) -> List[str]:
    """按句号/问号/感叹号/省略号分句"""
    sentences = re.split(r'[。！？!?…]{1,2}', text)
    return [s.strip() for s in sentences if s.strip()]


def check_image_frequency(text: str) -> Dict[str, int]:
    """检查核心意象复用频率"""
    images = {
        "糖纸": r'糖纸',
        "虎口/伤疤": r'虎口|伤疤',
        "豆浆": r'豆浆',
        "铁锈味": r'铁锈|锈味',
        "稳定剂/针管": r'稳定剂|针管|注射',
    }
    result = {}
    for name, pattern in images.items():
        matches = re.findall(pattern, text)
        result[name] = len(matches)
    return result


def check_mind_narration_ratio(text: str) -> Tuple[int, float]:
    """检查直白心理旁白占比"""
    mind_patterns = [
        r'心中',
        r'内心',
        r'心底',
        r'心头',
        r'脑海里',
        r'感到',
        r'觉得',
        r'知道(?!了|吗|什么|怎么|谁|哪|多少)',  # "他知道" 但不匹配 "知道了"
        r'意识到',
        r'察觉',
        r'感觉',
        r'似乎',
        r'仿佛',
        r'好像',
        r'忍不住',
        r'不禁',
        r'不由得',
        r'莫名',
        r'突然想',
        r'忽然想',
    ]
    sentences = count_sentences(text)
    total = len(sentences)
    mind_count = 0
    for s in sentences:
        for pattern in mind_patterns:
            if re.search(pattern, s):
                mind_count += 1
                break
    ratio = mind_count / total if total > 0 else 0
    return mind_count, ratio


def check_sentence_length(text: str) -> Dict[str, int]:
    """检查长短句配比"""
    sentences = count_sentences(text)
    short = sum(1 for s in sentences if len(s) <= 15)
    medium = sum(1 for s in sentences if 15 < len(s) <= 30)
    long = sum(1 for s in sentences if len(s) > 30)
    return {
        "短句(≤15字)": short,
        "中句(16-30字)": medium,
        "长句(>30字)": long,
        "总句数": len(sentences),
    }


def check_god_perspective(text: str) -> int:
    """检查上帝视角句数"""
    god_patterns = [
        r'无人知晓',
        r'谁也不[知道会]',
        r'没人[注意发现看见]',
        r'暗中',
        r'暗地里',
        r'在[那这][里边处]',
        r'而[在於于远遥另那这]',
        r'从未[有人被]',
        r'没有[人谁]',
    ]
    sentences = count_sentences(text)
    count = 0
    for s in sentences:
        for pattern in god_patterns:
            if re.search(pattern, s):
                count += 1
                break
    return count


def check_character_actions(text: str, book: str | None = None) -> Dict[str, bool]:
    """检查人物专属微动作覆盖率。

    ★ 2026-11-10 修（严重）：原来写死《九曲锈河》的五个角色
    （林渊/秦烈/顾轻舟/沈孤鸿/锈）及其专属动作。换成《驿路残影》后，
    质检仍然拿旧书角色去比对，必然报「缺失人物微动作: 林渊·摸虎口…」
    —— 噪音，而且会把 writer 往旧书风格拽。

    现在改为：从本书规则里读 `character_actions`
    （rules.json 的 character_actions 字段，形如
      {"陈疾": ["擦汗避开旧疤", "先护文书"], "老贺": ["摩挲酒葫芦"]}），
    没配就返回空字典 —— 不检查，而不是拿别人的角色来检查。
    """
    actions: Dict[str, str] = {}
    try:
        import book_context as _bc
        rules = _bc.load_rules(book)
        raw = rules.get("character_actions") or {}
        if isinstance(raw, dict):
            for name, moves in raw.items():
                if not isinstance(moves, (list, tuple)) or not moves:
                    continue
                # 用整句动作原文做特征（不做 [:12] 截断 —— 截断会把
                # 「擦汗避开旧疤」这种 6 字词切坏，导致永远匹配不上）。
                alts = "|".join(
                    re.escape(str(m)) for m in moves if str(m).strip())
                if not alts:
                    continue
                n = re.escape(str(name))
                actions[f"{name}·{'/'.join(str(m) for m in moves[:3])}"] = (
                    rf"({n}.*?(?:{alts}))|(?:(?:{alts}).*?{n})")
    except Exception:
        actions = {}

    result = {}
    for name, pattern in actions.items():
        result[name] = bool(re.search(pattern, text, re.DOTALL))
    return result


def analyze_chapter(filepath: Path) -> dict:
    """分析单章文风"""
    text = filepath.read_text(encoding="utf-8")
    # 取纯正文（不含JSON块）
    body = text.split("```json")[0] if "```json" in text else text

    images = check_image_frequency(body)
    mind_count, mind_ratio = check_mind_narration_ratio(body)
    sentence_stats = check_sentence_length(body)
    god_count = check_god_perspective(body)
    # 从路径推本书名（…/书库/<书>/02_正文/xx.md），让微动作规则按书取
    # 注意：Path.parts 在 Windows 上含盘符与全部层级，不能只靠 index("书库")
    # 猜（中文目录名 + resolve 行为不一致时会拿不到）。改为向上找：
    # 从文件所在目录逐级上溯，遇到「书库」的下一级即书名。
    _book = None
    try:
        cur = filepath.resolve().parent
        for _ in range(6):
            if cur.name == "书库" or cur.name.lower() == "bookstore":
                _book = filepath.resolve().relative_to(cur).parts[0]
                break
            if cur.parent == cur:
                break
            cur = cur.parent
    except (ValueError, OSError):
        _book = None
    char_actions = check_character_actions(body, _book)

    return {
        "file": filepath.name,
        "word_count": len(re.sub(r'[^\u4e00-\u9fff]', '', body)),
        "images": images,
        "total_images": sum(images.values()),
        "mind_narration": {"count": mind_count, "ratio": round(mind_ratio, 3)},
        "sentence_stats": sentence_stats,
        "god_perspective": god_count,
        "character_actions": char_actions,
        "missing_actions": [k for k, v in char_actions.items() if not v],
    }


def generate_report(results: List[dict]) -> str:
    """生成文风波动报告"""
    lines = []
    lines.append("=" * 60)
    lines.append("  本书 — 文风一致性校验报告")
    lines.append("=" * 60)

    for r in results:
        lines.append(f"\n## {r['file']} ({r['word_count']}字)")
        lines.append(f"  意象复用: {r['images']} (总计{r['total_images']}次)")
        lines.append(f"  心理旁白: {r['mind_narration']['count']}句 / {r['mind_narration']['ratio']*100:.1f}%")
        lines.append(f"  句式分布: 短句{r['sentence_stats']['短句(≤15字)']} / 中句{r['sentence_stats']['中句(16-30字)']} / 长句{r['sentence_stats']['长句(>30字)']} (总{r['sentence_stats']['总句数']}句)")
        lines.append(f"  上帝视角: {r['god_perspective']}句")
        if r['missing_actions']:
            lines.append(f"  ⚠️ 缺失微动作: {', '.join(r['missing_actions'])}")

        # 超标判断
        warnings = []
        if r['total_images'] < 3:
            warnings.append(f"意象不足(仅{r['total_images']}次，需≥3)")
        if r['mind_narration']['ratio'] > 0.08:
            warnings.append(f"心理旁白偏高({r['mind_narration']['ratio']*100:.1f}%，阈值8%)")
        if r['god_perspective'] > 0:
            warnings.append(f"上帝视角{r['god_perspective']}句")
        if r['missing_actions']:
            warnings.append(f"人物微动作缺失")

        if warnings:
            lines.append(f"  🔴 超标: {', '.join(warnings)}")
        else:
            lines.append(f"  ✅ 文风一致性达标")

    # 跨章波动检测
    if len(results) >= 2:
        lines.append(f"\n## 跨章波动检测")
        mind_ratios = [r['mind_narration']['ratio'] for r in results]
        if max(mind_ratios) - min(mind_ratios) > 0.05:
            lines.append(f"  ⚠️ 心理旁白占比波动过大: {min(mind_ratios)*100:.1f}% ~ {max(mind_ratios)*100:.1f}% (差{max(mind_ratios)-min(mind_ratios):.3f})")
        else:
            lines.append(f"  ✅ 心理旁白占比稳定: {min(mind_ratios)*100:.1f}% ~ {max(mind_ratios)*100:.1f}%")

        img_totals = [r['total_images'] for r in results]
        if max(img_totals) - min(img_totals) > 5:
            lines.append(f"  ⚠️ 意象复用频率波动过大: {min(img_totals)} ~ {max(img_totals)}")
        else:
            lines.append(f"  ✅ 意象复用频率稳定: {min(img_totals)} ~ {max(img_totals)}")

    lines.append("\n" + "=" * 60)
    return "\n".join(lines)


if __name__ == "__main__":
    # 2026-11 多书化：活动书的 02_正文 + 定稿归档，书名不再写死
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import book_context as bc
    base = Path(__file__).resolve().parent.parent

    chapters = []
    for d in (bc.chapters_dir(), bc.archive_dir()):
        if not d.is_dir():
            continue
        for i in range(1, 6):
            for pat in (f"第{i:02d}章.md", f"第{i}章.md",
                        f"第{i:02d}章_最终定稿.md"):
                p = d / pat
                if p.exists() and p not in chapters:
                    chapters.append(p)

    if not chapters:
        print("未找到章节文件（先跑 init_new_book.py 并写章节）")
        sys.exit(1)

    results = [analyze_chapter(p) for p in sorted(chapters)]
    report = generate_report(results)
    print(report)

    # 保存报告
    report_path = base / "03_报告与日志" / "style_consistency_report.txt"
    report_path.write_text(report, encoding="utf-8")
    print(f"\n报告已保存: {report_path}")