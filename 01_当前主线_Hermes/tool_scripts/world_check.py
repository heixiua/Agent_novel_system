#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
world_check.py — 世界观合规检查工具（代码级，不依赖LLM）

从 novel_agents/pipeline.py 提取检查方法，封装为独立CLI脚本。
检查维度：性别一致性、世界观黑名单、情感总结、世界观合规、修为追踪、短句堆叠、叙事质量。

规则来源: novel_agents/rules.yaml

用法:
    python world_check.py --file "02_正文/第05章.md"     # 检查指定章节
    python world_check.py --all                           # 检查所有章节
    python world_check.py --chapter 5                     # 按章节号检查
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from datetime import datetime

# —— 项目根目录 ——
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("world_check")

# 2026-11 修复：Windows 控制台默认 GBK，输出 emoji 直接 UnicodeEncodeError 崩溃，
# 本工具在 Windows 上从未完整跑通过。强制 stdout/stderr 用 UTF-8。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def load_rules() -> dict:
    """加载规则配置。

    2026-11 修复：原实现只认 02_旧版_novel_agents/novel_agents/rules.yaml
    （旧书遗留路径，目录已删），缺文件/缺 pyyaml 时返回 {}，导致黑名单、
    模板句、情感总结检查全部静默失效——喂「僵尸从手机里爬出来」报 0 问题。
    现在缺省回落到 style_rules.DEFAULT_RULES（纯 Python，零依赖，与
    .trae/rules.md 同源）；若 rules.yaml 存在且 pyyaml 可用，则在其上合并覆盖。
    """
    try:
        from style_rules import DEFAULT_RULES
    except ImportError:
        import json as _json
        DEFAULT_RULES = {}
        logger.error("style_rules.py 缺失，检查将退化，请恢复该文件")

    rules_path = PROJECT_ROOT / "02_旧版_novel_agents" / "novel_agents" / "rules.yaml"
    legacy_path = PROJECT_ROOT / "01_当前主线_Hermes" / "codex_config" / "rules.yaml"
    for candidate in (legacy_path, rules_path):
        if not candidate.exists():
            continue
        try:
            import yaml
            with open(candidate, "r", encoding="utf-8") as f:
                override = yaml.safe_load(f) or {}
            merged = {k: {**DEFAULT_RULES.get(k, {}), **v} if isinstance(v, dict) else v
                      for k, v in override.items()}
            logger.info("规则加载: %s（覆盖默认规则）", candidate.name)
            return {**DEFAULT_RULES, **merged}
        except ImportError:
            logger.warning("pyyaml 未安装，忽略 %s，使用内置默认规则", candidate.name)
        except Exception as e:
            logger.error("加载 %s 失败: %s，使用内置默认规则", candidate.name, e)
    return dict(DEFAULT_RULES)


def load_female_character_names() -> list:
    """加载所有已知女性角色名。"""
    names = {"赵婶", "母亲", "娘", "娘亲", "沈婉秋", "柳疏影", "苏小荷", "苏百草",
             "白璃", "敖璃", "药灵儿", "沈七娘", "阿依", "苏婉", "刘婶", "小翠", "苏青"}

    bible_path = PROJECT_ROOT / "共享_核心设定" / "00_核心设定" / "01_人物档案.md"
    if bible_path.exists():
        bible = bible_path.read_text(encoding="utf-8")
        for m in re.finditer(r'###\s*(.+?)\n.*?(?:性别|身份).*?女', bible, re.DOTALL):
            names.add(m.group(1).strip())

    side_path = PROJECT_ROOT / "共享_核心设定" / "00_核心设定" / "95_临时角色登记.md"
    if side_path.exists():
        sidefile = side_path.read_text(encoding="utf-8")
        for line in sidefile.split("\n"):
            cols = [c.strip() for c in line.split("|") if c.strip()]
            if len(cols) >= 2 and cols[1] == "女":
                names.add(cols[0])

    return list(names)


# ============================================================
# 检查方法（从 pipeline.py 提取）
# ============================================================

def check_gender_consistency(content: str, rules: dict) -> list[dict]:
    """
    检查主角性别代词一致性（林渊→"他"而非"她"）。
    规则来源: rules.yaml → characters.protagonist_pronouns
    """
    issues = []
    char_rules = rules.get("characters", {})
    protagonist = "林渊"
    correct_pronoun = char_rules.get("protagonist_pronouns", {}).get("subject", "他")

    female_chars = load_female_character_names()

    paragraphs = content.split("\n\n")
    for para_idx, para in enumerate(paragraphs):
        if protagonist not in para:
            continue

        sentences = re.split(r'[。！？\n]', para)
        for s in sentences:
            if protagonist in s and "她" in s:
                she_pos = s.index("她")
                female_before = any(fn in s[:she_pos] for fn in female_chars)
                female_in_sentence = any(
                    re.search(r'\b' + re.escape(fn) + r'\b', s) for fn in female_chars
                )
                if not female_before and not female_in_sentence:
                    # 检查该"她"是否实际指代女性角色（而非沈清辞）
                    # 启发式判断：如果句子中有"裙摆"、"执事服"、"头巾"等女性特征词
                    # 或前文有女性角色名，则该"她"很可能指女性角色 → 降级为P2警告
                    female_indicators = ["裙", "执事服", "头巾", "绣花", "簪", "钗", "帕", "篮", "面", "碗"]
                    has_female_clue = any(ind in s for ind in female_indicators)
                    # 检查段落中是否有女性角色名
                    has_female_in_para = any(fn in para for fn in female_chars)
                    
                    severity = "P2" if (has_female_clue or has_female_in_para) else "P1"
                    note = "（可能为女性角色，建议人工确认）" if severity == "P2" else ""
                    
                    fixed_s = s.replace("她", correct_pronoun)
                    issues.append({
                        "type": "gender_consistency",
                        "severity": severity,
                        "problem": f"林渊与'她'混用{note}",
                        "context": s.strip()[:60],
                        "fix": fixed_s.strip()[:60],
                        "auto_fix": severity == "P1",
                    })

        if "沈师妹" in para:
            issues.append({
                "type": "gender_consistency",
                "severity": "P1",
                "problem": "林渊+沈师妹（应为沈师弟）",
                "context": para.strip()[:60],
                "fix": para.replace("沈师妹", "沈师弟").strip()[:60],
                "auto_fix": True,
            })

        if "沈师姊" in para:
            issues.append({
                "type": "gender_consistency",
                "severity": "P1",
                "problem": "林渊+沈师姊（应为沈师兄）",
                "context": para.strip()[:60],
                "fix": para.replace("沈师姊", "沈师兄").strip()[:60],
                "auto_fix": True,
            })

    return issues


def check_forbidden_terms(content: str, rules: dict) -> list[dict]:
    """
    检查世界观黑名单（僵尸/鬼魂/幽灵/系统/手机等）。
    规则来源: rules.yaml → worldview.forbidden_terms + worldview.modern_forbidden
    """
    issues = []
    worldview_rules = rules.get("worldview", {})
    forbidden = worldview_rules.get("forbidden_terms", [])
    modern_forbidden = worldview_rules.get("modern_forbidden", [])

    all_forbidden = forbidden + modern_forbidden

    for term in all_forbidden:
        if term in content:
            positions = []
            idx = content.find(term)
            while idx != -1:
                start = max(0, idx - 20)
                end = min(len(content), idx + len(term) + 20)
                positions.append(content[start:end].replace('\n', ' '))
                idx = content.find(term, idx + 1)

            count = len(positions)
            category = "worldview_forbidden" if term in forbidden else "modern_forbidden"
            issues.append({
                "type": "forbidden_term",
                "severity": "P0" if term in forbidden else "P1",
                "category": category,
                "problem": f"禁止术语「{term}」出现{count}次",
                "term": term,
                "count": count,
                "contexts": positions[:3],
            })

    return issues


def check_emotional_summaries(content: str, rules: dict) -> list[dict]:
    """
    检查旁白式情感总结（"恐惧过后，是……"等）。
    规则来源: rules.yaml → style.forbidden_emotional_summaries
    """
    issues = []
    style_rules = rules.get("style", {})
    patterns = style_rules.get("forbidden_emotional_summaries", [])

    if not patterns:
        patterns = [
            r'恐惧过后[，,].*?[。.]',
            r'心中涌起.*?[。.]',
            r'一股.*?涌上心头',
            r'那种被.*?的.*?[。.]',
            r'一份.*?比.*?更重',
        ]

    for pattern in patterns:
        matches = re.findall(pattern, content)
        for m in matches:
            issues.append({
                "type": "emotional_summary",
                "severity": "P2",
                "problem": f"旁白式情感总结",
                "pattern": pattern,
                "match": m[:50],
            })

    return issues


def check_worldview_compliance(content: str, rules: dict) -> list[dict]:
    """
    检查世界观合规（灵根/灵力/修仙术语）。
    规则来源: rules.yaml → worldview
    """
    issues = []

    # 检查现代词替换
    term_replacements = rules.get("worldview", {}).get("term_replacements", {})
    for modern, ancient in term_replacements.items():
        if modern in content:
            count = content.count(modern)
            issues.append({
                "type": "modern_term",
                "severity": "P2",
                "problem": f"现代用语「{modern}」出现{count}次，建议替换为「{ancient}」",
                "term": modern,
                "suggestion": ancient,
                "count": count,
            })

    # 检查禁用模板词
    forbidden_patterns = rules.get("style", {}).get("forbidden_patterns", [])
    for fp in forbidden_patterns:
        if fp in content:
            count = content.count(fp)
            issues.append({
                "type": "forbidden_pattern",
                "severity": "P2",
                "problem": f"禁用模板词「{fp}」出现{count}次",
                "term": fp,
                "count": count,
            })

    return issues


def check_cultivation_tracking(content: str, chapter_num: int, rules: dict) -> list[dict]:
    """
    检查修为追踪（每章必须有修为标注）。
    规则来源: rules.yaml → combat
    """
    issues = []

    cultivation_patterns = [
        r'(第一阶|第二阶|第三阶|第四阶|第五阶|第六阶|第七阶)',
        r'(失语|模仿|遗忘|锈化|归零|归墟|重启)',
    ]

    # 主角所在段落
    protagonist = "林渊"
    paragraphs = content.split("\n\n")
    has_explicit = False
    for para in paragraphs:
        if protagonist in para:
            for pattern in cultivation_patterns:
                if re.search(pattern, para):
                    has_explicit = True
                    break
            if has_explicit:
                break

    if not has_explicit:
        # 全文扫描
        for pattern in cultivation_patterns:
            if re.search(pattern, content):
                has_explicit = True
                break

    if not has_explicit:
        # 检查是否处于未修炼阶段（未觉醒神骨）
        not_cultivating = [
            r'未修炼', r'凡人', r'杂役', r'丹田.*空', r'未觉醒',
            r'尚未.*神骨', r'还未.*共鸣', r'神骨.*未激活',
        ]
        is_not_cultivating = any(re.search(p, content) for p in not_cultivating)

        if is_not_cultivating:
            # 主角尚未开始修炼，降级为P2提示
            issues.append({
                "type": "cultivation_missing",
                "severity": "P2",
                "problem": f"第{chapter_num}章主角尚未开始修炼（无修为标注属正常）",
                "chapter": chapter_num,
            })
        else:
            issues.append({
                "type": "cultivation_missing",
                "severity": "P0",
                "problem": f"第{chapter_num}章未标注主角修为",
                "chapter": chapter_num,
            })

    # 战力预警：跨境界交互
    # 2026-11 修复：原 regex 用旧书境界（金丹/元婴/化神），新书永不调用；
    # 换成七阶体系的高阶（第五阶起）。
    combat_rules = rules.get("combat", {})
    high_level = re.findall(
        r'(第五阶|第六阶|第七阶|归零|归墟|重启).*?(林渊|他|主角)',
        content
    )
    if high_level:
        cross_max = combat_rules.get("cross_realm_max_layers", 0)
        if cross_max == 0:
            issues.append({
                "type": "combat_warning",
                "severity": "P0",
                "problem": f"第{chapter_num}章涉及高阶修炼者与主角交互，规则要求不可越大境界对战",
                "chapter": chapter_num,
            })

    return issues


def check_short_lines(content: str) -> list[dict]:
    """发现并报告短句堆叠。"""
    issues = []
    lines = content.split("\n")
    short_count = 0
    short_examples = []

    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("*"):
            continue
        has_quote = any(q in s for q in ['"', '"', "'", "“", "”"])
        cn = sum(1 for c in s if '\u4e00' <= c <= '\u9fff')
        if cn <= 15 and not has_quote and cn > 0:
            short_count += 1
            if len(short_examples) < 5:
                short_examples.append(s[:40])

    if short_count > 0:
        issues.append({
            "type": "short_lines",
            "severity": "P2",
            "problem": f"检测到{short_count}处短句堆叠（≤15汉字且非对话）",
            "count": short_count,
            "examples": short_examples,
        })

    return issues


def check_narrative_quality(content: str, chapter_num: int) -> list[dict]:
    """
    叙事质量检查（非硬错误，评估"好不好看"）。

    检查维度：
    1. AI模板句检测 (P1)
    2. 节奏平坦检测 (P2)
    3. 感官锚点密度检测 (P2)
    4. 人物区分度检测 (P2)
    5. 开篇钩子检测 (P1)
    """
    issues = []

    # ================================================================
    # 1. AI模板句检测 (P1)
    # ================================================================
    ai_template_phrases = [
        "心中五味杂陈", "心中一震", "心中涌起", "面色惨白如纸", "面色苍白", "脸色一僵",
        "嘴角勾起一抹弧度", "嘴角微扬", "眼中闪过一丝异色", "眸光幽深", "眸光一凝",
        "冥冥之中", "仿佛从未存在", "一切才刚刚开始",
        "一股", "涌上心头", "那种被",
    ]
    # 需要完整匹配的短语（精确匹配）
    exact_phrases = [
        "心中五味杂陈", "心中一震", "心中涌起", "面色惨白如纸", "面色苍白", "脸色一僵",
        "嘴角勾起一抹弧度", "嘴角微扬", "眼中闪过一丝异色", "眸光幽深", "眸光一凝",
        "冥冥之中", "仿佛从未存在", "一切才刚刚开始",
    ]
    # 需要组合匹配的模式（"一股XX涌上心头"、"那种被XX的感觉"、"非X乃Y"）
    combo_patterns = [
        (r'一股.{0,10}涌上心头', "一股XX涌上心头"),
        (r'那种被.{0,10}的.{0,5}', "那种被XX的感觉"),
        (r'非.{1,5}乃.{1,5}', "非X乃Y"),
    ]

    for phrase in exact_phrases:
        if phrase in content:
            count = content.count(phrase)
            issues.append({
                "type": "ai_template",
                "severity": "P1",
                "problem": f"AI模板句「{phrase}」出现{count}次",
                "phrase": phrase,
                "count": count,
            })

    for pattern, label in combo_patterns:
        matches = re.findall(pattern, content)
        if matches:
            issues.append({
                "type": "ai_template",
                "severity": "P1",
                "problem": f"AI模板句式「{label}」出现{len(matches)}次",
                "phrase": label,
                "count": len(matches),
                "examples": [m[:30] for m in matches[:3]],
            })

    # ================================================================
    # 2. 节奏平坦检测 (P2)
    # ================================================================
    paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
    if len(paragraphs) >= 5:
        para_lengths = []
        for p in paragraphs:
            # 跳过标题行
            clean = re.sub(r'^#+\s*', '', p)
            para_lengths.append(len(clean))

        if para_lengths:
            mid_range = [l for l in para_lengths if 100 <= l <= 150]
            has_short = any(l < 30 for l in para_lengths)
            has_long = any(l > 200 for l in para_lengths)
            mid_ratio = len(mid_range) / len(para_lengths)

            if mid_ratio >= 0.8 and not has_short and not has_long:
                issues.append({
                    "type": "rhythm_flat",
                    "severity": "P2",
                    "problem": f"节奏平坦：{len(mid_range)}/{len(para_lengths)}个段落集中在100-150字，缺少短句和长句变化",
                    "mid_range_count": len(mid_range),
                    "total_paragraphs": len(para_lengths),
                    "mid_ratio": round(mid_ratio, 2),
                })

    # ================================================================
    # 3. 感官锚点密度检测 (P2)
    # ================================================================
    tactile_words = ["烫", "冷", "麻", "痛", "湿", "刺", "沉", "压", "酸", "痒", "涩", "滑", "粗糙", "光滑"]
    auditory_words = ["嗡", "砰", "嗤", "咔", "沙沙", "叮", "哗", "轰", "嘶", "啸"]
    olfactory_words = ["腥", "臭", "香", "焦", "腐", "甜腻", "酸腐"]

    tactile_count = sum(content.count(w) for w in tactile_words)
    auditory_count = sum(content.count(w) for w in auditory_words)
    olfactory_count = sum(content.count(w) for w in olfactory_words)
    total_sensory = tactile_count + auditory_count + olfactory_count

    if total_sensory < 5:
        issues.append({
            "type": "sensory_low",
            "severity": "P2",
            "problem": f"感官描写不足：触觉{tactile_count}次、听觉{auditory_count}次、嗅觉{olfactory_count}次（总计{total_sensory}<5）",
            "tactile": tactile_count,
            "auditory": auditory_count,
            "olfactory": olfactory_count,
            "total": total_sensory,
        })

    # ================================================================
    # 4. 人物区分度检测 (P2)
    # ================================================================
    # 统计引号对话段落
    quote_pattern = re.compile(r'[""''"「」『』]')
    dialogue_paragraphs = []
    for p in paragraphs:
        if quote_pattern.search(p):
            dialogue_paragraphs.append(p)

    if len(dialogue_paragraphs) >= 3:
        # 统计对话段落中是否有伴随动作描写
        # 规则：对话前后20字内是否有非对话的动作描述
        no_action_count = 0
        for dp in dialogue_paragraphs:
            # 去除对话引号内的内容，看剩余部分是否够长（有动作描写）
            stripped = re.sub(r'[""''"「」『』][^""''"「」『』]*[""''"「」『』]', '', dp)
            stripped = stripped.strip()
            # 如果去除对话后剩余文本不足10字，认为没有伴随动作
            if len(stripped) < 10:
                no_action_count += 1

        no_action_ratio = no_action_count / len(dialogue_paragraphs)
        if no_action_ratio > 0.5:
            issues.append({
                "type": "character_blur",
                "severity": "P2",
                "problem": f"人物区分度不足：{no_action_count}/{len(dialogue_paragraphs)}个对话段落无伴随动作描写（{round(no_action_ratio*100)}%）",
                "no_action_count": no_action_count,
                "total_dialogue": len(dialogue_paragraphs),
                "no_action_ratio": round(no_action_ratio, 2),
            })

    # ================================================================
    # 5. 开篇钩子检测 (P1)
    # ================================================================
    opening = content[:300]
    # 检查感官切入（触觉/听觉/嗅觉词）
    all_sensory_opening = tactile_words + auditory_words + olfactory_words
    has_sensory_open = any(w in opening for w in all_sensory_opening)

    # 检查解释性词汇
    explanatory_words = ["是", "位于", "曾经", "传说"]
    explanatory_count = sum(opening.count(w) for w in explanatory_words)

    # 如果前300字是纯背景介绍/上帝视角旁白（解释性词汇>3且无感官切入）
    if explanatory_count > 3 and not has_sensory_open:
        issues.append({
            "type": "opening_hook_weak",
            "severity": "P1",
            "problem": f"开篇钩子不足：前300字为旁白式开篇（解释性词汇{explanatory_count}次，无感官切入）",
            "explanatory_count": explanatory_count,
            "has_sensory_open": has_sensory_open,
        })

    return issues


# ============================================================
# 主检查流程
# ============================================================

def check_file(file_path: str, chapter_num: int = 0) -> dict:
    """对单个文件执行全部检查。"""
    full_path = Path(file_path)
    if not full_path.is_absolute():
        full_path = PROJECT_ROOT / file_path

    if not full_path.exists():
        return {
            "passed": False,
            "file": str(full_path),
            "error": f"文件不存在: {full_path}",
            "issues": [],
            "fixes": [],
        }

    content = full_path.read_text(encoding="utf-8")
    rules = load_rules()

    all_issues = []
    all_fixes = []

    print(f"🔍 检查文件: {full_path.name}")

    # 1. 性别一致性
    print("  [1/7] 性别一致性检查...")
    gender_issues = check_gender_consistency(content, rules)
    all_issues.extend(gender_issues)
    for issue in gender_issues:
        if issue.get("auto_fix"):
            all_fixes.append(issue["fix"])

    # 2. 世界观黑名单
    print("  [2/7] 世界观黑名单检查...")
    forbidden_issues = check_forbidden_terms(content, rules)
    all_issues.extend(forbidden_issues)

    # 3. 情感总结检测
    print("  [3/7] 旁白式情感总结检测...")
    emotion_issues = check_emotional_summaries(content, rules)
    all_issues.extend(emotion_issues)

    # 4. 世界观合规
    print("  [4/7] 世界观合规检查...")
    worldview_issues = check_worldview_compliance(content, rules)
    all_issues.extend(worldview_issues)

    # 5. 修为追踪
    print("  [5/7] 修为追踪检查...")
    cultivation_issues = check_cultivation_tracking(content, chapter_num, rules)
    all_issues.extend(cultivation_issues)

    # 6. 短句堆叠
    print("  [6/7] 短句堆叠检测...")
    short_issues = check_short_lines(content)
    all_issues.extend(short_issues)

    # 7. 叙事质量
    print("  [7/7] 叙事质量检查...")
    narrative_issues = check_narrative_quality(content, chapter_num)
    all_issues.extend(narrative_issues)

    # 8. AI 连接词密度（rules.md 3.2；此前没有任何代码检查这些词）
    try:
        from style_rules import AI_CONNECTORS, AI_CONNECTORS_PER_KILO
        cn_chars = len(re.findall(r"[\u4e00-\u9fff]", content))
        kilo = max(cn_chars / 1000, 0.1)
        over = []
        for w in AI_CONNECTORS:
            c = content.count(w)
            if c / kilo > AI_CONNECTORS_PER_KILO:
                over.append(f"{w}×{c}({c/kilo:.1f}/千字)")
        if over:
            all_issues.append({
                "type": "ai_connector",
                "severity": "P2",
                "problem": f"AI连接词超密度阈值({AI_CONNECTORS_PER_KILO}/千字): "
                           + "、".join(over),
            })
            print(f"    ⚠️ AI连接词: {'、'.join(over)}")
    except ImportError:
        logger.warning("style_rules.py 缺失，跳过 AI 连接词检查")

    # 叙事质量专项警告
    narrative_p1 = [i for i in narrative_issues if i.get("severity") == "P1"]
    narrative_p2 = [i for i in narrative_issues if i.get("severity") == "P2"]
    narrative_p1_count = len(narrative_p1)
    # 检查P2三个维度是否全部触发
    narrative_p2_types = {i.get("type") for i in narrative_p2}
    rhythm_triggered = "rhythm_flat" in narrative_p2_types
    sensory_triggered = "sensory_low" in narrative_p2_types
    character_triggered = "character_blur" in narrative_p2_types
    all_p2_triggered = rhythm_triggered and sensory_triggered and character_triggered

    if narrative_p1_count > 5:
        print(f"  ⚠️ 叙事质量严重警告：AI模板句出现{narrative_p1_count}次，建议大幅修改")
    if all_p2_triggered:
        print(f"  ⚠️ 叙事质量警告：节奏/感官/人物区分度三项全部触发，建议优化")

    # 判定是否通过
    p0_issues = [i for i in all_issues if i.get("severity") == "P0"]
    passed = len(p0_issues) == 0

    result = {
        "passed": passed,
        "file": str(full_path),
        "chapter": chapter_num,
        "total_issues": len(all_issues),
        "p0_count": len(p0_issues),
        "p1_count": len([i for i in all_issues if i.get("severity") == "P1"]),
        "p2_count": len([i for i in all_issues if i.get("severity") == "P2"]),
        "issues": all_issues,
        "fixes": all_fixes,
        "checked_at": datetime.now().isoformat(),
    }

    status = "✅ 通过" if passed else "❌ 不通过"
    print(f"  结果: {status} (P0:{len(p0_issues)} P1:{result['p1_count']} P2:{result['p2_count']})")

    return result


def check_all_chapters() -> list[dict]:
    """检查所有章节。"""
    chapters_dir = PROJECT_ROOT / "书库" / "九曲锈河" / "02_正文"
    if not chapters_dir.is_dir():
        print("❌ 02_正文/ 目录不存在")
        return []

    chapter_files = sorted(
        [f for f in chapters_dir.iterdir() if f.suffix == ".md" and f.stem.startswith("第")],
        key=lambda p: p.stem,
    )

    results = []
    for fpath in chapter_files:
        digits = "".join(c for c in fpath.stem if c.isdigit())
        ch_num = int(digits) if digits else 0
        result = check_file(str(fpath), ch_num)
        results.append(result)

    return results


# ============================================================
# 主入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="世界观合规检查工具 — 代码级检查，不依赖LLM",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python world_check.py --file "02_正文/第05章.md"
  python world_check.py --chapter 5
  python world_check.py --all
  python world_check.py --all --output report.json
        """,
    )
    parser.add_argument(
        "--file", type=str,
        help="要检查的章节文件路径（相对或绝对路径）"
    )
    parser.add_argument(
        "--chapter", type=int,
        help="按章节号检查（自动定位 02_正文/第XX章.md）"
    )
    parser.add_argument(
        "--all", action="store_true",
        help="检查所有章节"
    )
    parser.add_argument(
        "--output", type=str,
        help="将JSON报告输出到文件"
    )
    parser.add_argument(
        "--compact", action="store_true",
        help="紧凑输出（只显示概要）"
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  世界观合规检查工具 (代码级)")
    print("=" * 60)

    if args.all:
        results = check_all_chapters()
        if not results:
            print("❌ 无章节可检查")
            sys.exit(1)

        # 汇总
        total_issues = sum(r["total_issues"] for r in results)
        total_p0 = sum(r["p0_count"] for r in results)
        all_passed = all(r["passed"] for r in results)

        print("\n" + "=" * 60)
        print("  检查汇总")
        print("=" * 60)
        print(f"  检查章节数: {len(results)}")
        print(f"  总问题数: {total_issues}")
        print(f"  P0阻塞: {total_p0}")
        print(f"  整体通过: {'✅ 是' if all_passed else '❌ 否'}")

        if not args.compact:
            for r in results:
                status = "✅" if r["passed"] else "❌"
                print(f"  {status} 第{r.get('chapter', '?')}章: {r['total_issues']}个问题")

        output = {
            "passed": all_passed,
            "total_chapters": len(results),
            "total_issues": total_issues,
            "p0_count": total_p0,
            "results": results if not args.compact else [
                {"chapter": r["chapter"], "passed": r["passed"], "total_issues": r["total_issues"]}
                for r in results
            ],
        }
    else:
        if args.file:
            file_path = args.file
            # 从文件名推章号（第05章.md / 第05章_最终定稿.md），失败才退回 0
            m = re.search(r"第(\d{1,3})章", Path(args.file).name)
            ch_num = int(m.group(1)) if m else 0
        elif args.chapter:
            file_path = f"书库/九曲锈河/02_正文/第{args.chapter:02d}章.md"
            ch_num = args.chapter
        else:
            print("❌ 请指定 --file、--chapter 或 --all")
            sys.exit(1)

        result = check_file(file_path, ch_num)
        output = result

    # 输出 JSON
    if args.output:
        output_path = Path(args.output)
        if not output_path.is_absolute():
            output_path = PROJECT_ROOT / args.output
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(output, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n📄 报告已保存: {output_path}")
    else:
        print("\n" + "=" * 60)
        print("  JSON 报告")
        print("=" * 60)
        print(json.dumps(output, ensure_ascii=False, indent=2))

    print("\n✅ 检查完成")


if __name__ == "__main__":
    main()