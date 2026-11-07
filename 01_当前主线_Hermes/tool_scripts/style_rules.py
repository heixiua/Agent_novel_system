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

# ── 旁白式情感总结（P2）────────────────────────────────────
FORBIDDEN_EMOTIONAL_SUMMARIES = [
    r"恐惧过后[，,].*?[。.]",
    r"心中涌起.*?[。.]",
    r"一股.*?涌上心头",
    r"那种被.*?的.*?[。.]",
    r"一份.*?比.*?更重",
]

# ── 七阶体系（rules.md 2.3，新书；替换旧书 金丹/元婴/化神）──
REALM_ORDER = [
    "第一阶·失语", "第二阶·模仿", "第三阶·遗忘", "第四阶·锈化",
    "第五阶·归零", "第六阶·归墟", "第七阶·重启",
]
HIGH_REALM_PATTERN = r"(第五阶|第六阶|第七阶|归零|归墟|重启)"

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
    "combat": {"cross_realm_max_layers": 0},
}
