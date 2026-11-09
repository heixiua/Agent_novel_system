"""
世界构建对话工坊 v2.1 — Creator + Critic 双Agent对话打磨设定

v2.1 新功能：
  - 跨议题关联：每个议题完成后提取决策到JSON，后续议题自动注入前序设定
  - 上下文窗口：8000 token，保留最后3轮完整对话 + 摘要
  - API降级重试：超时自动重试（最多3次，指数退避）
  - 实时终端显示 + 文件保存

用法：
    py tool_scripts/worldbuilding_workshop.py                          # 全部6个议题 + 跨议题关联
    py tool_scripts/worldbuilding_workshop.py --no-cross               # 禁用跨议题关联
    py tool_scripts/worldbuilding_workshop.py --topics worldview       # 只运行指定议题
    py tool_scripts/worldbuilding_workshop.py --rounds 5               # 最大5轮对话
    py tool_scripts/worldbuilding_workshop.py --topic "自定义议题"     # 单议题快速模式

产出：
    settings_store.json          — 结构化JSON（跨议题记忆）
    *_dialogue.md                — 每个议题的完整对话
    *_complete_settings.md       — 最终整合设定文档
    *_raw_dialogue.md            — 所有议题的原始对话日志

依赖：
    - codex_api_call.py — 统一API调用（含模型降级链）
    - codex_api_config.yaml — 模型配置
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc   # 2026-11：输出跟随当前书
API_CALL_SCRIPT = PROJECT_ROOT / "tool_scripts" / "codex_api_call.py"
PYTHON_EXE = sys.executable

# 终端颜色
C = {
    "creator": "\033[1;36m",   # 青色加粗
    "critic": "\033[1;35m",    # 紫色加粗
    "system": "\033[1;33m",    # 黄色加粗
    "reset": "\033[0m",
    "divider": "\033[1;34m",   # 蓝色
    "pass": "\033[1;32m",      # 绿色
    "fail": "\033[1;31m",      # 红色
}

# ---- 加载对标锚点文档（2026-11-09 去硬编码）----
# 锚点按当前书的 benchmark 选：对标龙族才加载龙族拆解，其余用通用锚点。
# 不再把《龙族》锚点无条件塞给所有新书（武侠/都市会被带偏）。
ANCHOR_DOC_PATH = PROJECT_ROOT / "codex_config" / "00_对标锚点_龙族风格.md"
GENERAL_ANCHOR = ("## 通用创作锚点\n"
                  "1. 群像：主要配角各有独立动机与成长弧线，不是主角的附庸\n"
                  "2. 代价：获得力量/优势必须付出具体、不可逆的代价\n"
                  "3. 情感靠场景+细节+留白，不靠形容词堆砌\n"
                  "4. 每卷有独立主题，剧情连续但情感独立\n"
                  "5. 人物有专属微动作与说话方式，前后一致\n")

def _load_anchor() -> str:
    try:
        import book_context as bc
        meta = json.loads(bc.meta_path().read_text(encoding="utf-8")) if bc.meta_path().exists() else {}
        bench = str(meta.get("benchmark", "") or "")
        if "龙族" in bench and ANCHOR_DOC_PATH.exists():
            return ANCHOR_DOC_PATH.read_text(encoding="utf-8")
    except Exception:
        pass
    return GENERAL_ANCHOR

ANCHOR_DOC = _load_anchor()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("workshop")


# ---- 默认议题清单 ----
DEFAULT_AGENDA = [
    {
        "id": "worldview",
        "title": "世界观底层规则",
        "prompt": """请提出一个完整的修仙世界观，要求：
1. 修炼体系：从凡人到最高境界的完整路径，每个境界的突破条件和代价
2. 势力格局：至少5个主要势力，各有独立的目标、行事风格和内部矛盾
3. 地理设定：至少5个主要地域，各有特色
4. 核心冲突：这个世界面临的根本问题是什么
5. 世界观规则：这个世界的底层法则
6. 禁止事项：什么元素绝对不能出现

注意：这是一个修仙世界，不需要用物理学解释。关注的是叙事逻辑和人物动机的自洽性。""",
    },
    {
        "id": "protagonist",
        "title": "主角完整人设",
        "prompt": """请提出主角的完整人设，要求：
1. 基本信息：年龄、外貌、出身背景
2. 性格系统：核心性格特质、优缺点、性格成长弧线
3. 行为习惯：说话方式、专属微动作、情绪表达方式、决策模式
4. 核心动机：主驱动、当前压迫、长期目标
5. 能力成长曲线：从凡人到最高境界，每个境界解锁的能力、金手指的代价和限制
6. 人际关系网：与各重要配角的关系演变
7. 禁止事项：主角绝对不会做的事""",
    },
    {
        "id": "supporting",
        "title": "配角群像体系",
        "prompt": """请提出所有重要配角的完整人设。要求至少6个以上有独立人格的配角，每人包括：
1. 身份、修为、隐藏目的（如有）
2. 性格、说话特点、标志动作（专属微动作和语气，不能所有人说话一个味）
3. 与主角关系演变（从初识到结局的完整弧线）
4. 该配角的独立故事线（不是主角的附庸，有自己的动机和目标）
5. 在剧情中的关键作用
6. 每个配角必须回答：为什么需要这个角色？删掉会影响什么？

群像重点：
- 每个配角必须有独立的成长弧线
- 配角之间也有互动关系（不全是围绕主角转）
- 至少有一个悲剧角色（为大局牺牲/被命运碾压）
- 至少有一个角色与主角立场相反但值得尊重""",
    },
    {
        "id": "volume1_plot",
        "title": "第一卷剧情大纲",
        "prompt": """请提出第一卷（约10-15章）的剧情大纲，要求：
1. 卷主题：用一句话概括本卷主题（如龙族第一卷"火之晨曦"）
2. 情感基调：本卷的整体情感基调（压抑/热血/悲伤/希望）
3. 每章核心事件和冲突分层
4. 标注每章的爽点类型和痛点设计
5. 本卷高潮设计和结尾钩子（让读者想看第二卷）
6. 节奏规划：紧张→松弛→紧张的交替节奏

注意：只规划第一卷，不要规划全书。后续卷的规划留给后续对话工坊。""",
    },
    {
        "id": "artifacts",
        "title": "核心道具与金手指设定",
        "prompt": """请提出核心道具的完整设定，要求：
1. 主要道具：完整能力、触发条件、解锁规则、使用代价
2. 道具之间的关联和互动规则
3. 获取方式、时机、需要付出的代价
4. 道具在剧情中的关键作用
5. 禁止事项：道具不能做的事""",
    },
    {
        "id": "foreshadowing",
        "title": "第一卷伏笔规划",
        "prompt": """请提出第一卷的伏笔规划，要求：
1. 本卷内回收的短期伏笔（3-5个）
2. 跨卷回收的中期伏笔（3-5个，不要求在本卷回收）
3. 每个伏笔标注：埋入章节、计划回收章节、伏笔类型
4. 伏笔安全规则：同一章最多3个新伏笔""",
    },
]


# ---- 上下文窗口管理 ----
class DialogueContext:
    """管理对话历史，自动处理上下文窗口溢出"""

    def __init__(self, max_history_tokens: int = 8000):
        self.turns: list[dict] = []
        self.max_tokens = max_history_tokens
        self._summary = ""  # 旧轮次的摘要

    def add_turn(self, agent: str, content: str):
        """添加一轮对话"""
        tokens = self._estimate_tokens(content)
        self.turns.append({"agent": agent, "content": content, "tokens": tokens})
        self._maybe_compress()

    def _estimate_tokens(self, text: str) -> int:
        """粗略估算token数（中文约1.5字/token）"""
        return len(text) // 2

    def _maybe_compress(self):
        """如果总token超过限制，压缩最旧的轮次"""
        total = sum(t["tokens"] for t in self.turns)
        while total > self.max_tokens and len(self.turns) > 3:
            # 保留最后3轮，压缩更早的
            oldest = self.turns.pop(0)
            # 摘要保留更多细节（前500字 + 关键结论）
            self._summary += (
                f"[摘要] {oldest['agent']}第{len(self._summary.split(chr(10)))+1}轮: "
                f"{oldest['content'][:500]}...\n"
            )
            total = sum(t["tokens"] for t in self.turns)
            if len(self._summary) > 2000:
                self._summary = self._summary[-2000:]

    def get_context(self) -> str:
        """获取当前对话上下文（用于注入prompt）"""
        parts = []
        if self._summary:
            parts.append(f"## 对话历史摘要\n{self._summary}\n[注意：以下是最近几轮的完整对话]")
        for t in self.turns:
            label = "Creator" if t["agent"] == "creator" else "Critic"
            parts.append(f"## {label}\n{t['content']}")
        return "\n\n".join(parts)

    def get_last_response(self) -> str:
        """获取最后一轮的回复"""
        if self.turns:
            return self.turns[-1]["content"]
        return ""


# ---- API调用 ----
def call_agent_raw(agent: str, prompt: str, max_tokens: int = 6000, temperature: float = 0.7) -> Optional[str]:
    """调用指定Agent（单次，无重试）"""
    cmd = [
        PYTHON_EXE,
        str(API_CALL_SCRIPT),
        "--agent", agent,
        "--prompt", prompt,
        "--max-tokens", str(max_tokens),
        "--temperature", str(temperature),
        "--json",
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            cwd=str(PROJECT_ROOT), timeout=2400,
        )
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        content = data.get("content", "")
        return content.strip() if content else None
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


def call_agent_with_retry(
    agent: str, prompt: str, max_tokens: int = 3000,
    max_retries: int = 3, base_delay: float = 3.0,
    temperature: float = 0.7,
) -> Optional[str]:
    """带重试和降级逻辑的Agent调用"""
    last_error = None

    for attempt in range(1, max_retries + 1):
        result = call_agent_raw(agent, prompt, max_tokens, temperature)
        if result:
            return result

        if attempt < max_retries:
            delay = base_delay * (3 ** (attempt - 1))  # 3s, 9s, 27s
            print(f"  {C['fail']}⚠ 第{attempt}次调用超时，{delay:.0f}秒后重试...{C['reset']}")
            time.sleep(delay)
        last_error = f"第{attempt}次调用失败"

    print(f"  {C['fail']}✗ {agent} 调用失败（{max_retries}次重试后仍失败）{C['reset']}")
    return None


# ---- 跨议题记忆存储 ----
class SettingsStore:
    """JSON结构化存储，议题间传递设定"""

    def __init__(self, file_path: Path = None):
        # 2026-11：输出到当前书的 01_大纲与规划（不再用全局 worldbuilding_output）
        self.file_path = file_path or bc.outline_dir() / "settings_store.json"
        self.data: dict = {}  # {"worldview": {...}, "protagonist": {...}, ...}

    def load(self):
        """从文件加载已有设定"""
        if self.file_path.exists():
            self.data = json.loads(self.file_path.read_text(encoding="utf-8"))
            print(f"  {C['system']}📂 已加载 {len(self.data)} 个议题的设定记忆{C['reset']}")

    def save(self):
        """保存到文件"""
        self.file_path.parent.mkdir(exist_ok=True)
        self.file_path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def extract_and_store(self, topic_id: str, dialogue_text: str):
        """从对话中提取最终决策，存入JSON"""
        print(f"  {C['system']}📝 正在提取 [{topic_id}] 的最终决策...{C['reset']}")

        prompt = (
            "请从以下对话中提取该议题的最终确定设定，输出纯JSON格式（不要markdown代码块）：\n\n"
            "要求：\n"
            "1. 只提取最终确定的结论，不要中间的争论过程\n"
            "2. 每个设定字段的值必须是具体内容（不是\"待定\"或\"未确定\"）\n"
            "3. 如果某个设定在对话中未最终确定，不要包含该字段\n"
            "4. 输出格式：{\"key1\": \"value1\", \"key2\": [\"item1\", \"item2\"], ...}\n\n"
            "对话内容：\n"
            + dialogue_text[-5000:]
        )

        result = call_agent_with_retry("creator", prompt, max_tokens=6000)
        if result:
            try:
                # 清理可能的markdown代码块
                cleaned = result.strip()
                if cleaned.startswith("```"):
                    cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                extracted = json.loads(cleaned)
                self.data[topic_id] = extracted
                self.save()
                print(f"  {C['pass']}✅ [{topic_id}] 设定已存入记忆 ({len(extracted)}个字段){C['reset']}")
            except json.JSONDecodeError:
                print(f"  {C['fail']}⚠ [{topic_id}] JSON解析失败，保存原始文本{C['reset']}")
                self.data[topic_id] = {"_raw": result[:2000]}
                self.save()

    def get_context(self, exclude_topic: str = None) -> str:
        """生成前序议题的设定摘要（排除当前议题）"""
        if not self.data:
            return ""

        parts = []
        for tid, settings in self.data.items():
            if tid == exclude_topic:
                continue
            summary = json.dumps(settings, ensure_ascii=False, indent=2)
            # 截断过长的条目
            if len(summary) > 1500:
                summary = summary[:1500] + "\n... (截断)"
            parts.append(f"### 已确定设定：{tid}\n{summary}")

        if not parts:
            return ""

        header = (
            "🔴 以下设定已在之前的议题中确定，本次讨论必须保持一致，不得与之冲突：\n\n"
        )
        return header + "\n\n".join(parts)


# ---- 对话引擎 ----
def print_agent_header(agent: str, round_num: int, total_rounds: int = 0):
    """打印Agent对话头"""
    color = C["creator"] if agent == "creator" else C["critic"]
    icon = "🏗️" if agent == "creator" else "🔍"
    total_str = f"/{total_rounds}" if total_rounds else ""
    print(f"\n{color}{'─'*70}{C['reset']}")
    print(f"{color}{icon} {agent.upper()} — 第{round_num}轮{total_str}{C['reset']}")
    print(f"{color}{'─'*70}{C['reset']}")


def print_agent_response(content: str, max_display: int = 2000):
    """打印Agent回复（截断过长内容）"""
    if len(content) <= max_display:
        print(content)
    else:
        print(content[:max_display])
        print(f"\n{C['system']}... (剩余{len(content) - max_display}字符，完整内容见输出文件){C['reset']}")


def run_topic_dialogue(topic: dict, max_rounds: int = 3, output_dir: Path = None,
                       settings_context: str = "") -> tuple[str, bool]:
    """
    对单个议题进行Creator+Critic对话。
    返回 (完整对话日志, 是否通过Critic审计)
    """
    topic_id = topic["id"]
    topic_title = topic["title"]
    initial_prompt = topic["prompt"]

    print(f"\n{C['divider']}{'='*70}{C['reset']}")
    print(f"{C['system']}📋 议题: {topic_title}  (ID: {topic_id}){C['reset']}")
    if settings_context:
        print(f"{C['system']}📎 已注入 {len(settings_context)} 字符的前序议题设定{C['reset']}")
    print(f"{C['divider']}{'='*70}{C['reset']}")

    # 初始化上下文
    ctx = DialogueContext(max_history_tokens=8000)
    dialogue_log = []
    passed = False

    # ---- 第一轮：Creator提出方案 ----
    print_agent_header("creator", 1)
    print(f"{C['system']}⏳ Creator 正在生成方案...{C['reset']}")

    creator_prompt_init = (
        "你是一位长篇小说世界观构建师。题材与文风以当前书的设定为准。\n\n"
        "## 创作锚点（参考框架）：\n\n"
        + ANCHOR_DOC + "\n\n"
        "---\n\n"
        "## 当前议题：\n\n"
        + initial_prompt + "\n\n"
        "输出要求：\n"
        "1. 结构化、具体、不要模糊表述。每个设定必须回答「为什么」\n"
        "2. 设定内部自洽；不要混用与本书题材不符的其他类型套路\n"
        "3. 请关注叙事逻辑和人物动机的自洽性\n"
        "4. 只规划第一卷，不规划全书。每卷有独立主题，类似龙族的卷结构\n"
        "5. 必须有群像体系（至少6个重要配角，每个有独立成长弧线）\n"
        "6. 必须有悲剧角色（至少1个，不是工具人，有自己的命运）\n"
        "7. 修炼代价必须是情感层面的、不可逆的、有叙事重量的"
    )
    if settings_context:
        creator_prompt_init = settings_context + "\n\n---\n\n" + creator_prompt_init

    creator_response = call_agent_with_retry("creator", creator_prompt_init, max_tokens=6000, temperature=0.9)

    if not creator_response:
        print(f"{C['fail']}✗ Creator 无响应，议题跳过{C['reset']}")
        return "", False

    print_agent_response(creator_response)
    ctx.add_turn("creator", creator_response)
    dialogue_log.append(f"## Creator (第1轮)\n\n{creator_response}")

    # ---- 后续轮次：Critic ⇄ Creator ----
    for round_num in range(1, max_rounds + 1):
        # Critic 审计
        print_agent_header("critic", round_num, max_rounds)
        print(f"{C['system']}⏳ Critic 正在审计...{C['reset']}")

        history_context = ctx.get_context()
        critic_prompt = (
            "以下是世界构建师提出的设定方案，请逐条审计：\n\n"
            + history_context + "\n\n"
            "请逐条审计以上方案。要求：\n"
            "1. 只指出真正的逻辑矛盾（如人设前后不一致、事件因果断裂），不要纠缠于「物理学解释是否准确」——这是一个修仙世界，不是物理学论文\n"
            "2. 如果某个设定在修仙框架内是自洽的，即使不符合现实物理学，也应该通过\n"
            "3. 每个问题必须具体，指向原文。如果找不到真正的逻辑问题，请说：「我没有更多问题了」\n"
            "4. 禁止使用以下审计角度：质能方程、热力学定律、流体力学公式、相对论效应——这些不适用于修仙世界\n\n"
            "## 对标龙族品质审计（额外检查）：\n"
            "5. 检查是否有群像体系（至少6个重要配角，每个有独立成长弧线）\n"
            "6. 检查是否有悲剧角色（不是工具人，有自己的命运）\n"
            "7. 检查修炼代价是否是情感层面的（不是「失去痛觉」这种生理代价，而是「失去记忆/共情/人性」这种情感代价）\n"
            "8. 检查是否只规划了第一卷（不规划全书，每卷独立主题）\n"
            "9. 检查是否有「系统」、「数据化」、「数值化」等破坏沉浸感的元素\n"
            "10. 检查是否所有角色说话一个味（缺乏专属微动作和语气）"
        )

        critic_response = call_agent_with_retry("critic", critic_prompt, max_tokens=4000, temperature=0.3)

        if not critic_response:
            print(f"{C['fail']}✗ Critic 无响应{C['reset']}")
            break

        print_agent_response(critic_response)
        ctx.add_turn("critic", critic_response)
        dialogue_log.append(f"\n## Critic (第{round_num}轮)\n\n{critic_response}")

        # 检查是否通过
        if "我没有更多问题" in critic_response or "没有更多问题了" in critic_response:
            print(f"\n{C['pass']}✅ Critic 通过！议题 [{topic_title}] 审计完成{C['reset']}")
            passed = True
            break

        # Creator 修正
        print_agent_header("creator", round_num + 1)
        print(f"{C['system']}⏳ Creator 正在修正方案...{C['reset']}")

        history_context = ctx.get_context()
        creator_prompt = (
            "以下是审计员对你方案的质疑，请逐条回应并修正：\n\n"
            + history_context + "\n\n"
            "请修正方案中的问题，输出修正后的完整方案。"
            "对于每条质疑，要么修正，要么解释为什么不需要修正。"
        )

        creator_response = call_agent_with_retry("creator", creator_prompt, max_tokens=6000, temperature=0.9)

        if not creator_response:
            print(f"{C['fail']}✗ Creator 无响应{C['reset']}")
            break

        print_agent_response(creator_response)
        ctx.add_turn("creator", creator_response)
        dialogue_log.append(f"\n## Creator (第{round_num + 1}轮)\n\n{creator_response}")

    # 保存
    if output_dir and dialogue_log:
        final_output = f"# {topic_title}\n\n" + "\n\n".join(dialogue_log)
        topic_file = output_dir / f"{topic_id}_dialogue.md"
        topic_file.write_text(final_output, encoding="utf-8")
        print(f"\n{C['system']}💾 已保存: {topic_file}{C['reset']}")

    return "\n\n".join(dialogue_log) if dialogue_log else "", passed


def merge_final_document(all_topics: list[str]) -> str:
    """直接拼接各议题的最终Creator回复，按章节结构输出"""
    print(f"\n{C['divider']}{'='*70}{C['reset']}")
    print(f"{C['system']}📝 汇总所有议题，生成结构化设定文档...{C['reset']}")
    print(f"{C['divider']}{'='*70}{C['reset']}")

    # 议题ID到章节标题的映射
    chapter_map = {
        "worldview": "# 世界观",
        "protagonist": "# 主角设定",
        "supporting": "# 配角群像体系",
        "artifacts": "# 道具设定",
        "volume1_plot": "# 第一卷剧情大纲",
        "foreshadowing": "# 第一卷伏笔规划",
    }

    # 从每个议题的对话中提取最后一轮Creator的回复（跳过中间争论）
    chapters = []
    for i, topic_text in enumerate(all_topics):
        parts = topic_text.split("## Creator")
        if len(parts) >= 2:
            final_creator = parts[-1].strip()
            # 去掉轮次标记 "(第N轮)"
            if final_creator.startswith("("):
                final_creator = final_creator.split(")\n", 1)[-1] if ")\n" in final_creator else final_creator
        else:
            final_creator = topic_text[:3000]

        # 截断到3000字
        if len(final_creator) > 3000:
            final_creator = final_creator[:3000] + "\n\n... (内容截断)"

        # 尝试根据topic_id匹配章节标题，回退到通用编号
        chapter_title = None
        for tid, title in chapter_map.items():
            if tid in topic_text[:200]:
                chapter_title = title
                break
        if chapter_title is None:
            chapter_title = f"# 议题{i+1}"

        chapters.append(f"{chapter_title}\n\n{final_creator}")

    # 组装最终文档，添加写作约束章节
    constraints = """# 写作约束

以下约束在所有议题中已达成共识，必须严格遵守：

1. 不使用物理学（质能方程、热力学、流体力学、相对论等）解释修仙设定
2. 灵气是超自然力量，不需要科学解释
3. 关注叙事逻辑和人物动机的自洽性，而非物理合理性
4. 设定之间不得有逻辑矛盾

# 群像塑造要求

1. 每个重要配角必须有独立的成长弧线，不是主角的附庸
2. 配角之间也有互动关系，不能所有关系都围绕主角
3. 至少有一个悲剧角色（为大局牺牲/被命运碾压）
4. 至少有一个角色与主角立场相反但值得尊重
5. 每个配角有专属微动作和语气，不能所有人说话一个味

# 情感节奏要求

1. 不只有爽点，还有痛点设计（牺牲、失去、错过、代价）
2. 每卷有独立的情感主题
3. 节奏必须有张有弛，不能连续高强度冲突
4. 结尾必须留钩子，但钩子不一定是"更大的危机"，可以是"更深的谜团"

# 对话工坊规划

1. 本设定仅适用于第一卷
2. 第一卷完成后，需要重新运行对话工坊规划第二卷
3. 后续卷的设定可以基于第一卷的追踪数据调整方向
"""

    final_doc = "\n\n---\n\n".join(chapters) + "\n\n---\n\n" + constraints

    return final_doc


# ---- 主程序 ----
def main():
    parser = argparse.ArgumentParser(description="世界构建对话工坊 v2.0")
    parser.add_argument("--agenda", "-a", type=str, help="自定义议题文件路径（JSON格式）")
    parser.add_argument("--rounds", "-r", type=int, default=3, help="每个议题最大对话轮数 (默认3)")
    parser.add_argument("--topics", "-t", type=str, help="只运行指定议题ID（逗号分隔，如: worldview,protagonist）")
    parser.add_argument("--topic", type=str, help="单议题快速模式：直接输入议题描述")
    parser.add_argument("--output", "-o", type=str, help="输出目录")
    parser.add_argument("--no-cross", action="store_true", help="禁用跨议题关联")
    args = parser.parse_args()

    # 加载议题
    if args.topic:
        agenda = [{"id": "custom", "title": "自定义议题", "prompt": args.topic}]
    elif args.agenda:
        agenda = json.loads(Path(args.agenda).read_text(encoding="utf-8"))
    else:
        agenda = DEFAULT_AGENDA

    if args.topics:
        topic_ids = set(args.topics.split(","))
        agenda = [t for t in agenda if t["id"] in topic_ids]

    # 输出目录
    # 2026-11：输出到当前书目录，每本书一份
    output_dir = Path(args.output) if args.output else bc.outline_dir()
    output_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    print(f"\n{C['divider']}╔{'═'*68}╗{C['reset']}")
    print(f"{C['divider']}║{C['reset']}  {C['system']}世界构建对话工坊 v2.0{C['reset']}")
    print(f"{C['divider']}║{C['reset']}  议题: {len(agenda)}个 | 最大轮数: {args.rounds} | 跨议题: {not args.no_cross}")
    print(f"{C['divider']}╚{'═'*68}╝{C['reset']}")

    # 初始化跨议题记忆
    store = SettingsStore(output_dir / "settings_store.json")
    if not args.no_cross:
        store.load()

    # 逐议题对话
    all_outputs = []
    passed_count = 0
    t_start = time.time()

    for i, topic in enumerate(agenda, 1):
        print(f"\n{C['system']}▶ 进度: {i}/{len(agenda)}{C['reset']}")

        # 获取前序议题的设定上下文
        settings_context = ""
        if not args.no_cross and i > 1:
            settings_context = store.get_context(exclude_topic=topic["id"])

        result, passed = run_topic_dialogue(
            topic, max_rounds=args.rounds,
            output_dir=output_dir,
            settings_context=settings_context,
        )

        if result:
            all_outputs.append(result)
            if passed:
                passed_count += 1

            # 提取最终决策，存入跨议题记忆
            if not args.no_cross:
                store.extract_and_store(topic["id"], result)

        # 议题间休息
        if i < len(agenda):
            print(f"\n{C['system']}⏸ 休息5秒...{C['reset']}")
            time.sleep(5)

    # 汇总
    if all_outputs:
        final_doc = merge_final_document(all_outputs)

        final_file = output_dir / f"{timestamp}_complete_settings.md"
        final_file.write_text(final_doc, encoding="utf-8")

        raw_file = output_dir / f"{timestamp}_raw_dialogue.md"
        raw_file.write_text("\n\n---\n\n".join(all_outputs), encoding="utf-8")

        print(f"\n{C['system']}💾 完整设定文档: {final_file}{C['reset']}")
        print(f"{C['system']}💾 原始对话日志: {raw_file}{C['reset']}")
        print(f"{C['system']}💾 结构化记忆: {store.file_path}{C['reset']}")

    elapsed = time.time() - t_start
    print(f"\n{C['divider']}╔{'═'*68}╗{C['reset']}")
    print(f"{C['divider']}║{C['reset']}  {C['pass']}对话工坊完成！{C['reset']}")
    print(f"{C['divider']}║{C['reset']}  通过审计: {passed_count}/{len(agenda)} | 耗时: {elapsed:.0f}秒")
    print(f"{C['divider']}╚{'═'*68}╝{C['reset']}")


if __name__ == "__main__":
    main()