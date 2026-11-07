#!/usr/bin/env python3
"""
第5章定向扩容脚本（Agnes企业版 + 自动分块）
============================================
读取 model_switch.yaml 切换模型，对精修后第5章做定向扩容。
自动按场景分块，每块独立请求，最后拼接+全局校准。
仅补充环境/感官/微动作细节，严禁新增剧情。目标 ≥3100字。

用法:
  python chapter_fill_extend.py
"""

import openai
import time
import re
import sys
import difflib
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
    cfg = switch["models"][active]
    cfg["key"] = active  # 记录模型标识
    return cfg


MODEL_CFG = load_model_config()


def count_pure_chinese(text: str) -> int:
    return len(re.sub(r'[^\u4e00-\u9fff]', '', text))


def load_resource(path: Path) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


# ============================================================
# 分块工具
# ============================================================

def split_into_scenes(text: str, max_chars: int = 1200) -> list:
    """按 --- 分隔符拆分为场景块，每块不超过 max_chars 汉字"""
    raw_parts = text.split("\n---\n")
    chunks = []
    current = []
    current_len = 0

    for part in raw_parts:
        part_len = count_pure_chinese(part)
        if current_len + part_len > max_chars and current:
            chunks.append("\n---\n".join(current))
            current = [part]
            current_len = part_len
        else:
            current.append(part)
            current_len += part_len

    if current:
        chunks.append("\n---\n".join(current))

    return chunks


def get_context_tail(text: str, chars: int = 300) -> str:
    """取文本末尾约300字作为上下文衔接"""
    tail = text[-chars * 2:]  # 多取一些防止截断中文字符
    return tail[-chars:] if len(tail) > chars else tail


# ============================================================
# 扩容核心
# ============================================================

def build_expand_system_prompt() -> str:
    return """你是一位精通《龙族》风格的小说编辑。你的任务是对一段小说片段做定向扩容，仅补充环境描写、感官细节和人物微动作，绝不动剧情。

## 扩容规则（死刑级约束）

### 规则1：剧情绝对冻结
- 所有事件顺序、人物对话、伏笔线索、人物身份、关系变化 —— 一字不改
- 禁止新增任何对话、冲突、隐藏线索、新人物、新事件
- 你只能做一件事：在原有段落之间插入描写

### 规则2：只补充三类描写
① 环境氛围：晨光/暮色光影、厂房锈迹、公交站水渍、便利店蒸汽、走廊回音、测试室仪器嗡鸣
② 感官延伸：口腔塑料涩味、皮肤冰凉触感、空气铁锈霉味、远处低频噪音、布料摩擦声
③ 人物微动作：林渊反复揉捏糖纸、指尖摩挲虎口伤疤、手指攥紧裤缝、喉咙吞咽、眼皮颤动

### 规则3：文风对齐
- 句式：舒缓长句为主，2-4句成段，禁止逐句独立成段
- 情绪：删除直白心理词，改为动作+感官外化
- 比喻：新增比喻不超过2处，禁用AI套话

### 规则4：人物微动作
- 林渊：摸虎口、舔嘴唇、糖纸塞嘴里、揉捏糖纸、攥裤缝
- 小桃：用袖子擦嘴、晃脚、踮脚尖、双手捧杯子
- 顾轻舟：食指敲桌面、双手插白大褂口袋
- 江寒衣：微笑像面具、走路没有声音

### 规则5：格式
- 直接输出扩容后的完整片段，不要加任何前缀说明
- 保持原文的段落分隔符（---）"""


def build_expand_user_prompt(fragment: str, context: str, style_context: str) -> str:
    return f"""## 文风参考
{style_context}

## 前文衔接（保持连贯）
{context if context else "（本章开头，无前文）"}

---
## 待扩容片段

{fragment}

---
## 扩容要求
1. 剧情、对话、伏笔、事件 100% 冻结，只穿插环境/感官/微动作描写
2. 新增内容全部嵌入原有段落之间，不拆分主线事件
3. 目标：片段扩容约20-30%
4. 文风：舒缓长句，2-4句成段，禁止逐句独立成段
5. 意象：自然嵌入糖纸/虎口/铁锈味/豆浆/稳定剂
6. 直接输出扩容后的完整片段，不需要任何说明"""


def build_global_calibrate_system_prompt() -> str:
    return """你是一位精通《龙族》风格的小说精修师。你的任务是对拼接后的完整章节做全局文风统一校准。

## 校准规则
1. 统一断句节奏：确保全章2-4句成段，消除逐句独立成段的碎片
2. 统一意象密度：确保糖纸/虎口/铁锈味/豆浆/稳定剂分布均匀，不要集中在某一段
3. 统一人物语气：每个角色的说话方式和微动作前后一致
4. 删除重复描写：如果同一个感官细节在不同段落出现2次以上，删除重复的
5. 剧情、对话、伏笔一字不改

## 格式
- 直接输出校准后的完整章节正文，不要任何说明"""


def call_api(system_prompt: str, user_prompt: str, max_tokens: int = None) -> dict:
    """调用模型API，支持自动重试"""
    if max_tokens is None:
        max_tokens = MODEL_CFG["max_tokens"]

    client = openai.OpenAI(
        base_url=MODEL_CFG["base_url"],
        api_key=MODEL_CFG["api_key"],
        timeout=MODEL_CFG["timeout"],
    )

    max_retries = MODEL_CFG.get("max_retries", 2)
    for attempt in range(max_retries + 1):
        start = time.time()
        try:
            response = client.chat.completions.create(
                model=MODEL_CFG["model"],
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=MODEL_CFG["temperature"],
                max_tokens=max_tokens,
            )
            elapsed = time.time() - start
            output = response.choices[0].message.content or ""
            return {
                "success": True,
                "output": output,
                "elapsed": round(elapsed, 1),
                "error": None,
            }
        except Exception as e:
            err_str = str(e)
            if attempt < max_retries:
                print(f"    [重试 {attempt + 1}/{max_retries}] {err_str[:80]}")
                time.sleep(5)
            else:
                return {
                    "success": False,
                    "output": "",
                    "elapsed": round(time.time() - start, 1),
                    "error": err_str,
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
        "他忽然意识到", "他猛然发现", "他这才明白", "在这一刻", "像一把刀",
        "像一盆冷水", "像被雷劈", "像被抽空",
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
    return {
        "mind_count": mind_count,
        "god_count": god_count,
        "template_count": template_count,
        "image_counts": image_counts,
        "total_images": total_images,
        "short_ratio": round(short_ratio * 100, 1),
        "avg_sent_len": round(avg_sent_len, 1),
    }


def generate_diff_log(original: str, expanded: str) -> str:
    orig_lines = original.splitlines(keepends=True)
    exp_lines = expanded.splitlines(keepends=True)
    diff = difflib.unified_diff(orig_lines, exp_lines, fromfile="精修版", tofile="扩容版", lineterm="")
    additions = []
    in_addition = False
    add_block = []
    for line in diff:
        if line.startswith("@@"):
            if add_block:
                additions.append("".join(add_block))
                add_block = []
            in_addition = True
        elif in_addition and line.startswith("+"):
            if line not in ("+\n", "+\r\n"):
                add_block.append(line)
        elif in_addition and line.startswith("-"):
            pass
        elif in_addition and line.startswith(" "):
            if add_block:
                additions.append("".join(add_block))
                add_block = []
            in_addition = False
    if add_block:
        additions.append("".join(add_block))

    lines_out = [f"## 扩容差异日志", f"", f"- 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                 f"- 新增段落数: {len(additions)}", f"", f"### 新增段落清单", f""]
    for i, block in enumerate(additions, 1):
        clean = block.replace("+", "", 1).strip()
        if clean:
            lines_out.append(f"**新增段落 {i}:**")
            lines_out.append(f"")
            lines_out.append(f"> {clean[:200]}{'...' if len(clean) > 200 else ''}")
            lines_out.append(f"")
    if not additions:
        lines_out.append("> 未检测到明显新增段落")
    return "\n".join(lines_out)


# ============================================================
# 主流程
# ============================================================

def main():
    print("=" * 60)
    print(f"第5章定向扩容（{MODEL_CFG['name']} + 分块机制）")
    print(f"分块: {'启用' if MODEL_CFG.get('chunking') else '关闭'} | "
          f"块大小: {MODEL_CFG.get('chunk_size', 'N/A')}字")
    print("=" * 60)

    # 加载资源
    print("\n[1/7] 加载资源...")
    refined_path = CHAPTERS_DIR / "第05章_精修版.md"
    if not refined_path.exists():
        print("  [ERROR] 第05章_精修版.md 不存在")
        return
    full = refined_path.read_text(encoding="utf-8")
    json_start = full.find("```json")
    target_body = full[:json_start].strip() if json_start > 0 else full.strip()

    before_words = count_pure_chinese(target_body)
    print(f"  精修版: {before_words}字")

    ch1_body = load_resource(CHAPTERS_DIR / "第01章.md")
    ch2_body = load_resource(CHAPTERS_DIR / "第02章.md")
    if ch1_body:
        json_start = ch1_body.find("```json")
        ch1_body = ch1_body[:json_start].strip() if json_start > 0 else ch1_body.strip()
    if ch2_body:
        json_start = ch2_body.find("```json")
        ch2_body = ch2_body[:json_start].strip() if json_start > 0 else ch2_body.strip()

    # 风格上下文
    style_context = f"""核心意象：糖纸（甜味=生命信号）、虎口伤疤（痛觉=存在证明）、豆浆（秦烈/日常）、铁锈味（锈的预兆）、稳定剂（依赖）
人物微动作：林渊（摸虎口、舔嘴唇、糖纸塞嘴里、揉捏糖纸、攥裤缝）、小桃（用袖子擦嘴、晃脚、踮脚尖）、顾轻舟（食指敲桌面、双手插白大褂）、江寒衣（微笑像面具、走路无声）
文风：舒缓长句、2-4句成段、禁止直白心理词、情绪通过感官外化"""

    # 分块
    chunk_size = MODEL_CFG.get("chunk_size", 1200)
    print(f"\n[2/7] 分块（阈值{chunk_size}字）...")
    chunks = split_into_scenes(target_body, chunk_size)
    print(f"  拆分为 {len(chunks)} 块:")
    for i, c in enumerate(chunks):
        print(f"    块{i + 1}: {count_pure_chinese(c)}字")

    # 逐块扩容
    print(f"\n[3/7] 逐块扩容...")
    expanded_chunks = []
    context = ""
    total_elapsed = 0

    for i, chunk in enumerate(chunks):
        print(f"  块{i + 1}/{len(chunks)} ({count_pure_chinese(chunk)}字)...")
        sys_prompt = build_expand_system_prompt()
        usr_prompt = build_expand_user_prompt(chunk, context, style_context)
        result = call_api(sys_prompt, usr_prompt, max_tokens=8192)
        if not result["success"]:
            print(f"    [ERROR] 块{i + 1}扩容失败: {result['error']}")
            print(f"    [WARN] 使用原块内容继续")
            expanded_chunks.append(chunk)
            context = get_context_tail(chunk)
            continue

        expanded = result["output"]
        if expanded.startswith("```"):
            lines = expanded.split("\n")
            expanded = "\n".join(lines[1:]) if len(lines) > 1 else expanded
            if expanded.endswith("```"):
                expanded = expanded[:-3]
        expanded_chunks.append(expanded.strip())
        context = get_context_tail(expanded.strip())
        total_elapsed += result["elapsed"]
        print(f"    {count_pure_chinese(chunk)} → {count_pure_chinese(expanded)}字 ({result['elapsed']}s)")

    # 拼接
    print(f"\n[4/7] 拼接...")
    merged_body = "\n\n---\n\n".join(expanded_chunks)
    merged_words = count_pure_chinese(merged_body)
    print(f"  拼接后: {merged_words}字")

    # 全局校准
    if merged_words >= 2900:
        print(f"\n[5/7] 全局文风统一校准...")
        cal_sys = build_global_calibrate_system_prompt()
        cal_usr = f"## 待校准全文\n\n{merged_body}\n\n---\n直接输出校准后的完整章节正文。"
        cal_result = call_api(cal_sys, cal_usr, max_tokens=24576)
        if cal_result["success"]:
            calibrated = cal_result["output"]
            if calibrated.startswith("```"):
                lines = calibrated.split("\n")
                calibrated = "\n".join(lines[1:]) if len(lines) > 1 else calibrated
                if calibrated.endswith("```"):
                    calibrated = calibrated[:-3]
            final_body = calibrated.strip()
            total_elapsed += cal_result["elapsed"]
            print(f"  校准完成: {merged_words} → {count_pure_chinese(final_body)}字 ({cal_result['elapsed']}s)")
        else:
            print(f"  [WARN] 校准失败: {cal_result['error']}，使用拼接原文")
            final_body = merged_body
    else:
        final_body = merged_body

    after_words = count_pure_chinese(final_body)

    # 保存
    print(f"\n[6/7] 保存...")
    final_path = CHAPTERS_DIR / "第05章_扩容定稿.md"
    final_path.write_text(final_body.strip(), encoding="utf-8")
    print(f"  扩容定稿: {final_path.name}")

    diff_log = generate_diff_log(target_body, final_body)
    (REPORT_DIR / "扩容差异日志_第05章.md").write_text(diff_log, encoding="utf-8")
    print(f"  差异日志: 扩容差异日志_第05章.md")

    # 文风校验
    print(f"\n[7/7] 文风二次校验...")
    before_metrics = check_style_metrics(target_body)
    after_metrics = check_style_metrics(final_body)
    ch1_metrics = check_style_metrics(ch1_body) if ch1_body else before_metrics
    ch2_metrics = check_style_metrics(ch2_body) if ch2_body else before_metrics

    baseline = {}
    for k in ch1_metrics:
        if isinstance(ch1_metrics[k], (int, float)):
            baseline[k] = round((ch1_metrics[k] + ch2_metrics[k]) / 2, 1)
        else:
            baseline[k] = ch1_metrics[k]

    lines = [f"## 文风二次校验报表", f"",
             f"| 指标 | 精修版 | 扩容版 | 1-2章基准 | 状态 |",
             f"|------|:------:|:------:|:---------:|:----:|"]

    def compare(key, label, unit=""):
        b = before_metrics.get(key, 0)
        a = after_metrics.get(key, 0)
        c = baseline.get(key, 0)
        if key in ("mind_count", "god_count", "template_count"):
            arrow = "✅" if a <= c + 1 else "⚠️"
        elif key == "total_images":
            arrow = "✅" if a >= 3 else "⚠️"
        elif key == "short_ratio":
            arrow = "✅" if abs(a - c) < 20 else "⚠️"
        else:
            arrow = "✅"
        lines.append(f"| {label} | {b}{unit} | {a}{unit} | {c}{unit} | {arrow} |")

    compare("mind_count", "心理旁白")
    compare("god_count", "上帝视角")
    compare("template_count", "AI模板句")
    compare("total_images", "意象出现")
    compare("short_ratio", "短句占比", "%")
    compare("avg_sent_len", "平均句长", "字")

    lines.append("")
    lines.append("### 意象分布")
    lines.append("| 意象 | 精修版 | 扩容版 |")
    lines.append("|------|:------:|:------:|")
    for name in ["糖纸", "虎口伤疤", "豆浆", "铁锈味", "稳定剂"]:
        b = before_metrics["image_counts"].get(name, 0)
        a = after_metrics["image_counts"].get(name, 0)
        lines.append(f"| {name} | {b} | {a} |")

    lines.append(f"\n### 扩容概要")
    lines.append(f"- 模型: {MODEL_CFG['name']} ({MODEL_CFG['model']})")
    lines.append(f"- 分块数: {len(chunks)} | 总耗时: {total_elapsed}s")
    lines.append(f"- 扩容前: {before_words}字 → 扩容后: {after_words}字 ({after_words - before_words:+d})")
    lines.append(f"- 达标: {'✅ ≥3100' if after_words >= 3100 else '⚠️ 未达标'}")

    (REPORT_DIR / "扩容文风校验_第05章.md").write_text("\n".join(lines), encoding="utf-8")

    # 汇总
    print(f"\n{'='*60}")
    print("扩容完成")
    print(f"{'='*60}")
    print(f"模型: {MODEL_CFG['name']}")
    print(f"字数: {before_words} → {after_words} ({after_words - before_words:+d})")
    print(f"达标: {'✅' if after_words >= 3100 else '⚠️ 未达标'}")
    print(f"心理旁白: {before_metrics['mind_count']} → {after_metrics['mind_count']}")
    print(f"意象: {before_metrics['total_images']} → {after_metrics['total_images']}")
    print(f"\n输出: 02_正文/第05章_扩容定稿.md")
    print(f"报告: 03_报告与日志/扩容差异日志_第05章.md")
    print(f"      03_报告与日志/扩容文风校验_第05章.md")


if __name__ == "__main__":
    main()