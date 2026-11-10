"""
Hermes 全流程编排脚本 v3.0 — 一键生成新章节

完整流程：
  1. 生成细纲（基于总纲+世界记忆）
  2. 撰写正文
  3. world_check 代码级质检
  4. 文笔润色（可选）
  5. 记忆库更新 + 归档
  6. 追踪系统更新

用法：
    python tool_scripts/hermes_pipeline.py --chapter 1
    python tool_scripts/hermes_pipeline.py --chapter 1 --skip-polish
    python tool_scripts/hermes_pipeline.py --chapter 1 --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# 导演台排片注入（工坊 v2，2026-11-09）
# ---------------------------------------------------------------------------
def _director_plans(chapter_num: int) -> str:
    """读本章 GM 排片，拼成硬指令段。库/模块不存在时静默返回空串，不影响老流水线。"""
    try:
        import state_events as se
        return se.plans_for_prompt(BOOK_NAME, chapter_num)
    except Exception as e:
        logger.warning(f"  ⚠️ 导演台排片读取失败（不影响生成）: {e}")
        return ""


def _imagery_pool() -> str:
    """本书核心意象名（去硬编码）：从世界观设定动态取；没有就写通用提示。"""
    try:
        import book_profile
        names = book_profile.load_profile(BOOK_NAME).get("imagery", []) or []
        if names:
            return "、".join(names)
    except Exception:
        pass
    return "（本书未登记固定意象，按剧情需要自然描写即可，不用凑意象）"


def _known_chars_in_text(text: str) -> list:
    """从本书追踪库 entities 里取角色名，找出在本章大纲里出现的（排除主角）。

    2026-11-09 去硬编码：以前写死 ("林渊","秦烈",...) 旧书角色名单，
    新书（武侠等）一个都匹配不到 → 配角档案永远喂不进去。
    """
    try:
        import sqlite3
        tp = bc.tracking_db_path(BOOK_NAME)
        if not tp.exists():
            return []
        conn = sqlite3.connect(tp)
        rows = conn.execute(
            "SELECT name FROM entities WHERE kind='character'").fetchall()
        conn.close()
        names = [r[0] for r in rows if r[0]]
        import book_profile
        hero = book_profile.load_profile(BOOK_NAME).get("protagonist", "")
        return [n for n in names if n in text and n != hero][:3]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PYTHON_EXE = sys.executable  # 自动检测当前Python解释器
# 2026-11-08 修：必须是 -X utf8。
# 中文 Windows 子进程的 sys.stdout.encoding 默认是 gbk，
# 而 codex_api_call 用 print(json.dumps(ensure_ascii=False)) 输出中文，
# 交给 GBK stdout 会被转成不可逆的 U+FFFD 替换字符 —— 写盘后全文乱码。
# 之前 PYTHON_ARGS = [] 等于这个保护从来没生效过。
PYTHON_ARGS = ["-X", "utf8"]

# 路径（2026-11 多书化：全部走 book_context，书名不再写死）
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc
# 2026-11-08 修：safe_io 一直没被 import，但细纲保存/归档等多处都在调用它。
# 之前没暴露是因为细纲生成从未成功执行到那次 write_text_atomic
# （要么 max_tokens 太小返回空，要么 provider timeout）。
import safe_io
BOOK_NAME = bc.active_book()
CHAPTERS_DIR = bc.chapters_dir()
OUTLINE_DIR = bc.outline_dir()
ARCHIVE_DIR = bc.archive_dir()
TASK_QUEUE_DIR = PROJECT_ROOT / "task_queue"
TOOL_SCRIPTS_DIR = PROJECT_ROOT / "tool_scripts"
API_CALL_SCRIPT = TOOL_SCRIPTS_DIR / "codex_api_call.py"
WORLD_CHECK_SCRIPT = TOOL_SCRIPTS_DIR / "world_check.py"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("hermes_pipeline")


# ---------------------------------------------------------------------------
# 结构化进度上报（2026-11：给插件画步骤条用）
#
# novel_api 用 subprocess 调本脚本，只能拿到 stdout。原来的 logger 输出是
# 给人看的（带时间戳的 "[1/6] xxx..."），插件要正则去猜很脆。
# 这里额外打一行带 __NOVEL__ 前缀的 JSON，插件直接解析成「第几步/百分比」。
#
# 关键：进度点必须在这里打，不能只靠 novel_api 外面打——因为一次全流程
# 要 5-20 分钟，中间没有心跳，界面上就只有一个卡住的进度条。
# ---------------------------------------------------------------------------
STEP_NAMES = {
    1: "生成细纲",
    2: "撰写正文",
    3: "质检",
    4: "润色",
    5: "归档",
    6: "追踪更新",
}


def emit_step(step: int, percent: int | None = None, message: str = "") -> None:
    """上报「正在第 N/6 步」。"""
    total = len(STEP_NAMES)
    pct = percent if percent is not None else round((step - 1) / total * 100)
    payload = {
        "step": f"{step}/{total}",
        "stepName": STEP_NAMES.get(step, ""),
        "percent": pct,
    }
    if message:
        payload["message"] = message
    # 单独一行、带前缀，插件端按前缀切；普通日志照旧走 logger
    print("__NOVEL__ " + json.dumps(payload, ensure_ascii=False), flush=True)
    logger.info(f"[{step}/{total}] {STEP_NAMES.get(step, '')}")


# ---------------------------------------------------------------------------
# 步骤1: 生成细纲
# ---------------------------------------------------------------------------

def _chapter_params():
    """读本书章节参数（字数/爽点/调性）。模块级，多个 step 共用。"""
    try:
        import book_settings as _bs
        s = _bs.get_settings(BOOK_NAME)
    except Exception:
        s = {"word_min": 3000, "word_max": 4000,
             "payoff_per_chapter": 0, "tone": "tragedy"}
    wmin, wmax = int(s["word_min"]), int(s["word_max"])
    payoff = int(s.get("payoff_per_chapter", 0))
    payoff_line = (
        f"每章至少 {payoff} 个明确爽点（打脸/获得/翻盘/解锁），"
        f"爽点必须落在具体事件上，不能靠旁白概括"
        if payoff > 0 else "本章不要求爽点，按情节自然推进")
    return wmin, wmax, payoff, s.get("tone", "tragedy"), payoff_line


# ── 步骤1: 生成细纲 ──────────────────────────────────────────────
#
# 上下文构建（2026-11-08 大改：从 12120 字砍到 ~3000 字）
# ---------------------------------------------------------------------------

def _worldview_index(zv: str) -> str:
    """只给世界观的标题索引（不塞全文）。让模型知道「有哪些设定存在」，
    需要细节时它会从精简上下文里已给出的部分取。"""
    import re
    lines = [ln for ln in zv.splitlines()
             if re.match(r'^#{2,3} ', ln)]
    return "\n".join(lines[:20]) if lines else "（无世界观文档）"

def _extract_chapter_outline(zonggang_text: str, chapter_num: int) -> str:
    """从总纲中提取指定章节的大纲原文。"""
    import re
    # 匹配 "**第X章：标题**" 格式的大纲条目
    pattern = rf'\*\*第{chapter_num}章[：:].*?\*\*\n(.*?)(?=\n\*\*第\d+章|\Z)'
    match = re.search(pattern, zonggang_text, re.DOTALL)
    if match:
        return match.group(0).strip()
    # 备用：尝试匹配 "第X章" 格式
    pattern2 = rf'第{chapter_num}章[：:].*?\n(.*?)(?=\n第\d+章|\Z)'
    match2 = re.search(pattern2, zonggang_text, re.DOTALL)
    if match2:
        return match2.group(0).strip()
    return f"（未找到第{chapter_num}章专用大纲，请根据总纲整体规划生成）"


# ── 卷弧滚动规划（2026-11-08；学 ainovel-cli 指南针+视野）─────────────
#
# 总纲是 flat 的 1-50 章，但写作时每章必须知道「我落在哪个弧、这个弧要往
# 哪推、收尾要达到什么状态、要为下一弧埋什么」。否则逐章孤立规划，必然漂
# 移到开头结尾雷同。卷弧规划.md 把 50 章切成 6 个弧，每弧有 compass。
# 2026-11-10 修：旧正则只认「## V1-A · 名称（1-3章）」，
# 而 outline_pipeline.step_arc_plan 产出的是
# 「## 弧 V1-A · 暴雨启程（第1-3章）」—— 多了「弧」前缀和「第」字，
# 于是 match 永远 False，「卷弧 compass」永远为空、告警天天响。
# 现在两者都认（弧/第 均可选）。
_ARC_RE = re.compile(
    r"^##\s*(?:弧\s*)?(V\d+-?[A-Z]?)\s*[·:：]\s*(.+?)\s*"
    r"[（(]\s*第?\s*(\d+)\s*[-–~]\s*(\d+)\s*章\s*[）)]")

def _load_arc_plan() -> str:
    """读卷弧规划。2026-11-10：outline_pipeline.step_arc_plan 产出的是
    「卷弧_第N卷.md」（带「## 弧 V1-A · 名称（第a-b章）」结构）；
    旧实现只找「卷弧规划.md」，那个文件从没被生成过 —— 于是
    「未找到卷弧 compass」告警天天响，弧层约束其实一直缺席。
    现在两个文件名都认，优先新文件。
    """
    od = bc.outline_dir(BOOK_NAME)
    for name in ("卷弧_第1卷.md", "卷弧规划.md"):
        p = od / name
        if p.exists():
            try:
                return p.read_text(encoding="utf-8")
            except OSError:
                continue
    return ""


def _arc_compass_for(chapter_num: int) -> str:
    """返回包含第 chapter_num 章的弧的 compass 文本（含弧名+章节范围+要点）。

    找不到（无卷弧规划文件 / 章节不在任何弧）时返回空串，调用方自行降级。
    """
    import re
    text = _load_arc_plan()
    if not text:
        return ""
    blocks, cur = [], None
    for line in text.splitlines():
        m = _ARC_RE.match(line)
        if m:
            cur = {"vid": m.group(1), "name": m.group(2).strip(),
                   "start": int(m.group(3)), "end": int(m.group(4)),
                   "body": []}
            blocks.append(cur)
        elif cur is not None:
            cur["body"].append(line)
    for b in blocks:
        if b["start"] <= chapter_num <= b["end"]:
            body = "\n".join(b["body"]).strip()
            header = f"{b['vid']} · {b['name']}（第{b['start']}-{b['end']}章，本章为第{chapter_num}章）"
            return f"【卷弧定位】{header}\n{body}"
    return ""


def _targeted_rewrite(content: str, issues: list, body_text: str) -> str:
    """定向局部重写：仅改写违规段落，不改动剧情/伏笔/人物。

    对每处直白心理/上帝视角违规，截取前后各100字上下文，
    发送给Agnes进行最小化改写（删除内心概括，替换为感官细节），
    然后替换回原文。
    """
    MAX_REWRITES = 3  # 最多重写3处（避免过度修改）
    rewrite_count = 0

    for issue in issues:
        if rewrite_count >= MAX_REWRITES:
            break
        # 仅处理直白心理和上帝视角（伏笔暂不自动重写，避免改错）
        if issue["type"] not in ("直白心理旁白", "上帝视角"):
            continue

        pos = issue["pos"]
        # 截取前后各100字作为上下文
        ctx_start = max(0, pos - 100)
        ctx_end = min(len(body_text), pos + 150)
        passage = body_text[ctx_start:ctx_end]

        if len(passage) < 30:
            continue

        rewrite_prompt = f"""以下是小说中的一段文字，其中包含直白心理旁白或上帝视角叙述。请重写这段文字，要求：

🔴 重写规则（绝对遵守）：
1. 删除所有直白心理概括（如"心中一震""感到绝望""他知道"等），替换为肢体动作/感官细节
2. 删除所有上帝视角叙述（如"无人知晓""暗中窥视"等），改为主角能感知到的内容
3. 保持原文的剧情走向、人物对话、伏笔内容完全不变
4. 保持原文的句式节奏（短句/长句比例不变）
5. 输出纯重写后的文字，不要添加任何解释
6. 输出文字必须与原文字数相当（±10%），严禁大幅扩展

原文：
{passage}

重写后："""

        try:
            result = run_api_call(
                agent="writer",
                prompt=rewrite_prompt,
                max_tokens=2048,
                temperature=0.3,  # 低温，保持保守修改
            )
            rewritten = result.get("content", "")
            if rewritten and len(rewritten) > 30:
                # 替换：将原文中的段落替换为改写后的段落
                content = content.replace(passage, rewritten, 1)
                rewrite_count += 1
                logger.info(f"    🔧 已重写第{rewrite_count}处: [{issue['type']}] {issue['detail']}")
        except Exception as e:
            logger.warning(f"    ⚠️ 局部重写失败: {e}")

    return content


def _check_narrative_quality(content: str) -> dict:
    """后处理检测：直白心理旁白/上帝视角/伏笔揭秘。"""
    issues = []

    def _is_inside_chinese_quotes(pos: int) -> bool:
        """判断 pos 位置是否在中文引号 「」 包裹的对话内"""
        # 向前查找最近的「和」
        left_quote = content.rfind('「', 0, pos)
        right_quote = content.find('」', pos)
        # 如果找到左引号，且左引号之后到pos之间没有右引号，说明在引号内
        if left_quote != -1:
            between = content[left_quote:pos]
            if '」' not in between:
                # 并且右引号在合理范围内（不超过200字符，防止误判）
                if right_quote != -1 and right_quote - left_quote < 200:
                    return True
        return False

    # 1. 直白心理旁白检测
    mind_patterns = [
        (r'心脏(?:骤然|猛地|猛然|突然|狠狠|重重|剧烈|微微|不禁|不由)\s*(?:一|的)?\s*(?:紧|缩|抽|跳|沉|痛|颤)', "直白生理反应代替心理描写"),
        (r'心中(?:\s*的)?\s*(?:震惊|恐惧|绝望|愤怒|悲伤|喜悦|不安|焦虑|疑惑|茫然|慌乱|紧张|激动|感动|温暖|寒意|凉意|苦涩|酸楚|甜蜜|欣慰|惭愧|愧疚|悔恨|期待|希望|失望|落寞|孤独|空虚|压抑|沉重|轻松|释然|畅快|痛快|舒爽|憋屈|委屈|无奈|无力|无助)', "直白心理状态词"),
        (r'(?:内心|心底|心头|心间|脑海里|脑海中|胸中|心口)\s*(?:涌起|涌上|泛起|升起|掠过|闪过|浮现|回荡|充斥|充满|塞满|填满)', "内心独白模板句"),
        (r'他\s*(?:知道|明白|意识到|察觉|感觉到|感受到|体会到|领悟到|理解到)\s*[，,\s]*[^。]{0,20}(?:这|那|自己)', "上帝视角洞察人物内心"),
        (r'并非修辞[，,\s]*而是', "直白解释修辞"),
        (r'面色\s*(?:惨白|苍白|铁青|发白|一白|一僵|一变|骤变|微变|一沉|凝重|阴沉|煞白|灰白)', "模板句-面色描写"),
        (r'眸光\s*(?:一|微)?\s*(?:闪|沉|暗|亮|凝|冷|寒|深|幽)', "模板句-眸光描写"),
        (r'嘴角\s*(?:勾起|微扬|扬起|扯出|挤出|浮现|露出|挂起|噙着|含着|泛起)', "模板句-嘴角描写"),
        (r'眼底\s*(?:闪过|掠过|浮现|泛起|涌起|升起|透出|露出|藏着|蕴含|带着|充满)', "模板句-眼底描写"),
        (r'空气\s*(?:仿佛|似乎|好像|瞬间|骤然|顿时|霎时|一下子)?\s*(?:凝固|冻结|静止|凝滞|沉重|压抑)', "模板句-空气凝固"),
        (r'五味杂陈|百感交集|酸甜苦辣|千头万绪|心乱如麻|心如刀绞|心潮澎湃|思绪万千|感慨万千|感慨万端|感慨良多|不胜唏嘘|恍如隔世', "成语堆砌代替描写"),
    ]
    for pattern, desc in mind_patterns:
        matches = re.finditer(pattern, content)
        for m in matches:
            # 在JSON块内跳过
            if "```json" in content[:m.start()] and "```" not in content[m.start():m.start()+50]:
                continue
            context_start = max(0, m.start() - 20)
            context_end = min(len(content), m.end() + 20)
            snippet = content[context_start:context_end].replace('\n', ' ')
            issues.append({"type": "直白心理旁白", "detail": desc, "snippet": snippet, "pos": m.start()})

    # 2. 上帝视角检测
    god_patterns = [
        (r'(?:此刻|此时|那时|当下|现在)[，,\s]*[^。]{0,30}(?:没有人知道|谁也不知道|无人知晓|谁也不曾想到|没有人注意到|无人察觉|没人发现)', "全知旁白-无人知晓"),
        (r'在那[里处][，,\s]*[^。]{0,30}(?:无数|许多|一些|一双|数双|几双|一双双)', "全知旁白-远方描写"),
        (r'(?:他们在|它们正在|正在|暗中|暗地里|背后|悄悄|偷偷|默默|悄然|无声|静悄悄)[^。]{0,30}(?:等待|窥视|注视|监视|观察|盯|看|猎|寻找)', "全知旁白-未知视角"),
        (r'而\s*(?:在|于|远|遥|另|那|这)[^。]{0,20}(?:却|正|已|还|就|也|都|仍|总|永|始|终)', "全知旁白-并置视角"),
    ]
    for pattern, desc in god_patterns:
        for m in re.finditer(pattern, content):
            if "```json" in content[:m.start()] and "```" not in content[m.start():m.start()+50]:
                continue
            context_start = max(0, m.start() - 20)
            context_end = min(len(content), m.end() + 20)
            snippet = content[context_start:context_end].replace('\n', ' ')
            issues.append({"type": "上帝视角", "detail": desc, "snippet": snippet, "pos": m.start()})

    # 3. 伏笔直白揭秘检测（仅匹配旁白心理段落，引号内人物对话跳过）
    reveal_patterns = [
        (r'(?:真相|秘密|事实|实情|原因|根源|来历|身份|目的|动机|阴谋|计划)\s*(?:是|就是|在于|其实|实际上|原来|竟然是|居然是|终究是|说到底|说白了)', "直白揭秘"),
        (r'(?:别信|不要信|不能信|他在骗|她骗|是骗子|不是真的|是假的|假的|幻觉|幻象|不存在的)', "直白揭示欺骗"),
        (r'(?:你母亲|你父亲|你父母|你家人|你家族|你的身世|你的来历|你的过去|你的宿命|你的命运|你的使命|你的任务)\s*(?:不是|其实是|是|就是|在于)', "直白揭示身世"),
    ]
    for pattern, desc in reveal_patterns:
        for m in re.finditer(pattern, content):
            if "```json" in content[:m.start()] and "```" not in content[m.start():m.start()+50]:
                continue
            # 跳过引号内人物对话（仅检测旁白/心理段落）
            if _is_inside_chinese_quotes(m.start()):
                continue
            context_start = max(0, m.start() - 20)
            context_end = min(len(content), m.end() + 20)
            snippet = content[context_start:context_end].replace('\n', ' ')
            issues.append({"type": "伏笔直白揭秘", "detail": desc, "snippet": snippet, "pos": m.start()})

    return {
        "issues": issues,
        "mind_count": sum(1 for i in issues if i["type"] == "直白心理旁白"),
        "god_count": sum(1 for i in issues if i["type"] == "上帝视角"),
        "reveal_count": sum(1 for i in issues if i["type"] == "伏笔直白揭秘"),
    }


def _convert_quotes_to_corner(text: str) -> str:
    """将中文双引号 \u201c\u201d 转换为直角引号「」，JSON块内不转换。"""
    lines = text.split("\n")
    new_lines = []
    in_json = False
    for line in lines:
        stripped = line.strip()
        if stripped in ('{', '[') or stripped.startswith('{') or stripped.startswith('['):
            in_json = True
        elif stripped in ('}', ']') or stripped.startswith('}') or stripped.startswith(']'):
            in_json = False
            new_lines.append(line)
            continue
        if in_json:
            new_lines.append(line)
            continue
        # 叙事文本：\u201c → \u300c, \u201d → \u300d
        line = line.replace('\u201c', '\u300c').replace('\u201d', '\u300d')
        new_lines.append(line)
    return '\n'.join(new_lines)


def step_generate_outline(chapter_num: int, dry_run: bool = False, skip_outline: bool = False) -> str:
    """生成章节细纲"""
    emit_step(1, message=f"生成第{chapter_num}章细纲")

    outline_path = OUTLINE_DIR / f"细纲_第{chapter_num:02d}章.md"

    # 如果细纲文件已存在，跳过生成
    if outline_path.exists():
        logger.info(f"  细纲已存在，跳过生成: {outline_path.name}")
        return outline_path.read_text(encoding="utf-8")

    if skip_outline or dry_run:
        return "(dry-run) 细纲占位"

    # 读取上一章结尾
    prev_chapter = chapter_num - 1
    prev_ending = ""
    # 2026-11 修：原来只找 CHAPTERS_DIR / "第N章.md"，而 1-5 章都已归档到
    # 定稿归档/，所以 prev_ending 永远是空 ——「严禁时间线倒退」这条约束
    # 只拿到了空字符串，"必须从此刻继续"变成了空话。
    # 复用已有的 _find_chapter_file（它已经是 草稿→定稿归档 顺序）。
    prev_path = _find_chapter_file(prev_chapter)
    if prev_path:
        prev_full = prev_path.read_text(encoding="utf-8")
        # 剥掉末尾 ```json 元数据块，否则「上一章结尾」会是 JSON 字段
        if "```json" in prev_full:
            prev_full = prev_full.split("```json")[0]
        prev_ending = prev_full.rstrip()[-800:]  # 取最后800字作为衔接
        logger.info(f"  上一章结尾已载入 ({len(prev_ending)} 字，来自 {prev_path.name})")
    else:
        logger.warning(f"  ⚠️ 找不到第{prev_chapter}章文件，本章无时间线衔接约束！")

    # 读取总纲 — 叙事节拍控制
    #
    # 2026-11 修：原来硬编码 PROJECT_ROOT / "worldbuilding_output" / "终版_卷一设定.md"。
    # 那个目录是单书时代的全局路径，多书化后已归档到 _legacy，于是
    # zonggang_text 永远是空串 —— 细纲拿不到世界观/阶位/人物档案，
    # 只能靠意象库和上一章结尾硬凑。这是「AI 写出来没魂」的直接原因之一。
    # 现在走 book_context.worldview_path()：每本书一份，
    # 位置 书库/<书>/01_大纲与规划/世界观设定.md，由独立世界观阶段
    # (outline_pipeline.step_world_bible) 在采用总纲后生成；
    # 2026-11-09 已去掉跨书回退，缺了就告警裸写，绝不再串到旧书设定。
    zonggang_text = bc.load_worldview(BOOK_NAME)
    if zonggang_text:
        logger.info(f"  世界观设定已载入 ({len(zonggang_text)} 字)")
    else:
        # 没有世界观就别装作有：明确告警，让人知道这章是「裸写」
        logger.warning("  ⚠️ 未找到世界观设定文档，本章细纲将缺少世界观约束！")
        logger.warning(f"     期望路径: {bc.worldview_path(BOOK_NAME)}")
        logger.warning("     补法: 把设定文档放到 01_大纲与规划/世界观设定.md")

    # 上下文构建（2026-11-08 大改：从 12120 字砍到 ~3000 字）
    #
    # 旧做法：world_memory_text(5407字，塞意象库全文+全部角色微动作+禁揭清单
    # +境界+关系+事件+物品) + 世界观前4000字 + 2500字固化模板 = 12120 字。
    # provider timeout 120 秒产不出这么多 token，9 级降级全部超时。
    #
    # 新做法：只给这一章真正需要的东西。
    #   - 本章大纲（不是全部 50 章）
    #   - 七阶体系（写任何章都要知道规则，但只 1200 字）
    #   - 主角核心机制（700 字）
    #   - 本章出场配角的档案（每人 450 字，最多 3 人）
    #   - active 伏笔最多 8 条（不是 18 条全列）
    #   - 意象只给名字（不给 5407 字规则全文）
    from compact_context import build_compact_context

    # 从本章大纲里抽出场人物，用于决定给哪几个配角档案
    _beat = compact_context_beat = ""
    try:
        from compact_context import extract_chapter_beat
        _beat = extract_chapter_beat(zonggang_text, chapter_num)
    except Exception:
        pass
    _chars = _known_chars_in_text(_beat)   # 从本书追踪库动态取，不再写死旧书角色
    world_memory_text = build_compact_context(
        BOOK_NAME, chapter_num,
        characters_in_chapter=_chars,
        for_agent="router",
    )
    logger.info(f"  精简上下文 {len(world_memory_text)} 字"
                f"（旧版 5407 字，出场人物 {_chars}）")

    if chapter_num == 1:
        constraints_text = "无特殊约束"
        continuity_hint = "这是全书第一章，从故事开头开始规划。"
    else:
        constraints_text = "严格遵守本书力量体系与主角机制（见上下文与本书设定）"
        continuity_hint = f"""⚠️ 上一章结尾（细纲必须从此刻继续）：
{prev_ending[-400:]}
严禁时间线倒退。"""

    # 提取本章专用大纲
    #
    # 2026-11-10 修（作家会话实测：第1章跑出了「黑影三人组刀袭 + 老赵篡改军报」，
    # 与定稿第1章《暴雨勾魂》完全无关）。根因：
    #   zonggang_text = bc.load_worldview() 读的是**世界观设定.md**，
    #   而世界观里根本没有逐章规划（章节目录在 卷一_卷纲_前N章.md）。
    #   _extract_chapter_outline 从世界观里当然找不到「**第1章：」，
    #   于是返回「（未找到第N章专用大纲，请根据总纲整体规划生成）」
    #   → 细纲 agent 收到"你自己编"的指令，就自由发挥了。
    #
    # 修法：先读卷纲（真正的章节目录真源）抽本章节拍；抽不到再退回世界观，
    # 都没有才提示——但至少把卷纲原文一起塞进 prompt，让 agent 有据可依。
    _volume_text = ""
    for _vp_name in (f"卷一_卷纲_前{max(chapter_num, 10)}章.md", "卷一_卷纲_前10章.md"):
        _vp = bc.outline_dir(BOOK_NAME) / _vp_name
        if _vp.exists():
            try:
                _volume_text = _vp.read_text(encoding="utf-8")
                logger.info(f"  卷纲已载入 ({len(_volume_text)} 字，来自 {_vp.name})")
            except OSError:
                _volume_text = ""
            if _volume_text:
                break
    if not _volume_text:
        logger.warning("  ⚠️ 未找到卷一_卷纲，本章细纲将缺少逐章节拍约束！")

    # ── 本章所属弧（P0 · 2026-11-10）──────────────────────────────
    #
    # 这是「写出来像 AI、重复、没动力」的结构性解药：
    #   没有弧时，agent 只知道"这章写什么"，于是每章独立发挥，
    #   开头结尾自然雷同、意象自然重复。
    #   有了弧，它知道"这 8 章要从怕变成敢"，这章该在情绪的哪个位置，
    #   该露哪条伏笔、该留什么钩子。
    arc_block = ""
    try:
        import outline_pipeline as _op
        arc_text = _op.load_arc_for_chapter(BOOK_NAME, chapter_num)
        if arc_text:
            arc_block = arc_text
            logger.info(f"  本章所属弧已载入（{len(arc_text)} 字）")
        else:
            logger.warning(f"  ⚠️ 未找到第{chapter_num}章所属弧"
                           f"（卷弧规划缺失或未覆盖该章）—— 本章将缺少情绪工程约束！")
    except Exception as e:
        logger.warning(f"  ⚠️ 卷弧读取失败（忽略）: {e}")

    # ── P1 一致性三件套（2026-11-10）──────────────────────────────
    # 角色状态机 / 伏笔闭环 / 三级摘要。全部在"写之前"注入，
    # 而不是写完再补救 —— 本轮质量改造的核心原则。
    p1_state = p1_foreshadow = p1_summary = ""
    try:
        import story_state as _ss
        if _chars:
            p1_state = _ss.render_character_state_block(BOOK_NAME, chapter_num, _chars)
            if p1_state:
                logger.info(f"  角色当前状态已载入（{len(p1_state)} 字，{len(_chars)} 人）")
            else:
                logger.info("  角色状态库暂无记录（第 1 章属正常）")
        p1_foreshadow = _ss.render_foreshadow_block(BOOK_NAME, chapter_num, arc_block)
        if p1_foreshadow:
            logger.info(f"  伏笔台账已载入（{len(p1_foreshadow)} 字）")
        p1_summary = _ss.render_summary_block(BOOK_NAME, chapter_num, arc_block)
        if p1_summary:
            logger.info(f"  三级摘要已载入（{len(p1_summary)} 字）")
    except Exception as e:
        logger.warning(f"  ⚠️ P1 一致性数据读取失败（忽略）: {e}")

    chapter_outline_specific = _extract_chapter_outline(_volume_text, chapter_num)
    if chapter_outline_specific.startswith("（未找到"):
        # 卷纲里也没有 → 退回世界观（至少有骨架），并明确告警
        chapter_outline_specific = _extract_chapter_outline(zonggang_text, chapter_num)
        if chapter_outline_specific.startswith("（未找到"):
            logger.error(f"  ❌ 卷纲与世界观都没有第{chapter_num}章节拍 —— 细纲将自行发挥！")
        else:
            logger.warning(f"  ⚠️ 卷纲无第{chapter_num}章，退回用世界观骨架")
    else:
        logger.info(f"  第{chapter_num}章节拍已抽取（来自卷纲，{len(chapter_outline_specific)} 字）")

    # 导演台排片（GM 硬指令）：作者按章排的挂彩/获得/失去/回收伏笔，
    # 必须进 router 细纲，否则细纲不带、writer 更不可能凭空写出来。
    director_plans = _director_plans(chapter_num)
    if director_plans:
        logger.info(f"  导演台排片已注入（第{chapter_num}章）")
    imagery_pool = _imagery_pool()   # 本书意象（动态，不再写死糖纸/豆浆）

    # 卷弧滚动规划：把本章所在的弧 compass 注入，让 router 知道「本章不是孤立的」
    arc_compass = _arc_compass_for(chapter_num)
    if arc_compass:
        logger.info(f"  卷弧 compass 已载入（第{chapter_num}章）")
    else:
        logger.warning(f"  ⚠️ 未找到第{chapter_num}章的卷弧 compass，将无弧层约束！")

    # 章节参数按书配置（2026-11-10）：字数区间/爽点密度/调性不再写死。
    _wmin, _wmax, _payoff, _tone, _payoff_line = _chapter_params()
    _payoff_check = (
        f"- [ ] 本章有 {_payoff} 个明确爽点（位置已标注：第几段、什么事件、"
        f"主角得到什么/谁被打脸）" if _payoff > 0
        else "- [ ] 本章情绪推进自然，不强行塞爽点")

    # 题材相关约束（2026-11-11 改造）：不再把《驿路残影》的禁令写死在 prompt 里。
    # 来源两处：
    #   1. genre_profile.json 的结构化开关（禁战斗/禁能力决策/额外禁令）
    #   2. .agent/writing_rules.md 的自由文本（调研/作家 Agent 可编辑）
    # 这样开新书只要改这本书的两个文件，不用改代码。
    _genre_bans = ""
    _rules_block = ""
    try:
        import book_rules as _br
        _prof = _br.get_genre_profile(BOOK_NAME)
        _lines = []
        if _prof.get("forbid_combat"):
            _lines.append("**不得自行添加战斗/追杀/截杀桥段**，除非本章大纲明确写了。")
        if _prof.get("forbid_decision_by_ability"):
            _lines.append("**不得让主角用能力/系统直接做决策**（不能当预知、读心、"
                          "验伪工具用）；能力受限条件必须遵守。")
        for b in (_prof.get("extra_bans") or []):
            _lines.append(str(b) + "。")
        if _lines:
            _genre_bans = "\n" + "\n".join(
                f"{i}. {s}" for i, s in enumerate(_lines, start=6))
        _rules_block = "\n\n" + _br.render_rules_block(BOOK_NAME) \
            if _br.render_rules_block(BOOK_NAME) else ""
    except Exception as _e:
        logger.warning(f"  ⚠️ 题材约束读取失败（用通用规则）: {_e}")

    logger.info(f"  章节参数：{_wmin}-{_wmax} 字 / 爽点{_payoff}/章 / 调性{_tone}")

    prompt = f"""{world_memory_text}

🔴🔴🔴 顶层铁律——以下约束绝对不可违反，优先级高于一切 🔴🔴🔴

## 世界观关键设定（已在精简上下文中给出，这里只留标题级索引）
{_worldview_index(zonggang_text)}

## 第{chapter_num}章专用大纲（必须严格遵循，不得偏离）
{chapter_outline_specific}

## 🔴 本章所属【弧】（决定这一章的"情绪任务"，比单章节拍更高一层）
{arc_block or '（无卷弧规划 —— 本章只能依据单章节拍写作，注意不要与前后章雷同）'}

## 卷纲全文（本章节拍的唯一真源；本章大纲与它冲突时以它为准）
{_volume_text[:6000] if _volume_text else '（无卷纲，本章只能依据世界观骨架）'}

{p1_state}

{p1_foreshadow}

{p1_summary}

🔴🔴 通用禁令（题材无关，任何书都适用）🔴🔴
1. **只用本章大纲里点名的人物**。没点名的人（包括后续章节的反派/同伴）
   一个都不能出场，更不能开口说话。自创人物 = 无效稿。
2. **本章字数必须 ≥{_wmin} 中文字**（不足视为未完成），目标 {_wmin}-{_wmax} 字。
3. **禁止在正文里写"（本章完）"**。整章是一个连续整体，不要中途收尾再接续。
4. **禁止力量层级旁白标注**（不写"某某境/第几阶"，靠动作侧写）。
5. **禁止直白内心概括**（"他意识到""他明白了"），换成外部动作。
{_genre_bans}{_rules_block}

{director_plans}

{continuity_hint}

{constraints_text}

🔴 为《{BOOK_NAME}》第{chapter_num}章生成节拍细纲。
🔴 只关注第{chapter_num}章，严格遵循上方的"第{chapter_num}章专用大纲"中的出场人物、核心事件、场景设定。
🔴 专用大纲中标注"禁止出场"的人物绝对不能出现在细纲中。
可用意象池（**按剧情需要取 0-4 个，不需要全用，一个都不用也可以**）：
{imagery_pool}
🔴 意象使用铁律（违反视为无效细纲）：
  1. 章首 120 字以内**禁止**以意象开场；章尾 120 字以内**禁止**以意象收束
     —— 首尾留给剧情钩子和动作，不是留给意象打卡
  2. 同一意象全章不超过 4 次；超过就是刷次数
  3. 意象必须从角色的动作/感官里自然渗入，禁止旁白概括，禁止直接解释意象含义
  4. 如果本章剧情不需要某个意象，就**不要出现** —— 意象是调味，不是任务

节拍模板（五段式结构化节拍细纲，6项参数缺一不可）：

## 第{chapter_num}章 节拍细纲

### 1. 开篇（0-500字，情绪强度7，节奏：舒缓长句→逐渐收紧）
- 切入方式：从主角当下的触觉/视觉/心事第一视角切入，严禁上帝旁白身份介绍
- 感官锚点（**示例，不是必用清单**；绝大多数章只用到 0-2 个）：
  取的话要具体到触感/温度/声音，不要只写笼统的"某种气味"。载体从本书意象池里按需取，
  **不要理解为每条都要出现一次**——本章剧情不需要的意象直接不写。
- 🔴 锚点轮换（反打卡）：禁止连续两章都从同一意象/同一感官通道起手，
  本章改用环境/对话/其他动作切入。开篇锚点多样性是开头雷同的直接解法。
- 人物微动作（继承人物行为库，每个出场角色至少1个专属动作）
- 🔴 禁止：任何力量层级旁白标注（层级通过动作侧写，不写"某某境/第几阶"）
- 🔴 禁止：直白内心概括（"他感到绝望""他觉得恐惧"）
- 🔴 开场轮换（卷弧硬约束）：翻看上一章/上上一章的开场方式（已在上一章结尾上下文里），
  **禁止复用同一种开场切入**（上一章用某个意象起手，本章就改用环境/对话/其他动作切入）。
  同一弧内各章开场必须 visibly 不同，这是卷一开头雷同的直接解法。

### 2. 冲突预兆（500-1200字，情绪强度8，节奏：日常中渗入不安，长句中间穿插短句制造不安感）
- 事件：冲突预兆/试探，不直接跳到绝境，保持日常感
- 🔴 伏笔埋藏规则：禁止对话直白口述秘密，仅通过纸条残字、物品细节、环境异常等碎片暗示
- 🔴 禁止：「真相是...」「原来...」「其实...」等直白揭秘句式
- 感官锚点（本章需要才写，0-2 个）

### 3. 冲突升级（1200-2200字，情绪强度10，节奏：极速短句，每句不超过15字，分段紧凑）
- 事件：绝境压迫感，身体层面的具体细节
- 🔴 节奏硬性要求：全部使用短促短句，禁止任何超过15字的长句，禁止长段修饰描写
- 人物区分：每个出场人物使用专属微动作/语气，禁止工具人式抛设定
- 🔴 情绪表达：仅通过肢体动作/感官变化/对话断裂外化，禁止旁白概括

### 4. 反转（2200-2800字，情绪强度9，节奏：放缓留白，单句成段，给读者喘息）
- 事件：形势逆转，主角能力/底牌发挥作用
- 🔴 博弈拉扯：不一次性揭底，留白余味，让读者猜
- 🔴 禁止：对话直白完整解说世界观/秘密/能力机制
- 🔴 禁止：任何角色直白自曝身份或一次性解释设定

### 5. 收尾（2800-3500字，情绪强度6→3，节奏：长句→单句→留白）
- 事件：本章收束，情绪沉淀，回归日常感
- 🔴 收尾钩子：最后一句话必须是动作或具体物象，不能是心理活动或总结
- 🔴 禁止：一次性讲透全部真相，只留碎片线索给读者

## 🔴 每段必须标注「用什么手法」，不只是情绪强度数字
情绪强度是**结果**，手法是**怎么做**。只写"强度10"等于没写——执笔者无从下手。
每段格式必须包含：
- 情绪强度：（数字 1-10）
- **采用手法**（至少 2 条，必须从下面清单里选）：
  · 冲突升级：环境压力 / 目标置换 / 连锁反应 / 反转误导
  · 情绪拉扯：期待落差 / 信息差错位 / 节奏控速
  · 钩子：认知错位 / 信息差 / 倒计时
  · 悲剧：先糖后刀 / 错位付出 / 惯性残留
  · 场景技法：动作穿插对话 / 结果导向 / 感官分层 / 认知动词外部化
- **手法的具体用法**（一句话，落到本章这个人身上）
  例：✓「环境压力——雨势逼停脚步，把赶时间变成和时间打架」
      ✗「使用环境压力制造紧张感」

## 🔴 规则冲突裁定（冲突时高优先级压倒低优先级）
1. 世界观锁死设定（残影规则/历史年代/人物身份）—— 任何情况下不得违反
2. 本章节拍（场景/人物/事件/钩子）—— 不得改剧情走向
3. 字数 ≥{_wmin} 中文字 —— 硬门槛；目标区间 {_wmin}-{_wmax}
4. 人物状态一致性（谁知道什么/伤在哪/在哪）—— 不得矛盾
5. 本弧伏笔安排（该露/该收）—— 不得漏
6. 反 AI 腔规则（禁词/句式）—— 可局部让步于叙事功能
7. 意象密度 —— 最低优先级，宁少勿多

## 🔴 细纲生成后自检清单（必须逐项确认，不合格则视为无效细纲）
- [ ] 五段式结构完整，每段有情绪强度标注 **且标注了采用手法**
- [ ] 每段手法都落到"本章这个人"身上（不是通用写作技巧）
- [ ] 意象使用符合位置/密度铁律（首尾120字不打卡、单章单意象≤4次）
- [ ] 每段标注了出场人物的专属微动作
- [ ] 伏笔埋藏方式为碎片暗示（纸条/物品/环境细节），非直白口述
- [ ] 节奏标注与情绪强度匹配（高强度=短句，低强度=长句）
- [ ] 收尾钩子是动作/意象，非心理总结
{_payoff_check}

## 本章硬性指标
- 核心钩子：（一句话，让读者想点下一章）
- 情绪曲线：（标注各段情绪强度变化轨迹，如 7→8→10→9→6→3）
- 本章意象（0-3 个；不用的就写"无"，并说明为何不需要）
- 新增人物：（仅限总纲本章指定出场的人物，禁止擅自新增）
- 禁止出场人物：（总纲中本章未提及的人物绝对不能出现）
- 核心事件锚点（必须与总纲一致）：
- 🔴 全章纯正文（不含JSON）字数：{_wmin}-{_wmax}字

输出格式：用Markdown"""

    result = run_api_call(
        agent="router",
        prompt=prompt,
        # 2026-11 修：原来 512，导致细纲永远是空内容。
        # 细纲模板要求输出五段式（每段含情绪强度/意象/微动作/节奏标注）
        # + 自检清单 + 硬性指标，光提示结构就上千字，512 个 token
        # 连模板都没念完就被截断。而且 GLM 这类模型还会先输出推理 token，
        # 实际可用额度更少。
        # 4096 能覆盖 2500-3500 字的细纲输出。
        max_tokens=4096,
        temperature=0.7,
    )

    outline = result.get("content", "")
    if outline and outline.strip():
        # 原子写：中断不留半截细纲（否则重试会被「已存在」永久跳过）
        safe_io.write_text_atomic(outline_path, outline)
        logger.info(f"  细纲已保存: {outline_path.name}")
    else:
        logger.error("  细纲模型返回空内容，不落盘（可重试）")
        raise RuntimeError("细纲为空，请重试")
    return outline


# ---------------------------------------------------------------------------
# 步骤2: 撰写正文
# ---------------------------------------------------------------------------
def step_write_chapter(chapter_num: int, outline: str, dry_run: bool = False) -> Optional[str]:
    """撰写正文"""
    emit_step(2, message=f"撰写第{chapter_num}章正文")

    if dry_run:
        return "(dry-run) 正文占位"

    # 注入世界状态记忆（2026-11-08 大改：同样走精简版）
    from compact_context import build_compact_context, extract_chapter_beat
    _zv = bc.load_worldview(BOOK_NAME)
    _beat = extract_chapter_beat(_zv, chapter_num)
    _chars = _known_chars_in_text(_beat)   # 本书角色（动态，不再写死旧书名单）
    world_memory_text = build_compact_context(
        BOOK_NAME, chapter_num,
        characters_in_chapter=_chars,
        for_agent="writer",
    )
    logger.info(f"  精简上下文 {len(world_memory_text)} 字（writer）")
    writer_imagery = _imagery_pool()       # 本书意象（动态）

    # 章节参数（字数/爽点/调性）—— 与细纲同步，按书配置
    _wmin, _wmax, _payoff, _tone, _payoff_line = _chapter_params()
    logger.info(f"  writer 参数：{_wmin}-{_wmax} 字 / 爽点{_payoff}/章")

    # 读取上一章结尾（用于衔接）
    # 2026-11 修：同 step_generate_outline，原来只找 CHAPTERS_DIR，
    # 已归档的章节读不到 → 衔接指令里是空的，等于没有时间线约束。
    prev_chapter = chapter_num - 1
    prev_ending = ""
    prev_path = _find_chapter_file(prev_chapter)
    if prev_path:
        prev_full = prev_path.read_text(encoding="utf-8")
        if "```json" in prev_full:
            prev_full = prev_full.split("```json")[0]
        # 取上一章最后800字作为衔接上下文（结尾场景）
        prev_ending = prev_full.rstrip()[-800:]
        logger.info(f"  衔接上下文已载入 ({len(prev_ending)} 字，来自 {prev_path.name})")
    else:
        logger.warning(f"  ⚠️ 找不到第{prev_chapter}章，正文将无时间线衔接！")

    # 第一章：无上一章，用开场白
    if chapter_num == 1:
        continuity_instruction = "这是全书第一章，请从故事开头开始写。"
    else:
        continuity_instruction = f"""⚠️ 衔接指令：
上一章结尾场景：
```
{prev_ending}
```
请从上一章结尾的时间、地点、场景直接继续写。严禁：
- 重新开头（如"主角此刻已至某某层级"式旁白）
- 重复上一章已发生的场景
- 时间线倒退"""

    # 导演台排片再给 writer 一份（细纲可能被压缩，双保险）
    writer_plans = _director_plans(chapter_num)

    prompt = f"""🔴🔴🔴 核心指令：严格遵循以下细纲撰写《{BOOK_NAME}》第{chapter_num}章正文 🔴🔴🔴

{world_memory_text}

{writer_plans}

【规则冲突裁定 · 冲突时高优先级压倒低优先级（P0 · 2026-11-10）】
  你会在下面收到一堆规则。它们会互相冲突（例如"要写得细"和"字数上限"、
  "用意象"和"防打卡重复"）。冲突时按这个顺序取舍，不要自己发明第三种做法：
  1. 世界观锁死设定（残影规则 / 历史年代 / 人物身份）—— 任何情况下不得违反
  2. 本章细纲的剧情（场景/人物/事件/钩子）—— 不得改走向
  3. 字数 ≥3000 中文字 —— 硬门槛
  4. 人物状态一致性（谁知道什么 / 伤在哪 / 在哪）—— 不得矛盾
  5. 本弧伏笔（该露该收）—— 不得漏
  6. 反 AI 腔规则（禁词/句式/意象密度）—— 可局部让步于叙事功能
  7. 辞藻华丽度 —— 最低优先级，宁朴素勿堆砌

【最高权重·通用文风铁律（永久生效，绝对不可违反）】
（本书题材/主角/力量体系/角色/意象见上方上下文与 system prompt 的「本书专属设定」）

## 🔴 叙事视角（死刑级约束）
1. 第三人称有限视角，全程绑定**主角**能感知到的内容。
2. 严禁上帝视角写暗处未知秘密、严禁"无人知晓""地底深处""暗中窥视"等主角不可能知道的内容。
3. 开篇必须从主角当下的感官+心事切入，严禁"主角是一个XX的人"式旁白介绍。

## 🔴 情绪表达禁令（死刑级约束）
1. 严禁任何直白心理概括：删除所有「心中一震」「心中猛地」「心底泛起」「内心掀起」「百感交集」「五味杂陈」「感到绝望」「觉得恐惧」「很难受」「很压抑」。
2. 情绪只通过动作、感官变化、对话断裂来外化；载体从本书意象/主角习惯里按需取，
   ⚠️ **禁止每章都用同一组动作起手/收尾**——上一章用某意象起手，本章就换环境/对话/其他动作切入。
3. 错误示例：「他心中猛地一缩，感到一阵绝望，觉得老天爷不公平。」→ 死刑。

## 意象池（**按需取用，不是任务清单**）
{writer_imagery}
本章需要就给，不需要就不给。**一个都不用也是合格的。**

## 🔴 意象使用铁律（上一版"每章至少3个"是错的，导致全篇意象打卡）
1. **章首 120 字以内禁止以意象开场**。开篇必须是剧情/动作/对话，不是意象。
2. **章尾 120 字以内禁止以意象收束**。收尾必须是悬念钩子或动作，不是意象。
3. 同一意象全章不超过 4 次。超过就是刷次数，不是写意象。
4. 意象必须从角色的动作/感官里自然渗入，禁止旁白概括、禁止直接解释意象含义。
5. **剧情不需要的意象，一个都不要写。** 硬塞的意象比不写更糟。

## 🔴 句式节奏规则
1. 日常/舒缓场景：长句，细节密集，分段宽松。
2. 打斗/对峙/冲突场景：全部短促短句，每句不超过15字，分段紧凑。
3. 反转后放缓：单句成段，留白，给读者喘息。
4. 每段不超过150字。

## 🔴 伏笔埋藏规则（只暗示，不解说）
1. 世界观秘密、身世、势力计划——只给碎片线索（纸条残字、物品细节、环境异常、记忆闪回）。
2. 严禁：「真相是...」「原来...」「其实...」等直白揭秘句式，禁止任何角色一次性解释设定/自曝身份。
3. 正确示例：「纸条上只有五个字，墨迹洇开，第一个字是'别'。」

## 🔴 人物言行锁死（全程统一，禁止OOC）
- 每个出场角色的说话方式、专属微动作，以本书人物设定/追踪库为准，从始至终不变。
- 角色说的话 ≠ 想表达的意思（每场对话至少一处潜台词）。
- 力量层级通过动作侧写，禁止旁白标注"某某境/第几阶"。

## 🔴 感官密度要求
1. 每段至少包含1个感官锚点（触觉/听觉/嗅觉/味觉/视觉）。
2. 感官描写必须具体，禁止泛泛的「气氛很压抑」「他感觉很难受」。

## 🔴 禁用词/模板句黑名单
- 本书禁用词：以「本书专属设定」里的世界观禁用词为准；另禁止：系统、手机、僵尸、鬼魂、枪械、量子力学、热力学、流体力学（除非本书设定明确包含）。
- 禁用模板句：心口猛地一缩、心中一震、心中涌起、心中暗想、面色惨白、嘴角勾起、眼底闪过、眸光幽深、空气瞬间凝固、五味杂陈、百感交集、一切才刚刚开始、一场更大的风暴正在酝酿
- 禁用句式：深吸一口气（除非配合具体感官细节）、握紧拳头（除非配合伤口/触感描写）

## 🔴 格式规则
- 对话一律使用中文弯双引号 “”（开口“，闭口”）。
  🔴 严禁使用直角引号「」/『』、方头括号【】、英文直引号 " ' ——出现即判 P0 返工。
- 正文一律不得出现 Markdown 记号：禁止 **加粗**、*斜体*、*** 分隔线（分场用空行）、
  [方括号]、英文三点省略号 ... 。
- 标题行固定格式：# 第N章 章名，严禁用 ** 加粗当标题、严禁写「第N章：」冒号式标题。
- 纯正文（不含JSON）字数：{_wmin}-{_wmax}字
- 正文末尾必须附JSON登记块（新人物/力量层级变化/新伏笔/关键事件）"""
        # 世界记忆已通过最高权重注入，不再重复添加

    result = run_api_call(
        agent="writer",
        prompt=prompt,
        max_tokens=12000,
        temperature=0.7,
    )

    content = result.get("content", "")
    if content:
        # 清理可能的markdown代码块包裹
        content = re.sub(r'^```\w*\n', '', content)
        content = re.sub(r'\n```$', '', content)

        # 后处理：中文双引号 "" → 直角引号「」（只处理叙事文本，不处理JSON）
        content = _convert_quotes_to_corner(content)

        body_text = content.split("```json")[0] if "```json" in content else content
        word_count = len(re.sub(r'[^\u4e00-\u9fff]', '', body_text))

        # 字数不足续写：如果纯正文 < 3000字，追加续写轮次（最多2轮）
        initial_word_count = word_count
        continuation_rounds = 0
        while word_count < 3000 and continuation_rounds < 2:
            continuation_rounds += 1
            logger.warning(f"  正文字数不足（{word_count}字），启动续写轮次 {continuation_rounds}/2...")
            # 取正文最后500字作为续写起点
            tail = body_text[-500:] if len(body_text) > 500 else body_text
            target_remaining = max(500, 4000 - word_count)
            continuation_prompt = f"""以下是一章小说的前半部分，请从结尾处直接继续写，补全剩余内容。

🔴 续写规则（绝对不可违反）：
1. 从当前场景的结尾直接继续，不做任何前情回顾
2. 保持相同的节奏、人称、笔调
3. 禁止新开场景或时间跳跃
4. 继续推进细纲中未完成的情节
5. 输出纯正文，不需要JSON块

## 当前正文结尾：
{tail}

## 请从结尾处继续写，补全至{target_remaining}-{target_remaining + 300}字即可，严禁超过{target_remaining + 300}字："""

            cont_result = run_api_call(
                agent="writer",
                prompt=continuation_prompt,
                max_tokens=4096,
                temperature=0.7,
            )
            continuation = cont_result.get("content", "")
            if continuation:
                continuation = re.sub(r'^```\w*\n', '', continuation)
                continuation = re.sub(r'\n```$', '', continuation)

                # 2026-11-08 修：防止「重复粘贴整段」
                #
                # 实测第6章出现过：8994 字里有 6 段完全相同的
                # 「影像还在 / 你看 / 那不是刚才发生的事」。
                # 原因是续写 prompt 给了「正文最后 500 字」做起点，
                # 模型没有「接着写」，而是把这段上下文重新展开了一遍。
                #
                # 检测办法：看续写内容的前 60 字是否已经出现在原文里。
                # 如果原文里已经有这一整段，说明模型在复述而不是续写。
                _cont_head = re.sub(r'\s+', '', continuation)[:60]
                _body_now = (content.split("```json")[0]
                             if "```json" in content else content)
                _body_norm = re.sub(r'\s+', '', _body_now)
                if _cont_head and _cont_head in _body_norm:
                    logger.warning(
                        f"  续写内容与已有正文重复（前60字已存在），"
                        f"判定为模型复述而非续写，停止续写")
                    break

                # 拼接续写内容（追加到正文末尾，JSON块之前）
                if "```json" in content:
                    parts = content.split("```json", 1)
                    content = parts[0] + "\n\n" + continuation + "\n\n```json" + parts[1]
                else:
                    content = content + "\n\n" + continuation
                body_text = content.split("```json")[0] if "```json" in content else content
                word_count = len(re.sub(r'[^\u4e00-\u9fff]', '', body_text))
                logger.info(f"  续写完成：{word_count}字（初始{initial_word_count}字，续写{continuation_rounds}轮，最终{word_count}字）")

        # 后处理质量检测
        quality = _check_narrative_quality(body_text)
        if quality["mind_count"] > 0 or quality["god_count"] > 0 or quality["reveal_count"] > 0:
            logger.warning(f"  ⚠️ 叙事质量预警：直白心理{quality['mind_count']}处 / 上帝视角{quality['god_count']}处 / 伏笔揭秘{quality['reveal_count']}处")
            # 详细输出前3条
            for issue in quality["issues"][:3]:
                logger.warning(f"    [{issue['type']}] {issue['detail']}: ...{issue['snippet'][:50]}...")

            # 🔴 改造3：定向局部重写（仅重写违规段落，不整章重写）
            if quality["mind_count"] > 0 or quality["god_count"] > 0:
                logger.info(f"  🔧 启动定向局部重写（{quality['mind_count'] + quality['god_count']}处违规）...")
                content = _targeted_rewrite(content, quality["issues"], body_text)
                # 重新质检
                body_text = content.split("```json")[0] if "```json" in content else content
                quality2 = _check_narrative_quality(body_text)
                remained = quality2["mind_count"] + quality2["god_count"] + quality2["reveal_count"]
                if remained < quality["mind_count"] + quality["god_count"] + quality["reveal_count"]:
                    logger.info(f"  ✅ 局部重写完成：违规从{quality['mind_count'] + quality['god_count'] + quality['reveal_count']}处降至{remained}处")
                else:
                    logger.warning(f"  ⚠️ 局部重写后仍有{remained}处违规，标记人工复核")

        chapter_path = CHAPTERS_DIR / f"第{chapter_num:02d}章.md"
        # 原子写：正文被中断截断是最贵的损失
        safe_io.write_text_atomic(chapter_path, content)

        # 改造6：文风一致性轻量校验
        from style_consistency_check import analyze_chapter
        if chapter_path.exists():
            try:
                style_result = analyze_chapter(chapter_path)
                logger.info(f"  📊 文风校验: 意象{style_result['total_images']}次, 心理旁白{style_result['mind_narration']['ratio']*100:.1f}%, 上帝视角{style_result['god_perspective']}句")
                if style_result['god_perspective'] > 0 or style_result['mind_narration']['ratio'] > 0.08:
                    logger.warning(f"  ⚠️ 文风波动: 超标项已标记，人工复核")
                if style_result['missing_actions']:
                    logger.warning(f"  ⚠️ 缺失人物微动作: {', '.join(style_result['missing_actions'])}")
            except Exception as e:
                logger.warning(f"  ⚠️ 文风校验失败: {e}")

        logger.info(f"  正文已保存: 第{chapter_num:02d}章.md ({word_count}字)")

    return content


# ---------------------------------------------------------------------------
# 步骤3: 质检
# ---------------------------------------------------------------------------
def _find_chapter_file(chapter_num: int):
    """定位章节文件：先草稿，再定稿归档（2026-11：原来只看草稿，
    导致已归档的第3-5章永远查不到，--only-check 直接报「文件不存在」）。"""
    for cand in (CHAPTERS_DIR / f"第{chapter_num:02d}章.md",
                 ARCHIVE_DIR / f"第{chapter_num:02d}章_最终定稿.md",
                 ARCHIVE_DIR / f"第{chapter_num:02d}章.md"):
        if cand.exists():
            return cand
    return None


def _run_world_check(chapter_path, report_path):
    """跑一次 world_check 子进程并读回 JSON 报告。返回 (subprocess结果, 报告dict或None)。"""
    cmd = [
        PYTHON_EXE, *PYTHON_ARGS,
        str(WORLD_CHECK_SCRIPT),
        "--file", str(chapter_path),
        "--output", str(report_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(PROJECT_ROOT))
    report = None
    if report_path.exists():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return result, report


def _apply_punct_autofix(chapter_path, chapter_num: int) -> list:
    """P0 标点确定性自动修复（2026-11：world_check 报告里 auto_fix 是纯摆设，
    流水线从没落地过替换，P0 因此永远阻塞成僵尸）。只动正文段，
    不碰章节末尾 ```json 登记块与 NOVELAI 标记：
      a. 禁用标点映射表（style_rules.FORBIDDEN_PUNCT_CHARS）：「」【】～ 等 → 弯引号/括号/逗号
      b. Markdown 分场线 *** 行 → 空行分场（定稿惯例：全用空行，无 ***）
      c. 漏进正文的 ** 加粗对 → 纯文本
      d. 标题行统一为「# 第N章 章名」（定稿惯例：H1、无 **、无冒号）
    返回修复描述列表；无可修时返回空列表且不改文件。确定性替换、零剧情风险。"""
    from style_rules import FORBIDDEN_PUNCT_CHARS
    text = chapter_path.read_text(encoding="utf-8")
    if "```json" in text:
        head, tail = text.split("```json", 1)
        tail = "```json" + tail
    else:
        head, tail = text, ""
    orig = head
    fixes = []
    for bad, good in FORBIDDEN_PUNCT_CHARS.items():
        n = head.count(bad)
        if n:
            head = head.replace(bad, good)
            fixes.append(f"{bad}→{good}（{n}处）")
    n = len(re.findall(r"(?m)^[ \t]*\*{3}[ \t]*$", head))
    if n:
        head = re.sub(r"(?m)^[ \t]*\*{3}[ \t]*$", "", head)
        fixes.append(f"***分场线→空行（{n}处）")
    # 行内残留（如「。  ***  碎片」）：独立行处理完后再兜底，转空行分场
    n = head.count("***")
    if n:
        head = re.sub(r"\*\*\*", "\n\n", head)
        fixes.append(f"行内***→空行（{n}处）")
    n = len(re.findall(r"\*\*([^*\n]+)\*\*", head))
    if n:
        head = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", head)
        fixes.append(f"**加粗→纯文本（{n}处）")
    # 标题行归一：容忍 **/##/冒号 等历史变体（第6章是 ## 第6章 X，第7章是 **第7章：X**）
    m = re.search(r"(?m)^[ \t]*\*{0,2}#{0,3}[ \t]*第\s*(\d+)\s*章[ \t]*[：:][ \t]*([^*\n#]+?)[ \t*#]*$", head)
    if m:
        title = f"# 第{int(m.group(1)) or chapter_num}章 {m.group(2).strip()}"
        head = head[:m.start()] + title + head[m.end():]
        fixes.append(f"标题行归一为：{title}")
    if head != orig:
        safe_io.write_text_atomic(chapter_path, head + tail)
    return fixes


def step_quality_check(chapter_num: int, dry_run: bool = False) -> dict:
    """质检（P0 标点问题先确定性自动修复，复检一次后判定）"""
    emit_step(3, message=f"质检第{chapter_num}章")

    if dry_run:
        return {"passed": True, "p0_count": 0}

    chapter_path = _find_chapter_file(chapter_num)
    if chapter_path is None:
        return {"passed": False, "error": "章节文件不存在"}

    report_path = PROJECT_ROOT / "03_报告与日志" / "world_check_report.txt"
    # 先删旧报告：以前不删，world_check 崩了也会读到上一次的通过结果，
    # 造成「僵尸爬进来都报 0 问题」式的假绿。
    if report_path.exists():
        try:
            report_path.unlink()
        except OSError:
            pass

    result, report = _run_world_check(chapter_path, report_path)
    p0_count = report.get("p0_count", 0) if report else 0
    p1_count = report.get("p1_count", 0) if report else 0

    # P0 标点确定性自动修复 + 复检一次（只修草稿目录；定稿归档永不改）
    auto_fixed = []
    if p0_count > 0 and chapter_path.parent == CHAPTERS_DIR:
        auto_fixed = _apply_punct_autofix(chapter_path, chapter_num)
        if auto_fixed:
            logger.info(f"  🔧 标点自动修复: {'；'.join(auto_fixed)}")
            if report_path.exists():
                try:
                    report_path.unlink()
                except OSError:
                    pass
            result, report2 = _run_world_check(chapter_path, report_path)
            if report2:
                p0_count = report2.get("p0_count", 0)
                p1_count = report2.get("p1_count", 0)

    # P0=0（无修为/人设/世界观矛盾/标点硬伤）→ 流水线放行；P0>0 → 强制不通过
    passed = p0_count == 0

    if p0_count == 0 and p1_count == 0:
        logger.info(f"  ✅ 全部通过 (P0:0, P1:0)")
    elif p0_count == 0 and p1_count > 0:
        logger.info(f"  ⚠️ 仅P1待人工复核，流水线放行 (P0:0, P1:{p1_count})")
    else:
        logger.warning(f"  ❌ P0阻塞失败，流水线暂停 (P0:{p0_count}, P1:{p1_count})")

    return {"passed": passed, "p0_count": p0_count, "output": result.stdout}


# ---------------------------------------------------------------------------
# 步骤4: 润色
# ---------------------------------------------------------------------------
def step_polish(chapter_num: int, dry_run: bool = False) -> str:
    """文笔润色"""
    emit_step(4, message="文笔润色")

    if dry_run:
        return "(dry-run) 润色完成"

    chapter_path = CHAPTERS_DIR / f"第{chapter_num:02d}章.md"
    if not chapter_path.exists():
        return ""

    content = chapter_path.read_text(encoding="utf-8")

    prompt = f"""请润色以下小说章节（题材以本书设定为准），保持原意不变：

{content}

润色要求：
1. 优化语句流畅度，去除冗余表达
2. 保持原有人称与角色称谓（不改动人物性别代词）
3. 不要添加或删除情节、伏笔
4. 贴合本书文风基调（见 system prompt 的本书设定）
5. 直接输出润色后的完整章节，必须输出完整全文，不得截断
6. 润色后字数与原文差距不超过±10%，保持相近篇幅"""

    result = run_api_call(
        agent="polisher",
        prompt=prompt,
        max_tokens=16384,
        temperature=0.6,
    )

    polished = result.get("content", "")
    original_length = len(content)
    if polished and len(polished) > original_length * 0.7:
        if len(polished) >= original_length * 1.15:
            logger.warning(f"  润色结果膨胀 {len(polished)/original_length*100:.0f}%，保留原文")
            return content
        polished = re.sub(r'^```\w*\n', '', polished)
        polished = re.sub(r'\n```$', '', polished)
        safe_io.write_text_atomic(chapter_path, polished)
        logger.info(f"  润色完成")
        return polished
    else:
        logger.warning(f"  润色结果过短（{len(polished)}字 vs 原文{original_length}字），保留原文")
        return content


# ---------------------------------------------------------------------------
# 步骤5: 记忆库更新 + 归档
# ---------------------------------------------------------------------------
def step_archive(chapter_num: int, dry_run: bool = False):
    """记忆库更新 + 归档"""
    emit_step(5, message="记忆库更新 + 归档")

    if dry_run:
        logger.info("  (dry-run) 跳过")
        return

    chapter_path = CHAPTERS_DIR / f"第{chapter_num:02d}章.md"
    if not chapter_path.exists():
        logger.warning(f"  章节文件不存在，跳过记忆库更新")
    else:
        try:
            from memory_api import MemoryAPI
            # 2026-11：memory_db 已归档，走 book_context（按书隔离）
            db_path = bc.facts_db_path()
            chroma_path = bc.chroma_path()
            memory = MemoryAPI(str(db_path), str(chroma_path))
            content = chapter_path.read_text(encoding="utf-8")
            memory.update_from_chapter(chapter_num, content)
            memory.close()
            wc = len(re.sub(r'[^\u4e00-\u9fff]', '', content))
            logger.info(f"  ✅ 记忆库更新完成 ({wc}字)")
        except Exception as e:
            logger.warning(f"  ⚠️ 记忆库更新失败: {e}")

    # 归档到 task_queue/done/
    #
    # ★ P1 · 2026-11-10：归档时同步更新一致性三件套
    #   1. 抽取本章角色状态变化 → 追加到状态机（写下一章时注入"当前状态"）
    #   2. 生成本章 200 字摘要 → 三级摘要库
    #   3. 检测本章是否回收了伏笔 → 自动标记 resolved
    # 全部失败只告警，不阻断归档（归档本身已成功）。
    if chapter_path.exists():
        try:
            import story_state as _ss
            content = chapter_path.read_text(encoding="utf-8")
            body = content.split("```json")[0]
            wc = len(re.sub(r'[^\u4e00-\u9fff]', '', body))

            # (3) 伏笔回收检测（确定性，先跑）
            hit = _ss.detect_resolved_from_text(BOOK_NAME, chapter_num, body)
            if hit:
                logger.info(f"  ✅ 伏笔已自动标记回收: {', '.join(hit)}")

            # (1)(2) 一次 LLM 调用同时抽「状态变化 + 摘要」
            extract_prompt = f"""你在为长篇小说的记忆库做归档抽取。读下面这一章正文，输出一个 JSON。

## 正文（第{chapter_num}章）
{body[:9000]}

## 输出格式（只输出 JSON，不要解释、不要 markdown 代码块标记）
{{
  "summary": "本章发生了什么，200字以内，按时间顺序，不要评价",
  "key_facts": ["本章新确立的事实，最多5条，每条一句话"],
  "characters": [
    {{
      "character": "角色名（必须是正文里出现过的）",
      "location": "本章结束时在哪",
      "condition": "身体/精神状态（简短）",
      "injuries": ["本章新增或加重的伤势"],
      "possessions": ["本章结束时持有的关键物品"],
      "knows": ["本章他【新知道】了什么（只写确实得知的，不写猜测）"],
      "unknown": ["本章结束时他【仍然不知道】的关键信息"],
      "hiding": ["他在瞒什么（如果正文体现了）"]
    }}
  ]
}}

## 硬性要求
1. characters 只列**本章实际出场并有行动/对话**的角色，路人不要列
2. knows / unknown 必须区分清楚：正文没写他得知的，就不许放进 knows
3. 没有内容的字段给空数组 []，不要瞎编
4. summary 必须是"发生了什么"，不是"这章写得很精彩"这类评价"""

            d = run_api_call("auditor", extract_prompt,
                             max_tokens=2048, temperature=0.2, json_output=True)
            # run_api_call 返回 {success, content} 包装；content 才是模型输出。
            # 需要再解一次 JSON（模型可能带 ```json 围栏）。
            payload = None
            if isinstance(d, dict):
                raw = d.get("content") if d.get("success") is not False else None
                if isinstance(raw, str) and raw.strip():
                    s = raw.strip()
                    if s.startswith("```"):
                        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
                        s = re.sub(r"\s*```$", "", s)
                    m = re.search(r"\{.*\}", s, re.S)
                    if m:
                        try:
                            payload = json.loads(m.group(0))
                        except json.JSONDecodeError:
                            payload = None
                elif isinstance(raw, dict):
                    payload = raw

            if isinstance(payload, dict):
                # ── 入账提案（P1 · 2026-11-10）──────────────────────
                # AI 抽的事实先登记成提案，供人事后核对「抽对了没有」。
                # 默认不阻断：仍照常入库（否则连续性会断），但提案留痕，
                # 发现抽错可以顺着 id 追回去改。
                try:
                    from proposal import ProposalStore
                    _ps = ProposalStore(BOOK_NAME)
                    _pid = _ps.propose("facts", payload,
                                       note=f"第{chapter_num}章归档抽取",
                                       chapter=chapter_num)
                    logger.info(f"  📋 事实抽取已登记提案 {_pid}（待人工复核）")
                except Exception as _pe:
                    logger.warning(f"  ⚠️ 提案登记失败（忽略）: {_pe}")

                sm = (payload.get("summary") or "").strip()
                if sm:
                    _ss.save_summary(BOOK_NAME, "chapter", chapter_num, sm,
                                     key_facts=payload.get("key_facts") or [])
                    logger.info(f"  ✅ 章摘要已入库（{len(sm)} 字）")
                n_char = 0
                for st in (payload.get("characters") or []):
                    if isinstance(st, dict) and st.get("character"):
                        _ss.record_character_state(BOOK_NAME, chapter_num, st)
                        n_char += 1
                if n_char:
                    logger.info(f"  ✅ 角色状态已更新（{n_char} 人）")
            else:
                logger.warning("  ⚠️ 归档抽取未取到有效 JSON，状态/摘要未更新")

            # ── 弧/卷边界：自动生成上一级摘要（P1 续 · 2026-11-10）──
            # 弧是 4-10 章的情绪单元。写完一弧的最后一章，必须生成弧摘要，
            # 否则后面章节只能看到"近 3 章"，中距离记忆直接丢失。
            _arc = _ss.is_arc_boundary(BOOK_NAME, chapter_num)
            if _arc:
                logger.info(f"  弧边界：{_arc['name']} 结束，生成弧摘要…")
                try:
                    ap = _ss.build_arc_summary_prompt(BOOK_NAME, _arc)
                    ar = run_api_call("auditor", ap,
                                      max_tokens=1200, temperature=0.3)
                    txt = ""
                    if isinstance(ar, dict):
                        txt = (ar.get("content") or "").strip()
                    if txt:
                        _ss.save_arc_summary_for_boundary(
                            BOOK_NAME, chapter_num, txt, _arc)
                        logger.info(f"  ✅ 弧摘要已入库（{len(txt)} 字）：{_arc['name']}")
                    else:
                        logger.warning("  ⚠️ 弧摘要为空，跳过")
                except Exception as e:
                    logger.warning(f"  ⚠️ 弧摘要生成失败（不阻断）: {e}")

            # 卷边界（本卷最后一个弧结束）
            if _ss.is_volume_boundary(BOOK_NAME, chapter_num):
                logger.info("  卷边界：第一卷结束，生成卷摘要…")
                try:
                    vp = _ss.build_volume_summary_prompt(BOOK_NAME, "V1")
                    vr = run_api_call("auditor", vp,
                                      max_tokens=2000, temperature=0.3)
                    txt = (vr.get("content") or "").strip() if isinstance(vr, dict) else ""
                    if txt:
                        _ss.save_summary(BOOK_NAME, "volume", chapter_num, txt,
                                         scope="V1")
                        logger.info(f"  ✅ 卷摘要已入库（{len(txt)} 字）")
                except Exception as e:
                    logger.warning(f"  ⚠️ 卷摘要生成失败（不阻断）: {e}")

            # 状态衰减：老的轻伤自动消失，避免第3章的擦伤到第30章还在流血
            _n = _ss.decay_character_state(BOOK_NAME, chapter_num)
            if _n:
                logger.info(f"  ✅ 状态衰减：清理 {_n} 条已愈合伤势")
        except Exception as e:
            logger.warning(f"  ⚠️ P1 归档抽取失败（不阻断归档）: {e}")

    meta = {
        "chapter": chapter_num,
        "timestamp": datetime.now().isoformat(),
        "status": "completed",
    }
    meta_path = TASK_QUEUE_DIR / "done" / f"ch{chapter_num:02d}_meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    safe_io.write_text_atomic(meta_path,
        json.dumps(meta, ensure_ascii=False, indent=2), mark_complete=False)


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------
def run_api_call(
    agent: str,
    prompt: str,
    max_tokens: int = 4096,
    temperature: float = 0.7,
    json_output: bool = False,
) -> dict:
    """调用 codex_api_call.py"""
    cmd = [
        PYTHON_EXE, *PYTHON_ARGS,
        str(API_CALL_SCRIPT),
        "--agent", agent,
        "--prompt", prompt,
        "--max-tokens", str(max_tokens),
        "--temperature", str(temperature),
        "--json",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(PROJECT_ROOT), timeout=900)   # 2026-11：360 秒对 4096 token 的细纲/正文输出不够，GLM 实测需 400-800 秒

    if result.returncode != 0:
        # stderr 可能是 None（子进程没输出 stderr 时 Python 给 None），
        # 直接切片会 TypeError，把真实错误盖掉。统一兜底成空串。
        err = (result.stderr or result.stdout or "").strip()
        return {"success": False, "error": err[:500] or f"rc={result.returncode} 无输出"}

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        # 尝试从stdout提取JSON
        return {"success": True, "content": result.stdout.strip()}


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Hermes 全流程编排 — 一键生成新章节")
    parser.add_argument("--chapter", "-c", type=int, required=True, help="章节号")
    parser.add_argument("--skip-polish", action="store_true", help="跳过润色")
    parser.add_argument("--auto", action="store_true", help="全自动模式（跳过所有人工确认闸门）")
    parser.add_argument("--dry-run", action="store_true", help="演练模式（不实际调用API）")
    # 2026-11 插件化：把流程拆成可单点的按钮（界面上是独立按钮，
    # 命令行里也能单独重跑某一步，不必从头走）
    parser.add_argument("--only-outline", action="store_true", help="只生成细纲")
    parser.add_argument("--only-write", action="store_true", help="只写正文（需已有细纲）")
    parser.add_argument("--only-check", action="store_true", help="只做质检")
    parser.add_argument("--only-polish", action="store_true", help="只做润色")
    parser.add_argument("--only-archive", action="store_true", help="只归档")
    args = parser.parse_args()

    ch = args.chapter
    t_start = time.time()

    # ---- 单步模式：做完就退出，不碰其它步骤 ----
    if args.only_outline:
        step_generate_outline(ch, args.dry_run)
        return
    if args.only_write:
        outline_path = OUTLINE_DIR / f"细纲_第{ch:02d}章.md"
        if not outline_path.exists():
            logger.error(f"缺少细纲 {outline_path.name}，请先 --only-outline")
            sys.exit(2)
        outline = outline_path.read_text(encoding="utf-8")
        step_write_chapter(ch, outline, args.dry_run)
        return
    if args.only_check:
        qc = step_quality_check(ch, args.dry_run)
        logger.info(f"质检结果: {qc}")
        sys.exit(0 if qc.get("passed") else 3)
    if args.only_polish:
        step_polish(ch, args.dry_run)
        return
    if args.only_archive:
        step_archive(ch, args.dry_run)
        return

    logger.info(f"{'='*60}")
    logger.info(f"Hermes 全流程编排 — 第{ch}章")
    logger.info(f"{'='*60}")

    # ── 断点恢复（P1 · 2026-11-10）────────────────────────────────
    # 每步成功后落 checkpoint；重跑同一章时，已完成且产物仍在的步骤直接跳过。
    # 目的：跑到第 5 步崩了不用从第 1 步重来（白烧 API 钱）。
    cp = None
    try:
        from checkpoint import Checkpoint
        cp = Checkpoint(BOOK_NAME, ch)
        if not args.dry_run:
            logger.info(f"  断点状态：{cp.summary()}")
    except Exception as e:
        logger.warning(f"  ⚠️ checkpoint 初始化失败（忽略）: {e}")

    def _cp_done(step: str, artifact=None):
        if cp and not args.dry_run:
            try:
                cp.done(step, artifact)
            except Exception:
                pass

    def _cp_skip(step: str) -> bool:
        if not cp or args.dry_run:
            return False
        try:
            return cp.is_done(step)
        except Exception:
            return False

    # 步骤1: 生成细纲
    outline_path = OUTLINE_DIR / f"细纲_第{ch:02d}章.md"
    if _cp_skip("outline") and outline_path.exists():
        logger.info("  ⏭ 细纲已完成（断点恢复），跳过生成")
        outline = outline_path.read_text(encoding="utf-8")
    else:
        outline = step_generate_outline(ch, args.dry_run)
        _cp_done("outline", outline_path)

    # 闸门1: 细纲确认
    if not args.dry_run and not args.auto:
        print("\n" + "=" * 60)
        print("【闸门1】细纲已生成，请审阅后确认是否继续")
        print(f"细纲文件: {OUTLINE_DIR / f'细纲_第{ch:02d}章.md'}")
        print("=" * 60)
        user_input = input("输入 y 继续，n 终止，r 重新生成细纲: ").strip().lower()
        if user_input == 'n':
            logger.info("用户终止流程")
            sys.exit(0)
        elif user_input == 'r':
            logger.info("用户要求重新生成细纲")
            outline = step_generate_outline(ch, args.dry_run)

    # 步骤2: 撰写正文
    ch_path = CHAPTERS_DIR / f"第{ch:02d}章.md"
    if _cp_skip("write") and ch_path.exists():
        logger.info("  ⏭ 正文已完成（断点恢复），跳过生成")
        content = ch_path.read_text(encoding="utf-8")
    else:
        content = step_write_chapter(ch, outline, args.dry_run)
        if content:
            _cp_done("write", ch_path)
    if not content and not args.dry_run:
        logger.error("正文生成失败，流程终止")
        sys.exit(1)

    # 闸门2: 正文确认
    if not args.dry_run and not args.auto:
        print("\n" + "=" * 60)
        print("【闸门2】正文已生成，请审阅后确认是否继续")
        print(f"正文文件: {CHAPTERS_DIR / f'第{ch:02d}章.md'}")
        print("=" * 60)
        user_input = input("输入 y 继续质检，n 终止，r 重新生成正文: ").strip().lower()
        if user_input == 'n':
            logger.info("用户终止流程")
            sys.exit(0)
        elif user_input == 'r':
            logger.info("用户要求重新生成正文")
            content = step_write_chapter(ch, outline, args.dry_run)

    # 步骤3: 质检
    if _cp_skip("check"):
        logger.info("  ⏭ 质检已完成（断点恢复），跳过")
        qc = {"passed": True, "p0_count": 0, "skipped": True}
    else:
        qc = step_quality_check(ch, args.dry_run)
        _cp_done("check")
    if not qc.get("passed") and not args.dry_run:
        # 闸门3: 质检未通过
        if not args.auto:
            print("\n" + "=" * 60)
            print(f"【闸门3】质检未通过 (P0:{qc.get('p0_count')})，请决定")
            print("=" * 60)
            user_input = input("输入 y 继续润色，n 终止，r 重新生成正文: ").strip().lower()
            if user_input == 'n':
                logger.info("用户终止流程")
                sys.exit(0)
            elif user_input == 'r':
                content = step_write_chapter(ch, outline, args.dry_run)

    # 步骤4: 润色
    if args.skip_polish:
        emit_step(4, message="跳过润色")
    elif _cp_skip("polish"):
        logger.info("  ⏭ 润色已完成（断点恢复），跳过")
    else:
        step_polish(ch, args.dry_run)
        _cp_done("polish")

    # 步骤5: 归档
    if _cp_skip("archive"):
        logger.info("  ⏭ 归档已完成（断点恢复），跳过")
    else:
        step_archive(ch, args.dry_run)
        _cp_done("archive")

    # 步骤5.5: 追踪系统更新
    if not args.dry_run:
        try:
            emit_step(6, message="追踪系统更新")
            from tracking_system import TrackingSystem
            ts = TrackingSystem(BOOK_NAME)
            result = ts.extract_from_chapter(ch)
            if result.get("success"):
                stats = result.get("stats", {})
                logger.info(f"  追踪更新完成: 新增人物{stats.get('new_characters',0)} / 法宝{stats.get('new_artifacts',0)} / 伏笔{stats.get('new_foreshadows',0)}")
            else:
                logger.warning(f"  追踪更新失败: {result.get('error')}")
        except Exception as e:
            logger.warning(f"  追踪更新异常: {e}")

    # 步骤5.6: 导演台排片对账（工坊 v2）
    # 正文已成文 → 逐条核验 GM 排片有没有被 Writer 落实，未落实的进界面标红。
    # 纯本地确定性检查，失败只告警，绝不影响「全流程」的完成判定。
    if not args.dry_run:
        try:
            import state_events as se
            rec = se.reconcile_chapter(BOOK_NAME, ch)
            if rec.get("ok"):
                s = rec["summary"]
                logger.info(f"  导演台对账: 落实 {s['applied']}/{s['total']}，"
                            f"待落实 {s['pending']}（正文来源: {rec['source']}）")
                for r in rec["results"]:
                    if not r["applied"]:
                        logger.warning(f"    ⚠️ 未落实 [{r['kindLabel']}] "
                                       f"{r['entity']}：{r['detail']} "
                                       f"(命中 {len(r['hit'])}/{r['total']})")
        except Exception as e:
            logger.warning(f"  导演台对账异常（不影响成稿）: {e}")

    elapsed = time.time() - t_start
    logger.info(f"{'='*60}")
    logger.info(f"第{ch}章全流程完成！耗时 {elapsed:.1f}秒")
    logger.info(f"正文: {CHAPTERS_DIR / f'第{ch:02d}章.md'}")
    logger.info(f"细纲: {OUTLINE_DIR / f'细纲_第{ch:02d}章.md'}")
    logger.info(f"{'='*60}")


if __name__ == "__main__":
    main()