"""
文风/世界观规则单一来源（2026-11-07）

背景：以前"写进规则的（.trae/rules.md）≠ 代码执行的（world_check 读
rules.yaml）≠ 打分算分的（style_audit_single 自带清单）"是三套。
rules.yaml 连同 02_旧版_novel_agents/ 目录被删后，world_check 的黑名单、
情感总结、模板句检查**静默全部失效**（喂「僵尸从手机里爬出来」报 0 问题），
且 pyyaml 未安装，补 yaml 也读不了。

本模块用纯 Python dict 承载规则，零第三方依赖：
- world_check.py 以它为默认规则（rules 文件存在且可解析时可覆盖）
- style_audit_single.py 从这里取禁用词做统计列
- .trae/rules.md 是人读版；两者冲突时以本文件为准，并应回改 rules.md

维护约定：新增/删除禁用词只改这里。
"""

# ── 主角一致性 ──────────────────────────────────────────────
CHARACTERS = {
    "protagonist_pronouns": {"subject": "他", "forbidden": ["她"]},
    "known_errors": {"沈师姊": "沈师兄"},
}

# ── 世界观黑名单（rules.md 2.2，超自然违禁部分）─────────────
WORLDVIEW_FORBIDDEN = [
    "僵尸", "鬼魂", "怨灵", "幽灵", "亡灵", "阴魂", "恶鬼", "厉鬼", "鬼怪", "孤魂",
]

# rules.md 2.2 第二行还禁「系统/数据/程序/电脑/手机/枪械/飞船/机器人」，
# 但那是旧书（古风）的约束：《九曲锈河》是都市背景 + 研究所题材，
# 第4-5章定稿里就有「平板/屏幕/数据流」。原样启用会把定稿全部判违规。
# 待用户裁决后移入 WORLDVIEW_FORBIDDEN；现在仅统计不判罚。
MODERN_TERMS_NEED_REVIEW = [
    "系统", "数据", "程序", "电脑", "手机", "枪械", "飞船", "机器人",
]

# ── 禁用模板句黑名单（rules.md 3.3，代码级拦截，P1）─────────
TEMPLATE_BLACKLIST = [
    "心中五味杂陈", "心中一震", "心中涌起", "心中暗想",
    "面色惨白如纸", "面色苍白", "脸色一僵",
    "嘴角勾起一抹弧度", "嘴角微扬",
    "眼中闪过一丝异色", "眸光幽深", "眸光一凝",
    "冥冥之中", "仿佛从未存在",
    "一切才刚刚开始", "一场更大的风暴正在酝酿",
]

# 组合模式（rules.md 3.3「非X乃Y」等）
COMBO_PATTERNS = [
    (r"一股.{0,10}涌上心头", "一股XX涌上心头"),
    (r"那种被.{0,10}的.{0,5}", "那种被XX的感觉"),
    (r"非.{1,5}乃.{1,5}", "非X乃Y"),
]

# ── AI 连接词（rules.md 3.2「禁止AI模板句式」）──────────────
# 定稿实测（第1-5章）：然后×37、突然×3、其余为 0。
# 一次性全量禁用会把定稿全判违规，故先按「每千字阈值」报 P2，不阻塞。
AI_CONNECTORS = ["突然", "然后", "但是", "因此", "她感到", "他意识到"]
AI_CONNECTORS_PER_KILO = 4.0   # 每千字超过此密度报 P2

# ── 标点规范（2026-11 加；用户实读定稿发现「AI 乱用符号」）──────
#
# 实测《九曲锈河》1-5 章（21395 字）：
#   直角引号 「」  146 次 —— 日式轻小说风格，中文网文不用
#   方括号 []       40 次 —— 不该出现在正文
#   星号 ** / ***   10 次 —— Markdown 分隔符漏进正文
#   引号风格        第1-2章「」、第3-4章“”、第5章混用 —— 同一本书三种风格
#
# 参考 awesome-novel-agent 的做法：**不硬禁破折号，而是判定用法**
#   「删掉破折号及两侧内容，意思是否变模糊？不变则删。」
#   保留：磨石声沙沙，磨两下，停一下——他怕磨偏。（后接动机）
#   删除：他——一个干了二十年的老师傅——拿起锤子。（间注式冗余）
#   信号：一段内三处以上破折号 ≈ 间注冗余聚集
# 所以破折号只报密度与密度异常，不逐字禁止。

# 必须替换掉的字符（出现即 P0，可直接自动修）
FORBIDDEN_PUNCT_CHARS = {
    "「": "“",   # 直角引号开
    "」": "”",   # 直角引号闭
    "【": "（",
    "】": "）",
    "～": "，",
    "~": "，",   # 正文里的波浪号基本是误用
}

# 出现即报但需要按上下文判断的（不能盲替换）
SUSPICIOUS_PATTERNS = [
    (r"\*\*\*", "Markdown 分隔符 *** 漏进正文，应改成空行分场"),
    (r"\*\*[^*\n]+\*\*", "Markdown 加粗 ** 漏进正文"),
    (r"(?<!\*)\*[^*\n]{1,20}\*(?!\*)", "Markdown 斜体 * 漏进正文"),
    (r"\[[^\]\n]{0,30}\]", "方括号 [] 不该出现在正文"),
    (r"\.\.\.", "英文三点省略号，中文应为 ……"),
    (r"[!?]{2,}", "连续感叹号/问号堆叠"),
]

# 引号统一：正文对话一律用中文弯双引号
STANDARD_QUOTE_OPEN = "“"
STANDARD_QUOTE_CLOSE = "”"

# 破折号：密度预警（不硬禁）
DASH_PER_KILO_WARN = 2.0      # 每千字超过此值报 P2（定稿实测 3.1，龙族约 1-2）
DASH_PER_PARAGRAPH_WARN = 3   # 单段内三处以上 ≈ 间注冗余聚集


# ── 去 AI 味句式 lint（2026-11-08；学 oh-story 的 story-deslop）──
#
# oh-story 的核心认知：去 AI 味不是「调 prompt 让它少写」，而是**确定性 lint**
# （逐条匹配已知句式模板，给出行号+命中片段+改写方向）。它把 7 类 blocking 句式
# 直接拦截，其他按读感判断。我们第 1-5 章的「打卡式重复」「开头结尾相似」正是
# 意象强制复用 + 每段必带锚点导致的；这里做代码级兜底。
#
# 规则设计：
#   - blocking：出现即判违规（破折号冗余、不是A而是B、否定堆砌）
#   - advisory：按密度报（复读腔、总结腔），不阻塞
# 阈值与 oh-story 对齐；纯正则，零第三方依赖。

import re as _re

AI_SLOP_RULES = [
    # 「不是 A，而是 B」句式 —— AI 最爱用的抽象对比
    {"id": "not-is-comparison", "re": r"不是[^。，]{1,14}?，?而是",
     "severity": "blocking", "max": 0},
    # 否定堆砌：「没有犹豫，没有生涩，」连续否定
    {"id": "negation-parade", "re": r"(?:没有|不再|不会|无从)[^。，]{0,8}[，,]",
     "severity": "blocking", "max": 1, "per": "paragraph"},
    # 破折号冗余：单段内 ≥3 处破折号 ≈ 间注式冗余聚集（与上文 dash 密度互补，
    # 这里针对「单段堆叠」直接 block）
    {"id": "em-dash-redundant", "re": r"—",
     "severity": "blocking", "max": 2, "per": "paragraph"},
    # 「声音不大，却…」类声画对比
    {"id": "voice-contrast", "re": r"(?:声音|语气|话音|语调)[^。]{0,6}?(?:不大|很轻|很低|低)[^。]{0,6}?，?却",
     "severity": "advisory", "max": 0},
    # 复读腔：仿佛/一丝/缓缓/微微/某种/莫名 密度过高
    {"id": "cliche-density", "re": r"(?:仿佛|一丝|缓缓|微微|某种|莫名|莫名地)",
     "severity": "advisory", "max": 3, "per": "kilo"},
]


def detect_ai_slop(text: str) -> list:
    """返回命中列表：[{id, severity, line, snippet}]。

    - per=paragraph 的规则按自然段落统计（line=段落序号，从 1 计）
    - per=kilo 的规则按每千字滑动统计
    - 其余按全文统计
    """
    hits = []
    paragraphs = _re.split(r"\n\s*\n", text)
    for pi, para in enumerate(paragraphs, start=1):
        for rule in AI_SLOP_RULES:
            if rule.get("per") == "paragraph":
                n = len(_re.findall(rule["re"], para))
                if n > rule["max"]:
                    hits.append({
                        "id": rule["id"], "severity": rule["severity"],
                        "line": pi,
                        "snippet": para[:40].replace("\n", " "),
                    })
    # 全文/每千字规则
    for rule in AI_SLOP_RULES:
        if rule.get("per") == "paragraph":
            continue
        if rule.get("per") == "kilo":
            # 每千字检测一次（避免长文被一次性稀释）
            step = 1000
            for start in range(0, max(step, len(text)), step):
                chunk = text[start:start + step]
                n = len(_re.findall(rule["re"], chunk))
                if n > rule["max"]:
                    hits.append({
                        "id": rule["id"], "severity": rule["severity"],
                        "line": -1, "snippet": chunk[:40].replace("\n", " "),
                    })
        else:
            n = len(_re.findall(rule["re"], text))
            if n > rule["max"]:
                hits.append({
                    "id": rule["id"], "severity": rule["severity"],
                    "line": -1, "snippet": text[:40].replace("\n", " "),
                })
    return hits


# ── 句长 / 段落均匀度 + 主语省略（2026-11 加）─────────────────
#
# 参考 awesome-novel-agent/knowledge/anti-ai/anti-ai-writing.md：
#   「AI 在微观层面有稳定的均匀分布倾向」
#   句长均匀：长短句波动小，很少出现 2-3 字超短句
#   段落均匀：缺少极短短段（1-2 句）和极长段（10+ 句）
#   主语补全均匀：AI 几乎每句都补全主语；真人中文大量省略
#
# 阈值不是拍脑袋，是把《九曲锈河》1-5 章（1252 句 / 596 段）实测一遍
# 并与人类网文常见区间对照后定的：
#   句长均值 15.6、标准差 10.8、变异系数 0.70（健康，说明长短句有波动）
#   超短句(≤5字) 18.8%（健康）
#   长句(>40字) 2.7%（偏低，网文常见 5-12% → 报 P2 提示可加长句铺陈）
#   段落变异系数 0.86（健康）
#   极短段(≤20字) 43.3%（偏高，但这是本文「短段推进」的风格选择，只记录）
#   代词开头占叙述句 19.0%（偏高，AI 味最明显的指标）
#
# 为什么用「变异系数」而不是绝对标准差：不同作者的句子平均长度差很多，
# 变异系数是无量纲的，能跨作品比较「节奏起伏够不够」。

# 句长
SENTENCE_VARIATION_MIN = 0.55     # 变异系数低于此值 = 句长方差不足（AI 味）
SENTENCE_ULTRA_SHORT_MIN = 0.10   # 超短句(≤5字)占比低于此值 = 缺短促节奏
SENTENCE_LONG_MIN = 0.04          # 长句(>40字)占比低于此值 = 缺铺陈
SENTENCE_LONG_CHARS = 40
SENTENCE_SHORT_CHARS = 5

# 段落
PARA_VARIATION_MIN = 0.60         # 段落长度变异系数下限
PARA_EXTREME_MISSING_RATIO = 0.08  # 极短段(<=15字)占比低于此值 = 段落太均匀

# 主语省略
PRONOUN_ADJACENT_MAX = 0.15       # 「他/她/它」开头的叙述句占比上限
PRONOUN_RUN_MAX = 3               # 连续几句都以代词开头就算「主语补全成瘾」


# ── 意象打卡检测（2026-11-07；用户实读发现「每章开头结尾高度相似」）──
#
# 实测 1-5 章（去掉 prompt 硬要求之前的产物）：
#   第1章结尾：铁锈、锈、神骨、河     「河底埋着神骨」「尝到铁锈味」
#   第2章结尾：锈、神骨、河、锈河      「河底埋着神骨，地下埋着秘密」
#   第5章结尾：铁锈、锈
#   章节间意象集合 Jaccard 相似度 0.43-0.85（第3章vs第4章=0.85）
#
# 根因不是 AI 自由发挥，是 prompt 里写着「每章至少3个」「强制复用」，
# Writer 交差式打卡。prompt 已修；这里做**代码级兜底**：
#   光靠 prompt 不可靠，必须在成稿后能测出来。
#
# 检查三件事：
#   1. 章首/章尾的意象（位置打卡）
#   2. 单意象单章频次（刷次数）
#   3. 与前几章结尾的重复（连续章尾同款）

# 2026-11-09 去硬编码：意象词表不再写死旧《九曲锈河》专名。
# 真正的书专属意象由 book_context.load_rules() 从「书库/<书>/世界观设定.md」
# 动态重建 rules["imagery"]["words"]；这里留空 = 未指定书时不启用意象打卡检查。
IMAGERY_WORDS = []

# 章首/章尾多少字内算「打卡区」
IMAGERY_EDGE_WINDOW = 120

# 单章单意象次数上限
IMAGERY_MAX_PER_CHAPTER = 4

# 章首/章尾命中几个意象算打卡（≥2 个基本可以确定是刻意安排）
IMAGERY_EDGE_HIT_WARN = 2


# ── 旁白式情感总结（P2）────────────────────────────────────
FORBIDDEN_EMOTIONAL_SUMMARIES = [
    r"恐惧过后[，,].*?[。.]",
    r"心中涌起.*?[。.]",
    r"一股.*?涌上心头",
    r"那种被.*?的.*?[。.]",
    r"一份.*?比.*?更重",
]

# ── 力量体系（2026-11-09 去硬编码）──
# 境界表/高阶模式一律从书层 rules.json 的 realm_order / high_realm_pattern 读取
# （world_check.py 已这么用）。这里留空默认值，不写死任何一本书的专名。
REALM_ORDER = []
HIGH_REALM_PATTERN = ""

# ── world_check.load_rules() 使用的聚合默认规则 ─────────────
DEFAULT_RULES = {
    "characters": CHARACTERS,
    "worldview": {
        "forbidden_terms": WORLDVIEW_FORBIDDEN,
        "modern_forbidden": [],          # 见 MODERN_TERMS_NEED_REVIEW 注释
        "term_replacements": {},
    },
    "style": {
        "forbidden_patterns": TEMPLATE_BLACKLIST,
        "forbidden_emotional_summaries": FORBIDDEN_EMOTIONAL_SUMMARIES,
    },
    "imagery": {
        "words": IMAGERY_WORDS,
        "edge_window": IMAGERY_EDGE_WINDOW,
        "max_per_chapter": IMAGERY_MAX_PER_CHAPTER,
        "edge_hit_warn": IMAGERY_EDGE_HIT_WARN,
    },
    "rhythm": {
        "sentence_variation_min": SENTENCE_VARIATION_MIN,
        "ultra_short_min": SENTENCE_ULTRA_SHORT_MIN,
        "long_min": SENTENCE_LONG_MIN,
        "long_chars": SENTENCE_LONG_CHARS,
        "short_chars": SENTENCE_SHORT_CHARS,
        "para_variation_min": PARA_VARIATION_MIN,
        "para_extreme_missing_ratio": PARA_EXTREME_MISSING_RATIO,
        "pronoun_adjacent_max": PRONOUN_ADJACENT_MAX,
        "pronoun_run_max": PRONOUN_RUN_MAX,
    },
    "punctuation": {
        "forbidden_chars": FORBIDDEN_PUNCT_CHARS,
        "suspicious_patterns": SUSPICIOUS_PATTERNS,
        "quote_open": STANDARD_QUOTE_OPEN,
        "quote_close": STANDARD_QUOTE_CLOSE,
        "dash_per_kilo_warn": DASH_PER_KILO_WARN,
        "dash_per_paragraph_warn": DASH_PER_PARAGRAPH_WARN,
    },
    "combat": {"cross_realm_max_layers": 0},
}
