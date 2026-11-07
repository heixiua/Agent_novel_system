"""
角色对话追踪与知识边界系统 — 解决 P0 级对话幻觉问题

核心功能：
  1. 场景级追踪：将章节按分隔符切为场景，识别每个场景中在场的角色
  2. 从已写章节中提取所有对话事件（谁对谁说了什么，在什么场景，谁在场）
  3. 生成新章节时，输出角色知识边界约束，防止信息泄露

P0 错误场景：
  - 第21章：沈清辞对苏小荷说"归字玉佩有阴寒之力"（场景：断魂崖，在场：沈清辞、苏小荷）
  - 第22章：血鹰宗弟子厉锋说"听说沈清辞的玉佩有阴寒之力"
  → 厉锋当时在断魂崖外的密林，根本不在场！这是信息泄露。

用法：
    py dialogue_tracker.py                    # 扫描所有章节，提取对话事件
    py dialogue_tracker.py --chapter 22       # 只扫描指定章节
    py dialogue_tracker.py --knowledge 23     # 输出第23章各角色知识边界
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from typing import List, Dict, Optional, Set, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
CHAPTERS_DIR = bc.chapters_dir()

# 完整角色名列表（按长度降序，避免短名匹配到长名子串）
CHARACTER_NAMES = sorted([
    "沈清辞", "苏小荷", "柳疏影", "赵清雪", "赵无极", "陈玄", "白无痕",
    "林婉儿", "慕容雪", "楚天", "墨渊", "楚星河", "李长丰", "周某",
    "苍玄老祖", "国师", "赵婶", "太子", "六皇子", "赵六", "厉锋",
    "王胖子", "钱扒皮", "苏青", "李青衣", "白泽", "林月", "老林",
    "黑煞教", "天机阁", "血鹰宗",
], key=len, reverse=True)

LOCATIONS = [
    "青牛镇", "青云门", "青云宗", "杂役院", "断魂崖", "藏经阁", "演武场",
    "炼丹房", "外门", "内门", "核心区", "万妖山脉", "苍玄城", "京城",
    "禁地", "闭关室", "天剑峰", "魔渊", "幽暗森林", "归墟", "幽暗密林",
    "杂役营", "茅屋", "后山", "执法堂", "断魂崖外",
]

# 场景分隔符
SCENE_SEPARATORS = re.compile(r'\n\*{3,}\n|\n-{3,}\n|\n#{2,}\s')


# ---------------------------------------------------------------------------
# 场景检测
# ---------------------------------------------------------------------------
def detect_scenes(text: str) -> List[Dict]:
    """
    将章节文本按分隔符切分为场景列表。
    每个场景包含：{start_line, end_line, text, characters, location}
    """
    # 按分隔符切分
    raw_scenes = SCENE_SEPARATORS.split(text)
    scenes = []
    line_offset = 0

    for scene_text in raw_scenes:
        scene_text = scene_text.strip()
        if not scene_text or len(scene_text) < 50:
            line_offset += scene_text.count('\n') + 2
            continue

        # 检测场景中的角色
        chars_in_scene = _find_characters_in_text(scene_text)

        # 检测场景地点
        location = None
        for loc in LOCATIONS:
            if loc in scene_text:
                location = loc
                break

        scenes.append({
            "text": scene_text,
            "characters": chars_in_scene,
            "location": location,
        })
        line_offset += scene_text.count('\n') + 2

    return scenes


def _find_characters_in_text(text: str) -> List[str]:
    """在文本中查找所有出现的角色名（按长度降序匹配，避免子串误匹配）"""
    found = []
    for char in CHARACTER_NAMES:
        if char in text:
            found.append(char)
    return found


# ---------------------------------------------------------------------------
# 对话提取
# ---------------------------------------------------------------------------
class DialogueExtractor:
    """从章节文本中提取对话事件（场景级）"""

    SPEAK_VERBS = r'(?:说|道|问道|低声道|冷笑道|怒道|喝道|叹道|轻声道|冷冷道|笑道|淡淡道|厉声道|沉声道|冷声道|柔声道|哼道|喝道|厉声|低声|轻声|冷声|柔声|怒喝|叹道|自语|喊道|叫道|吼道|嘀咕|开口|出声|询问|回答|答道|回应|质问|反问|追问|嘱咐|叮嘱|吩咐|传音|密语)'

    # 1. 说话人在前：xxx说："..." / xxx道："..."
    PAT_SPEAKER_FIRST = re.compile(
        rf'([^，。！？、；：\n]{{1,10}}){SPEAK_VERBS}\s*[：:]\s*[\u201c\u2018\"](.+?)[\u201d\u2019\"]'
    )

    # 2. 说话人在后："..."，xxx说 / "..."，xxx道
    PAT_SPEAKER_AFTER = re.compile(
        rf'[\u201c\u2018\"](.+?)[\u201d\u2019\"]\s*[,，]?\s*([^，。！？、；：\n]{{1,10}}){SPEAK_VERBS}'
    )

    # 3. 引号内对话 + 上下文中的说话人
    PAT_QUOTED_CONTENT = re.compile(r'[\u201c\u2018\"]([^\u201d\u2019\"]+?)[\u201d\u2019\"]')

    def __init__(self):
        self.events: List[Dict] = []

    def extract_from_chapter(self, chapter_num: int, text: str) -> List[Dict]:
        """从单章提取对话事件（场景级）"""
        events = []
        scenes = detect_scenes(text)

        for scene_idx, scene in enumerate(scenes):
            scene_text = scene["text"]
            scene_chars = scene["characters"]
            location = scene["location"]
            paragraphs = scene_text.split("\n\n")

            for para_idx, para in enumerate(paragraphs):
                para = para.strip()
                if not para or len(para) < 10:
                    continue

                # 模式1: 说话人在前
                for match in self.PAT_SPEAKER_FIRST.finditer(para):
                    speaker_raw = match.group(1)
                    dialogue = match.group(2).strip()
                    speaker = self._resolve_speaker(speaker_raw)
                    if not speaker or len(dialogue) < 3 or len(dialogue) > 300:
                        continue
                    # 听众 = 场景中在场的其他角色
                    listeners = [c for c in scene_chars if c != speaker]
                    events.append(self._make_event(chapter_num, speaker, listeners, dialogue, location, scene_idx, para_idx))

                # 模式2: 说话人在后
                for match in self.PAT_SPEAKER_AFTER.finditer(para):
                    dialogue = match.group(1).strip()
                    speaker_raw = match.group(2)
                    speaker = self._resolve_speaker(speaker_raw)
                    if not speaker or len(dialogue) < 3 or len(dialogue) > 300:
                        continue
                    listeners = [c for c in scene_chars if c != speaker]
                    events.append(self._make_event(chapter_num, speaker, listeners, dialogue, location, scene_idx, para_idx))

                # 模式3: 引号内容 + 段内搜索说话人
                # 检查这个段落是否已被模式1或2处理过
                already_processed = any(
                    e.get("scene_idx") == scene_idx and e.get("paragraph_idx") == para_idx
                    for e in events[-5:]  # 只检查最近5个
                )
                if not already_processed:
                    for match in self.PAT_QUOTED_CONTENT.finditer(para):
                        dialogue = match.group(1).strip()
                        if len(dialogue) < 3 or len(dialogue) > 200:
                            continue
                        speaker = self._find_speaker_in_context(para, match.start())
                        if speaker:
                            listeners = [c for c in scene_chars if c != speaker]
                            events.append(self._make_event(chapter_num, speaker, listeners, dialogue, location, scene_idx, para_idx))

        self.events.extend(events)
        return events

    def _resolve_speaker(self, raw: str) -> Optional[str]:
        """从原始匹配中解析出角色名（按长度降序匹配）"""
        for char in CHARACTER_NAMES:
            if char in raw:
                return char
        return None

    def _find_speaker_in_context(self, para: str, quote_pos: int) -> Optional[str]:
        """在引号前后50字内找说话人"""
        context = para[max(0, quote_pos - 50):min(len(para), quote_pos + 50)]
        for char in CHARACTER_NAMES:
            if char in context:
                return char
        return None

    def _make_event(self, chapter, speaker, listeners, dialogue, location, scene_idx, para_idx):
        return {
            "chapter": chapter,
            "speaker": speaker,
            "listeners": listeners,
            "location": location,
            "content": dialogue,
            "topics": self._extract_topics(dialogue),
            "scene_idx": scene_idx,
            "paragraph_idx": para_idx,
        }

    def _extract_topics(self, dialogue: str) -> List[str]:
        """从对话内容中提取关键话题"""
        topics = []
        topic_keywords = {
            "玉佩": ["归字玉佩", "玉佩", "传家宝", "寒气", "阴寒"],
            "修为": ["炼气", "筑基", "金丹", "元婴", "修为", "灵力", "突破"],
            "丹药": ["丹药", "筑基丹", "凝气丹", "培元丹", "破境丹"],
            "宗门": ["青云门", "青云宗", "宗门", "外门", "内门"],
            "黑煞": ["黑煞教", "黑煞", "渗透", "内鬼", "间谍"],
            "功法": ["苍玄诀", "剑法", "功法", "心法", "口诀"],
            "秘境": ["秘境", "断魂崖", "试炼", "七叶还魂草"],
            "归墟": ["归墟", "母亲", "失踪", "国师"],
            "皇室": ["太子", "六皇子", "夺嫡", "京城", "朝堂"],
            "血鹰": ["血鹰宗", "血鹰", "厉锋"],
            "记忆": ["记忆", "忘记", "遗忘", "篡改"],
        }
        for category, keywords in topic_keywords.items():
            for kw in keywords:
                if kw in dialogue:
                    topics.append(category)
                    break
        return topics[:5]

    def to_neo4j(self):
        """将对话事件存入 Neo4j"""
        try:
            from neo4j import GraphDatabase
            driver = GraphDatabase.driver(
                "bolt://mirofish-neo4j:7687",
                auth=("neo4j", "MiroFish123")
            )
            with driver.session() as session:
                try:
                    session.run("CREATE CONSTRAINT dialogue_id IF NOT EXISTS FOR (d:DialogueEvent) REQUIRE d.id IS UNIQUE")
                except Exception:
                    pass
                session.run("MATCH (d:DialogueEvent) DETACH DELETE d")
                for i, event in enumerate(self.events):
                    d_id = f"dialogue_{event['chapter']:02d}_{i:03d}"
                    session.run("""
                        CREATE (d:DialogueEvent {
                            id: $id, chapter: $chapter, speaker: $speaker,
                            content: $content, location: $location, topics: $topics
                        })
                    """, {
                        "id": d_id, "chapter": event["chapter"],
                        "speaker": event["speaker"], "content": event["content"][:500],
                        "location": event.get("location", "未知"),
                        "topics": event.get("topics", []),
                    })
                    session.run("""
                        MATCH (d:DialogueEvent {id: $id})
                        MERGE (sp:Character {name: $speaker})
                        MERGE (sp)-[:SPOKE_IN]->(d)
                    """, {"id": d_id, "speaker": event["speaker"]})
                    for listener in event.get("listeners", []):
                        session.run("""
                            MATCH (d:DialogueEvent {id: $id})
                            MERGE (li:Character {name: $listener})
                            MERGE (li)-[:HEARD]->(d)
                        """, {"id": d_id, "listener": listener})
                    session.run("""
                        MATCH (d:DialogueEvent {id: $id})
                        MATCH (c:Chapter {number: $ch})
                        MERGE (c)-[:CONTAINS_DIALOGUE]->(d)
                    """, {"id": d_id, "ch": event["chapter"]})
                print(f"已存入 Neo4j：{len(self.events)} 个对话事件")
            driver.close()
            return True
        except Exception as e:
            print(f"Neo4j 存储失败: {e}")
            return False

    def to_json(self) -> str:
        return json.dumps(self.events, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 角色知识边界分析 — 对话级精度
# ---------------------------------------------------------------------------
class KnowledgeBoundary:
    """
    分析每个角色知道什么、不知道什么。

    核心逻辑：
    - 说话人和在场听众 = 知道对话内容
    - 不在场的人 = 绝对不能知道（P0红线）
    - 不在同一场景 = 不可能偷听到
    """

    def __init__(self, events: List[Dict]):
        self.events = events
        self._build_index()

    def _build_index(self):
        """构建角色知识索引（对话级精度）"""
        # 角色→已知对话列表
        self.char_knowledge: Dict[str, List[Dict]] = defaultdict(list)
        # 角色→绝对不能知道的对话列表（含具体内容）
        self.char_forbidden: Dict[str, List[Dict]] = defaultdict(list)
        # 对话ID→在场角色集合
        self.dialogue_present: Dict[int, Set[str]] = {}

        for i, event in enumerate(self.events):
            speaker = event["speaker"]
            listeners = event.get("listeners", [])
            content = event["content"]
            chapter = event["chapter"]
            location = event.get("location", "未知")
            topics = event.get("topics", [])

            # 在场者集合
            present = set([speaker] + listeners)
            self.dialogue_present[i] = present

            # 说话人知道
            knowledge = {
                "content": content,
                "topics": topics,
                "chapter": chapter,
                "location": location,
                "source": f"自己说的（第{chapter}章，{location}）",
            }
            self.char_knowledge[speaker].append(knowledge)

            # 听众也知道
            for listener in listeners:
                knowledge = {
                    "content": content,
                    "topics": topics,
                    "chapter": chapter,
                    "location": location,
                    "source": f"听{speaker}说的（第{chapter}章，{location}）",
                }
                self.char_knowledge[listener].append(knowledge)

            # 不在场的人 → 绝对不能知道（对话级精度）
            for char in CHARACTER_NAMES:
                if char not in present:
                    # 生成具体禁令描述
                    content_short = content[:60] + ("..." if len(content) > 60 else "")
                    forbid_desc = (
                        f"第{chapter}章，{speaker}在{location}对{'、'.join(listeners) if listeners else '自己'}说："
                        f"「{content_short}」"
                        f"（{char}不在场，绝不可能知道此对话内容）"
                    )
                    self.char_forbidden[char].append({
                        "chapter": chapter,
                        "speaker": speaker,
                        "listeners": listeners,
                        "location": location,
                        "content": content,
                        "content_short": content_short,
                        "forbidden_character": char,
                        "reason": f"{char}不在场",
                    })

    def get_character_knowledge(self, char_name: str) -> Dict:
        """获取指定角色的知识边界"""
        known = self.char_knowledge.get(char_name, [])
        forbidden = self.char_forbidden.get(char_name, [])
        return {
            "known": known,
            "known_topics": list(set(t for k in known for t in k.get("topics", []))),
            "forbidden_dialogues": forbidden,
            "forbidden_count": len(forbidden),
            "knowledge_count": len(known),
        }

    def generate_prompt_constraint(self, chapter_num: int,
                                    scene_characters: Optional[List[str]] = None) -> str:
        """
        生成知识边界约束，注入到写作 prompt 中。

        输出格式分两层：
        1. 全局约束：每个角色绝对不能知道的对话（列出具体内容摘要）
        2. 场景约束：如果提供了 scene_characters，只针对当前场景角色
        """
        lines = []
        lines.append(f"\n## 角色知识边界 — P0级约束（严禁信息泄露）")
        lines.append("")
        lines.append("**核心原则：角色只能引用自己亲眼所见、亲耳所闻的信息。**")
        lines.append("**A对B说的私密对话，C不在场，C绝对不能知道。违者即为P0级错误，整章作废。**")
        lines.append("")

        chars_to_check = scene_characters or [c for c in CHARACTER_NAMES
                                               if c in self.char_knowledge or c in self.char_forbidden]

        # === 第一部分：每个角色已知什么 ===
        lines.append("### 各角色已知信息（可以引用）")
        lines.append("")
        for char in chars_to_check[:12]:
            knowledge = self.char_knowledge.get(char, [])
            if not knowledge:
                continue
            # 最近知道的5条对话
            recent = knowledge[-5:]
            lines.append(f"**{char}** 已知（最近）：")
            for k in recent:
                ctx = k["content"][:50] + ("..." if len(k["content"]) > 50 else "")
                lines.append(f"  - {k['source']}：{ctx}")
            lines.append("")

        # === 第二部分：严禁信息泄露 ===
        lines.append("### 严禁信息泄露 — P0红线（绝对不能知道/提及）")
        lines.append("")
        lines.append("以下列出每个角色绝对不能知道的私密对话。这些对话发生时，该角色不在场，")
        lines.append("因此该角色绝对不能引用、暗示、或表现出知道这些对话的内容。")
        lines.append("")

        for char in chars_to_check[:12]:
            forbidden = self.char_forbidden.get(char, [])
            if not forbidden:
                continue
            # 取最近3条最关键的禁令
            key_forbidden = forbidden[-3:]
            lines.append(f"**{char}** 绝对不能知道：")
            for f in key_forbidden:
                lines.append(f"  - ❌ {f['content_short']}")
                lines.append(f"    （第{f['chapter']}章，{f['speaker']}在{f['location']}说的，{char}不在场）")
            lines.append("")

        # === 第三部分：具体场景示例 ===
        lines.append("### 典型 P0 错误示例（千万不要犯）")
        lines.append("")
        lines.append("```")
        lines.append("错误示例：")
        lines.append("  第21章：沈清辞在断魂崖对苏小荷说「归字玉佩有阴寒之力」")
        lines.append("  第22章：厉锋在密林中说「听说沈清辞的玉佩有阴寒之力」")
        lines.append("  → P0错误！厉锋不在断魂崖，不可能知道沈清辞对苏小荷说了什么。")
        lines.append("")
        lines.append("正确做法：")
        lines.append("  - 厉锋只能知道自己在场时听到/看到的信息")
        lines.append("  - 如果血鹰宗有情报网络，需要明确写出血鹰宗如何获取情报（如眼线、传音符）")
        lines.append("  - 如果没有情报来源，绝对不能写厉锋知道私密对话")
        lines.append("```")
        lines.append("")
        lines.append("**再次强调：如果角色不在对话发生时的场景中，该角色绝对不能知道该对话的内容。**")

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def scan_all_chapters() -> List[Dict]:
    """扫描所有章节，提取对话"""
    extractor = DialogueExtractor()
    chapters = sorted(CHAPTERS_DIR.glob("第*.md"),
                      key=lambda p: int(re.search(r'(\d+)', p.stem).group(1)))

    total = 0
    for ch_path in chapters:
        ch_num = int(re.search(r'(\d+)', ch_path.stem).group(1))
        text = ch_path.read_text(encoding="utf-8")
        events = extractor.extract_from_chapter(ch_num, text)
        total += len(events)
        print(f"  第{ch_num:02d}章：{len(events)} 个对话事件")

    print(f"\n总计: {total} 个对话事件，来自 {len(chapters)} 章")
    return extractor.events


def scan_chapter(chapter_num: int) -> List[Dict]:
    """扫描单章"""
    extractor = DialogueExtractor()
    ch_path = CHAPTERS_DIR / f"第{chapter_num:02d}章.md"
    if ch_path.exists():
        text = ch_path.read_text(encoding="utf-8")
        events = extractor.extract_from_chapter(chapter_num, text)
        print(f"第{chapter_num:02d}章：{len(events)} 个对话事件")
        return events
    else:
        print(f"未找到第{chapter_num:02d}章")
        return []


def load_events_from_neo4j() -> List[Dict]:
    """从 Neo4j 加载已有对话事件"""
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(
            "bolt://mirofish-neo4j:7687",
            auth=("neo4j", "MiroFish123")
        )
        with driver.session() as session:
            result = session.run("""
                MATCH (d:DialogueEvent)
                OPTIONAL MATCH (sp:Character)-[:SPOKE_IN]->(d)
                OPTIONAL MATCH (li:Character)-[:HEARD]->(d)
                RETURN d.chapter AS chapter, d.speaker AS speaker,
                       d.content AS content, d.location AS location,
                       d.topics AS topics,
                       collect(DISTINCT li.name) AS listeners
                ORDER BY d.chapter
            """)
            events = []
            for rec in result:
                events.append({
                    "chapter": rec["chapter"],
                    "speaker": rec["speaker"],
                    "listeners": [l for l in rec["listeners"] if l],
                    "content": rec["content"],
                    "location": rec["location"],
                    "topics": rec["topics"] or [],
                })
            driver.close()
            print(f"从 Neo4j 加载了 {len(events)} 个对话事件")
            return events
    except Exception as e:
        print(f"Neo4j 加载失败: {e}")
        return []


# ============================================================================
# CLI
# ============================================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="角色对话追踪与知识边界系统")
    parser.add_argument("--chapter", type=int, help="扫描指定章节")
    parser.add_argument("--knowledge", type=int, help="输出指定章节前的知识边界")
    parser.add_argument("--save-neo4j", action="store_true", help="存入Neo4j")
    parser.add_argument("--json", action="store_true", help="JSON格式输出")
    parser.add_argument("--scene-chars", type=str, help="逗号分隔的当前场景角色列表")
    args = parser.parse_args()

    if args.knowledge:
        events = load_events_from_neo4j()
        if not events:
            events = scan_all_chapters()

        kb = KnowledgeBoundary(events)
        scene_chars = args.scene_chars.split(",") if args.scene_chars else None
        constraint = kb.generate_prompt_constraint(args.knowledge, scene_characters=scene_chars)
        print(constraint)

    elif args.chapter:
        events = scan_chapter(args.chapter)
        extractor = DialogueExtractor()
        extractor.events = events
        if args.save_neo4j:
            extractor.to_neo4j()
        if args.json:
            print(extractor.to_json())
    else:
        events = scan_all_chapters()
        extractor = DialogueExtractor()
        extractor.events = events
        if args.save_neo4j:
            extractor.to_neo4j()
        if args.json:
            print(extractor.to_json())