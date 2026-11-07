#!/usr/bin/env python3
"""
章节文风精修脚本（Agnes企业版）
==============================
读取 model_switch.yaml 切换模型，对指定章节做文风精修。
剧情、伏笔、人物身份、事件走向 100% 保留，仅优化文风。

用法:
  python chapter_style_refine.py --chapter 3
  python chapter_style_refine.py --chapter 3,4,5
"""

import openai
import time
import re
import sys
import argparse
import yaml
from pathlib import Path
from datetime import datetime

# ============================================================
# 配置加载
# ============================================================

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(Path(__file__).parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
SWITCH_PATH = PROJECT_ROOT / "model_switch.yaml"
CHAPTERS_DIR = bc.chapters_dir()
OUTLINE_DIR = bc.outline_dir()
STYLE_LOCKS = bc.style_locks_dir()
# 2026-11：旧 03_报告与日志 已归档，报告写进当前书的目录
REPORT_DIR = bc.book_root() / "06_报告"
REPORT_DIR.mkdir(parents=True, exist_ok=True)


def load_model_config():
    with open(SWITCH_PATH, "r", encoding="utf-8") as f:
        switch = yaml.safe_load(f)
    active = switch["active_model"]
    return switch["models"][active]


MODEL_CFG = load_model_config()


def count_pure_chinese(text: str) -> int:
    return len(re.sub(r'[^\u4e00-\u9fff]', '', text))


def load_resource(path: Path) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def load_chapter_body(num: int) -> tuple:
    for fmt in [f"第{num:02d}章_统一版.md", f"第{num:02d}章_时序修复.md", f"第{num:02d}章_精修版.md", f"第{num:02d}章_扩容定稿.md", f"第{num:02d}章.md", f"第{num}章.md"]:
        p = CHAPTERS_DIR / fmt
        if p.exists():
            full = p.read_text(encoding="utf-8")
            json_start = full.find("```json")
            if json_start > 0:
                return full[:json_start].strip(), full[json_start:]
            return full.strip(), ""
    return "", ""


# ============================================================
# 精修核心
# ============================================================

def build_refine_system_prompt() -> str:
    return """你是一位精通《龙族》风格的小说精修师。你的任务是对一章小说做文风精修。

## 精修规则（必须遵守）

### 规则1：剧情绝对保留
- 所有事件、情节、人物对话内容、伏笔线索、人物身份、关系变化 —— 100%保留，一个字都不许改

### 规则2：心理描写死刑级约束（最高优先级）
- 全文禁止出现以下任何直白心理概括：
  "他感到""他觉得""他意识到""他忽然明白""他这才发现""他猛然""他心中""他内心""他隐约""他似乎明白"
- 禁止出现以下情绪词：绝望、麻木、空洞、凄凉、苦涩、恐惧、嘲弄
- 所有情绪必须通过动作和感官细节外化，不准直接命名情绪
- 这是最高优先级约束，必须逐句检查

### 规则3：断句节奏
- 正常叙事2-4句成段，短句仅用于强调，禁止逐句独立成段

### 规则4：比喻限制
- 单章比喻不超过5处，禁止"感官+像..."模板化句式

### 规则5：意象补全
- 确保糖纸、虎口伤疤、豆浆、铁锈味、稳定剂至少出现3个

### 规则6：人物微动作
- 林渊：摸虎口、舔嘴唇、糖纸塞嘴里
- 秦烈：拍肩膀（用力）、猛灌豆浆、嘴角挂血
- 顾轻舟：食指敲桌面、双手插白大褂口袋
- 锈：歪头笑、纯黑眼睛、指太阳穴
- 小桃：用袖子擦嘴、晃脚、双手捧杯子

### 规则7：禁用AI模板句
- 禁用：心中一震、心头一紧、面色惨白、五味杂陈、空气仿佛凝固

### 规则8：格式
- 直接输出精修后的完整正文，不要加任何前缀说明
- 保持原文的段落分隔符和对话格式"""


def build_refine_user_prompt(target_body: str, ch1_body: str, ch2_body: str,
                              core_image: str, char_action: str,
                              outline_text: str) -> str:
    ch1_sample = ch1_body[:2000]
    ch2_sample = ch2_body[:2000]

    return f"""## 文风对标范文（第1-2章，最高权重）

### 第1章范文片段：
{ch1_sample}

### 第2章范文片段：
{ch2_sample}

---
## 核心意象库（必须使用）
{core_image}

## 人物行为库（必须遵守）
{char_action}

---
## 本章细纲参考（了解剧情走向，不可偏离）
{outline_text[:1500] if outline_text else "无"}

---
## 待精修章节原文（请精修以下全文）

{target_body}

---
## 精修要求
1. 剧情、人物、伏笔 100% 保留，只改写法
2. 文风对齐上面第1-2章范文的语感、断句、对话节奏
3. 补全糖纸/虎口/豆浆/铁锈味/稳定剂核心意象
4. 删除直白心理旁白，改为动作和感官细节
5. 人物对话使用专属微动作和语气
6. 禁用AI模板句
7. 直接输出精修后的完整正文，不需要任何说明"""


def call_refine(system_prompt: str, user_prompt: str) -> dict:
    client = openai.OpenAI(
        base_url=MODEL_CFG["base_url"],
        api_key=MODEL_CFG["api_key"],
        timeout=MODEL_CFG["timeout"],
    )
    start = time.time()
    try:
        response = client.chat.completions.create(
            model=MODEL_CFG["model"],
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=MODEL_CFG["temperature"],
            max_tokens=MODEL_CFG["max_tokens"],
        )
        elapsed = time.time() - start
        output = response.choices[0].message.content or ""
        return {
            "success": True,
            "output": output,
            "elapsed": round(elapsed, 1),
            "input_tokens": response.usage.prompt_tokens if response.usage else 0,
            "error": None,
        }
    except Exception as e:
        return {
            "success": False,
            "output": "",
            "elapsed": round(time.time() - start, 1),
            "input_tokens": 0,
            "error": str(e),
        }


# ============================================================
# 文风校验
# ============================================================

def check_style_metrics(text: str) -> dict:
    mind_patterns = [
        "他感到", "他觉得", "他意识到", "他忽然明白", "他这才发现",
        "他猛然", "他心中", "他内心", "他隐约", "他似乎明白",
        "绝望", "麻木", "空洞", "凄凉", "苦涩", "恐惧", "嘲弄",
    ]
    mind_count = sum(1 for p in mind_patterns if p in text)
    god_patterns = ["他知道", "他意识到", "他忽然明白", "他这才发现", "他感到"]
    god_count = sum(1 for p in god_patterns if p in text)
    template_patterns = [
        "心中一震", "心头一紧", "面色惨白", "五味杂陈", "空气仿佛凝固",
        "他忽然意识到", "他猛然发现", "他这才明白", "在这一刻",
    ]
    template_count = sum(1 for p in template_patterns if p in text)
    image_checks = {
        "糖纸": ["糖纸", "奶糖", "甜味"],
        "虎口伤疤": ["虎口", "伤疤", "黑线"],
        "豆浆": ["豆浆"],
        "铁锈味": ["铁锈", "锈味"],
        "稳定剂": ["稳定剂", "针管", "注射"],
    }
    image_counts = {name: sum(1 for kw in keywords if kw in text)
                    for name, keywords in image_checks.items()}
    total_images = sum(image_counts.values())
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    short_lines = [l for l in lines if 1 <= len(l) <= 15]
    short_ratio = len(short_lines) / max(len(lines), 1)
    sentences = re.split(r'[。！？]', text)
    sentences = [s.strip() for s in sentences if s.strip()]
    avg_sent_len = sum(len(s) for s in sentences) / max(len(sentences), 1)
    long_sent = [s for s in sentences if len(s) > 30]
    short_sent = [s for s in sentences if len(s) <= 8]
    return {
        "mind_count": mind_count,
        "god_count": god_count,
        "template_count": template_count,
        "image_counts": image_counts,
        "total_images": total_images,
        "short_ratio": round(short_ratio * 100, 1),
        "avg_sent_len": round(avg_sent_len, 1),
        "long_sent_count": len(long_sent),
        "short_sent_count": len(short_sent),
    }


def generate_comparison(before: dict, after: dict, baseline: dict) -> str:
    lines = ["## 文风指标对比", "",
             "| 指标 | 精修前 | 精修后 | 1-2章基准 | 是否改善 |",
             "|------|:------:|:------:|:---------:|:--------:|"]

    def cmp(key, label, unit=""):
        b = before.get(key, 0)
        a = after.get(key, 0)
        c = baseline.get(key, 0)
        if key in ("mind_count", "god_count", "template_count"):
            arrow = "✅" if a <= b else "⚠️"
        elif key == "total_images":
            arrow = "✅" if a >= b else "⚠️"
        elif key == "short_ratio":
            arrow = "✅" if abs(a - c) < abs(b - c) else "⚠️"
        else:
            arrow = "✅" if abs(a - c) <= abs(b - c) else "⚠️"
        lines.append(f"| {label} | {b}{unit} | {a}{unit} | {c}{unit} | {arrow} |")

    cmp("mind_count", "心理旁白")
    cmp("god_count", "上帝视角")
    cmp("template_count", "AI模板句")
    cmp("total_images", "意象出现")
    cmp("short_ratio", "短句占比", "%")
    cmp("avg_sent_len", "平均句长", "字")
    cmp("long_sent_count", "长句(>30字)")
    cmp("short_sent_count", "极短句(≤8字)")

    lines.append("")
    lines.append("### 意象分布")
    lines.append("| 意象 | 精修前 | 精修后 |")
    lines.append("|------|:------:|:------:|")
    for name in ["糖纸", "虎口伤疤", "豆浆", "铁锈味", "稳定剂"]:
        b = before["image_counts"].get(name, 0)
        a = after["image_counts"].get(name, 0)
        lines.append(f"| {name} | {b} | {a} |")
    return "\n".join(lines)


# ============================================================
# 主流程
# ============================================================

def refine_chapter(chapter_num: int) -> dict:
    print(f"\n{'='*60}")
    print(f"精修第{chapter_num}章")
    print(f"{'='*60}")

    ch1_body, _ = load_chapter_body(1)
    ch2_body, _ = load_chapter_body(2)
    target_body, json_block = load_chapter_body(chapter_num)

    if not target_body:
        print(f"  [ERROR] 第{chapter_num}章不存在")
        return {"success": False, "error": "章节不存在"}

    core_image = load_resource(STYLE_LOCKS / "core_image.md")
    char_action = load_resource(STYLE_LOCKS / "character_action.md")

    outline_text = ""
    for fmt in [f"细纲_第{chapter_num:02d}章.md", f"细纲_第{chapter_num}章.md"]:
        op = OUTLINE_DIR / fmt
        if op.exists():
            outline_text = op.read_text(encoding="utf-8")
            break

    before_metrics = check_style_metrics(target_body)
    print(f"  精修前: {count_pure_chinese(target_body)}字, "
          f"心理旁白{before_metrics['mind_count']}处, "
          f"意象{before_metrics['total_images']}次")

    system_prompt = build_refine_system_prompt()
    user_prompt = build_refine_user_prompt(
        target_body, ch1_body, ch2_body,
        core_image, char_action, outline_text
    )

    print(f"  模型: {MODEL_CFG['name']} | Prompt: {len(user_prompt)}字符")
    print(f"  调用 API...")

    result = call_refine(system_prompt, user_prompt)
    if not result["success"]:
        print(f"  [ERROR] 精修失败: {result['error']}")
        return {"success": False, "error": result["error"]}

    refined_body = result["output"]
    if refined_body.startswith("```"):
        refined_body = refined_body.split("\n", 1)[1] if "\n" in refined_body else refined_body
        if refined_body.endswith("```"):
            refined_body = refined_body[:-3]

    print(f"  精修完成: {result['elapsed']}s, 输出{count_pure_chinese(refined_body)}字")

    after_metrics = check_style_metrics(refined_body)
    print(f"  精修后: 心理旁白{after_metrics['mind_count']}处, "
          f"意象{after_metrics['total_images']}次")

    # 保存
    refined_full = refined_body.strip() + "\n\n" + json_block if json_block else refined_body.strip()
    refined_path = CHAPTERS_DIR / f"第{chapter_num:02d}章_精修版.md"
    refined_path.write_text(refined_full, encoding="utf-8")
    print(f"  精修版已保存: {refined_path.name}")

    # 对比报告
    ch1_metrics = check_style_metrics(ch1_body)
    ch2_metrics = check_style_metrics(ch2_body)
    baseline = {}
    for k in ch1_metrics:
        if isinstance(ch1_metrics[k], (int, float)):
            baseline[k] = round((ch1_metrics[k] + ch2_metrics[k]) / 2, 1)
        else:
            baseline[k] = ch1_metrics[k]

    comparison = generate_comparison(before_metrics, after_metrics, baseline)
    comparison += f"\n\n### 精修概要\n"
    comparison += f"- 模型: {MODEL_CFG['name']}\n"
    comparison += f"- 耗时: {result['elapsed']}s\n"
    comparison += f"- 精修前: {count_pure_chinese(target_body)}字 → 精修后: {count_pure_chinese(refined_body)}字\n"

    comp_path = REPORT_DIR / f"精修对比_第{chapter_num:02d}章.md"
    comp_path.write_text(comparison, encoding="utf-8")
    print(f"  对比报告: {comp_path.name}")

    return {
        "success": True,
        "chapter": chapter_num,
        "before_words": count_pure_chinese(target_body),
        "after_words": count_pure_chinese(refined_body),
        "before_metrics": before_metrics,
        "after_metrics": after_metrics,
        "elapsed": result["elapsed"],
    }


def main():
    parser = argparse.ArgumentParser(description="章节文风精修")
    parser.add_argument("--chapter", type=str, required=True,
                        help="章节号，逗号分隔，如 3,4,5")
    args = parser.parse_args()

    chapters = [int(c.strip()) for c in args.chapter.split(",")]

    print("=" * 60)
    print(f"章节文风精修（{MODEL_CFG['name']}）")
    print(f"精修章节: 第{','.join(str(c) for c in chapters)}章")
    print("=" * 60)

    all_results = []
    for ch in chapters:
        result = refine_chapter(ch)
        all_results.append(result)

    print(f"\n{'='*60}")
    print("精修汇总")
    print(f"{'='*60}")
    success = [r for r in all_results if r["success"]]
    failed = [r for r in all_results if not r["success"]]
    print(f"成功: {len(success)}章, 失败: {len(failed)}章")

    for r in success:
        b = r["before_metrics"]
        a = r["after_metrics"]
        print(f"  第{r['chapter']}章: {r['before_words']}→{r['after_words']}字, "
              f"心理旁白{b['mind_count']}→{a['mind_count']}, "
              f"意象{b['total_images']}→{a['total_images']}, "
              f"耗时{r['elapsed']}s")

    for r in failed:
        print(f"  第{r.get('chapter', '?')}章: 失败 - {r.get('error', '未知')}")

    print(f"\n精修版: 02_正文/第XX章_精修版.md")
    print(f"对比报告: 03_报告与日志/精修对比_第XX章.md")


if __name__ == "__main__":
    main()