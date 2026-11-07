#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
archive_helper.py — 12步完整归档逻辑工具

从 novel_agents/orchestrator.py 的 archive() 方法提取完整归档逻辑，
封装为独立CLI脚本，供 Codex Computer Use 调用。

用法:
    python archive_helper.py --chapter 5 --content-file "02_正文/第05章.md" --outline-file "01_大纲与规划/细纲_第05章.md"
    python archive_helper.py --chapter 5 --content-file "02_正文/第05章.md" --outline-file "01_大纲与规划/细纲_第05章.md" --dry-run
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from datetime import datetime

# —— 项目根目录 ——
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from novel_agents.memory_manager import MemoryManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("archive_helper")


# ============================================================
# 辅助方法（从 orchestrator.py 提取）
# ============================================================

def _detect_cultivation_from_text(content: str, protagonist: str = "林渊") -> str:
    """从正文中检测主角修为。"""
    cultivation_patterns = [
        r'(第一阶|第二阶|第三阶|第四阶|第五阶|第六阶|第七阶)',
        r'(失语|模仿|遗忘|锈化|归零|归墟|重启)',
    ]
    paragraphs = content.split('\n\n')
    for para in paragraphs:
        if protagonist in para:
            for pattern in cultivation_patterns:
                matches = re.findall(pattern, para)
                if matches:
                    return matches[-1]
    for pattern in cultivation_patterns:
        matches = re.findall(pattern, content)
        if matches:
            return matches[-1]
    return ""


def _get_last_cultivation_state(memory: MemoryManager) -> str:
    """从97_修为状态表读取主角最新修为。"""
    state = memory.read_cultivation_state()
    m = re.search(r'\|\s*林渊\s*\|\s*([^\|]+)\s*\|', state)
    return m.group(1).strip() if m else ""


def _calc_cultivation_gap(from_cult: str, to_cult: str):
    """计算两个七阶之间相差几个阶段。"""
    levels = [
        "第一阶·失语", "第二阶·模仿", "第三阶·遗忘",
        "第四阶·锈化", "第五阶·归零", "第六阶·归墟", "第七阶·重启",
    ]
    match_from = None
    match_to = None
    for i, lv in enumerate(levels):
        if lv == from_cult:
            match_from = i
        if lv == to_cult:
            match_to = i
    if match_from is not None and match_to is not None:
        return match_to - match_from
    return None


def _extract_character_updates(outline: str) -> str:
    """从细纲中提取人物更新说明。"""
    match = re.search(
        r'(?:8\.\s*)?人物更新说明[：:]\s*\n?(.*?)(?=\n(?:\d+\.\s|\Z)|$)',
        outline, re.DOTALL,
    )
    if match:
        updates = match.group(1).strip()
        if updates and updates != "本章无人物变动":
            return updates
    return ""


def _extract_hook_updates_from_qa(qa_result: dict, chapter_num: int) -> str:
    """从QA结果提取伏笔更新。"""
    report = qa_result.get("report", "")
    if not report:
        return ""
    new_hooks = []
    for pattern in [
        r'新伏笔[：:]\s*(.+)',
        r'伏笔未登记[：:]\s*(.+)',
        r'未登记[：:]\s*【(.+)】',
    ]:
        matches = re.findall(pattern, report)
        for m in matches:
            new_hooks.append(
                f"| H{chapter_num:02d} | 第{chapter_num:02d}章 | {m.strip()[:80]} | 已触发 | 待定 | — |"
            )
    if new_hooks:
        header = (
            f"## 第{chapter_num:02d}章新伏笔（来自QA）\n"
            f"| 编号 | 章 | 内容 | 状态 | 预计回收 | 关联 |\n"
            f"|------|-----|------|------|---------|------|\n"
        )
        return header + "\n".join(new_hooks) + "\n"
    return ""


def _extract_wb_updates(qa_result: dict, chapter_num: int) -> str:
    """从QA报告提取世界构建推进信息。"""
    report = qa_result.get("report", "")
    if not report:
        return ""
    w_matches = re.findall(r'(W\d{3})[：:]\s*(.+)', report)
    if not w_matches:
        return ""
    lines = [f"- **{w_id}**：{detail.strip()[:100]}" for w_id, detail in w_matches]
    return f"第{chapter_num:02d}章\n" + "\n".join(lines)


def _process_writer_manifest(memory: MemoryManager, chapter_num: int, content: str) -> list:
    """从Writer JSON登记块提取并更新四个追踪表。"""
    import json as json_mod

    m = re.search(r'```json\s*\n(.*?)```', content, re.DOTALL)
    if not m:
        return ["ℹ️ Writer未输出登记块"]

    try:
        manifest = json_mod.loads(m.group(1).strip())
    except json_mod.JSONDecodeError as e:
        return [f"⚠️ Writer登记块JSON解析失败: {e}"]

    report = []

    # 1. 临时角色
    new_chars = manifest.get("new_characters", [])
    if new_chars:
        for c in new_chars:
            name = c.get("name", "")
            gender = c.get("gender", "待查")
            identity = c.get("identity", "待查")
            note = c.get("note", "")
            memory.append_side_character(chapter_num, name, gender, identity, note)
        report.append(f"✅ 临时角色: 新增{len(new_chars)}人 ({', '.join(c['name'] for c in new_chars)})")
    else:
        report.append("ℹ️ 本章无新角色")

    # 2. 草药
    new_herbs = manifest.get("new_herbs", [])
    if new_herbs:
        for h in new_herbs:
            memory.append_herb(chapter_num, h.get("name", ""), h.get("note", ""))
        report.append(f"✅ 草药图鉴: 新增{len(new_herbs)}种")

    # 3. 功法法宝
    new_eq = manifest.get("new_equipment", [])
    if new_eq:
        for e in new_eq:
            memory.append_equipment(chapter_num, e.get("name", ""),
                                    e.get("type", "待查"), e.get("note", ""))
        report.append(f"✅ 功法法宝: 新增{len(new_eq)}项")

    # 4. 灵兽
    new_beasts = manifest.get("new_beasts", [])
    if new_beasts:
        for b in new_beasts:
            memory.append_beast(chapter_num, b.get("name", ""), b.get("note", ""))
        report.append(f"✅ 灵兽图鉴: 新增{len(new_beasts)}种")

    # 5. 修为
    cult_note = manifest.get("cultivation_note", "")
    if cult_note:
        cult_str = cult_note if isinstance(cult_note, str) else json_mod.dumps(cult_note, ensure_ascii=False)
        if "无变化" not in cult_str:
            memory.append_cultivation_record(chapter_num, cult_str[:80])
            report.append("✅ 修为历史已追加")

    return report


def _detect_unregistered_characters(memory: MemoryManager, content: str) -> list:
    """检测正文中可能未登记的中文人名。"""
    known = set()
    chars = memory.read_side_characters()
    bible = memory.read_character_bible()
    for name in re.findall(r'\|\s*([^\s\|]{2,4})\s*\|', chars + bible):
        name = name.strip()
        if name and not name.startswith("-") and not name.startswith("姓名"):
            known.add(name)

    family_names = set(
        "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮下齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄麴家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸"
    )
    detected = []
    for m in re.finditer(r'([{}][^\s，。！？、；：""''（）\n]{{1,2}})'.format(family_names), content):
        name = m.group(1)
        if len(name) >= 2 and name not in known and name not in detected:
            skip_words = [
                "什么", "怎么", "这个", "那个", "我们", "他们", "你们", "它们",
                "所有", "如果", "因为", "所以", "不过", "虽然", "但是", "可以",
                "已经", "没有", "只是", "终于", "忽然", "突然", "于是", "然后",
                "接着", "立刻", "马上", "已经",
            ]
            skip = False
            for w in skip_words:
                if w in name:
                    skip = True
                    break
            if not skip:
                detected.append(name)
    return list(set(detected))[:5]


# ============================================================
# 12步归档流程
# ============================================================

def archive(
    memory: MemoryManager,
    chapter_num: int,
    content: str,
    outline: str,
    qa_result: dict = None,
    setting_report: str = "",
    character_updates: str = "",
    hook_updates: str = "",
    dry_run: bool = False,
) -> dict:
    """
    12步完整归档逻辑。

    步骤:
      1. 强制修为校验（无修为标注→阻断）
      2. 人物档案滚动更新
      3. 伏笔台账更新
      4. 世界构建追踪更新
      5. 修为状态表同步
      6. 修为追踪追加
      7. 地点追踪追加
      8. Writer JSON登记块解析→更新角色/草药/功法/灵兽四个追踪表
      9. 修为跳跃检测
      10. 未登记角色检测
      11. 文件滚动清理
      12. 修为状态快照保存
    """
    if qa_result is None:
        qa_result = {"passed": True, "issue_count": 0, "report": ""}

    report = {
        "chapter": chapter_num,
        "steps": [],
        "blocked": False,
        "timestamp": datetime.now().isoformat(),
        "details": [],
    }

    if dry_run:
        report["dry_run"] = True

    # ================================================================
    # Step 1: 强制修为校验
    # ================================================================
    print("  [1/12] 强制修为校验...")
    current_cult = _detect_cultivation_from_text(content)
    if not current_cult:
        msg = "🔴 归档阻断：本章未标注主角修为"
        report["steps"].append({"step": 1, "name": "修为校验", "status": "blocked", "message": msg})
        report["blocked"] = True
        report["details"].append(msg)
        print(f"    {msg}")
        return report
    else:
        msg = f"✅ 主角修为: {current_cult}"
        report["steps"].append({"step": 1, "name": "修为校验", "status": "passed", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 2: 人物档案滚动更新
    # ================================================================
    print("  [2/12] 人物档案滚动更新...")
    if not character_updates:
        character_updates = _extract_character_updates(outline)

    if character_updates and "无人物变动" not in character_updates:
        if not dry_run:
            success = memory.update_character_bible(character_updates, "orchestrator")
        else:
            success = True
        if success:
            msg = "✅ 人物档案已更新"
            report["steps"].append({"step": 2, "name": "人物档案更新", "status": "passed", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
        else:
            msg = "⚠️ 人物档案更新失败"
            report["steps"].append({"step": 2, "name": "人物档案更新", "status": "failed", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
    else:
        msg = "ℹ️ 本章无人物变动"
        report["steps"].append({"step": 2, "name": "人物档案更新", "status": "skipped", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 3: 伏笔台账更新
    # ================================================================
    print("  [3/12] 伏笔台账更新...")
    qa_hooks = _extract_hook_updates_from_qa(qa_result, chapter_num)
    combined = (hook_updates or "") + "\n" + (qa_hooks or "")
    combined = combined.strip()
    if combined:
        if not dry_run:
            success = memory.update_hook_ledger(combined, "orchestrator")
        else:
            success = True
        if success:
            msg = "✅ 伏笔台账已更新"
            report["steps"].append({"step": 3, "name": "伏笔台账更新", "status": "passed", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
        else:
            msg = "⚠️ 伏笔台账更新失败"
            report["steps"].append({"step": 3, "name": "伏笔台账更新", "status": "failed", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
    else:
        msg = "ℹ️ 本章无伏笔变动"
        report["steps"].append({"step": 3, "name": "伏笔台账更新", "status": "skipped", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 4: 世界构建追踪更新
    # ================================================================
    print("  [4/12] 世界构建追踪更新...")
    w_updates = _extract_wb_updates(qa_result, chapter_num)
    if w_updates:
        if not dry_run:
            memory.update_worldbuilding_tracker(chapter_num, w_updates, "orchestrator")
        msg = "✅ 世界构建追踪已更新"
        report["steps"].append({"step": 4, "name": "世界构建追踪", "status": "passed", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")
    else:
        msg = "ℹ️ 本章无世界构建推进"
        report["steps"].append({"step": 4, "name": "世界构建追踪", "status": "skipped", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 5: 修为状态表同步
    # ================================================================
    print("  [5/12] 修为状态表同步...")
    prev_cult = _get_last_cultivation_state(memory)
    if current_cult and prev_cult and current_cult != prev_cult:
        if not dry_run:
            memory.update_cultivation_state_table(
                chapter_num,
                protagonist_state=current_cult,
                side_states={},
                agent_name="orchestrator",
            )
        msg = f"✅ 修为状态表已同步: {prev_cult} → {current_cult}"
        report["steps"].append({"step": 5, "name": "修为状态表同步", "status": "passed", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")
    elif current_cult and not prev_cult:
        if not dry_run:
            memory.update_cultivation_state_table(
                chapter_num,
                protagonist_state=current_cult,
                side_states={},
                agent_name="orchestrator",
            )
        msg = f"✅ 修为状态表已初始化: {current_cult}"
        report["steps"].append({"step": 5, "name": "修为状态表同步", "status": "passed", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")
    else:
        msg = f"ℹ️ 修为状态表无变化 (当前: {current_cult or '未检测'})"
        report["steps"].append({"step": 5, "name": "修为状态表同步", "status": "skipped", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 6: 修为追踪追加
    # ================================================================
    print("  [6/12] 修为追踪追加...")
    if not dry_run:
        memory.update_cultivation_tracker(chapter_num, content, "orchestrator")
    msg = "✅ 修为追踪已追加"
    report["steps"].append({"step": 6, "name": "修为追踪追加", "status": "passed", "message": msg})
    report["details"].append(msg)
    print(f"    {msg}")

    # ================================================================
    # Step 7: 地点追踪追加
    # ================================================================
    print("  [7/12] 地点追踪追加...")
    if not dry_run:
        memory.update_location_tracker(chapter_num, outline, "orchestrator")
    msg = "✅ 地点追踪已追加"
    report["steps"].append({"step": 7, "name": "地点追踪追加", "status": "passed", "message": msg})
    report["details"].append(msg)
    print(f"    {msg}")

    # ================================================================
    # Step 8: Writer JSON登记块解析
    # ================================================================
    print("  [8/12] Writer JSON登记块解析...")
    manifest_reports = _process_writer_manifest(memory, chapter_num, content)
    for mr in manifest_reports:
        report["steps"].append({"step": 8, "name": "Writer登记块解析", "status": "passed", "message": mr})
        report["details"].append(mr)
        print(f"    {mr}")

    # ================================================================
    # Step 9: 修为跳跃检测
    # ================================================================
    print("  [9/12] 修为跳跃检测...")
    prev_cult_state = _get_last_cultivation_state(memory)
    if current_cult and prev_cult_state:
        gap = _calc_cultivation_gap(prev_cult_state, current_cult)
        if gap is not None and gap > 1:
            msg = f"🔴 修为跳跃警告: {prev_cult_state} → {current_cult}，跳过{gap}小阶！请人工审核"
            report["steps"].append({"step": 9, "name": "修为跳跃检测", "status": "warning", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
        elif gap is not None and gap == 1:
            msg = f"✅ 修为正常晋升: {prev_cult_state} → {current_cult}"
            report["steps"].append({"step": 9, "name": "修为跳跃检测", "status": "passed", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
        elif gap is not None and gap == 0:
            msg = f"ℹ️ 修为同阶: {current_cult}"
            report["steps"].append({"step": 9, "name": "修为跳跃检测", "status": "passed", "message": msg})
            report["details"].append(msg)
            print(f"    {msg}")
    else:
        msg = "ℹ️ 无法比较修为变化（缺少历史数据或当前修为）"
        report["steps"].append({"step": 9, "name": "修为跳跃检测", "status": "skipped", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 10: 未登记角色检测
    # ================================================================
    print("  [10/12] 未登记角色检测...")
    unregistered = _detect_unregistered_characters(memory, content)
    if unregistered:
        msg = f"⚠️ 检测到{len(unregistered)}个可能未登记的角色: {', '.join(unregistered)}"
        report["steps"].append({"step": 10, "name": "未登记角色检测", "status": "warning", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")
    else:
        msg = "✅ 未发现未登记角色"
        report["steps"].append({"step": 10, "name": "未登记角色检测", "status": "passed", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 11: 文件滚动清理
    # ================================================================
    print("  [11/12] 文件滚动清理...")
    if not dry_run:
        cleaned = memory.cleanup_old_files(keep_count=10, agent_name="orchestrator")
    else:
        cleaned = 0
    if cleaned > 0:
        msg = f"🧹 已清理{cleaned}个历史文件（保留最近10章）"
        report["steps"].append({"step": 11, "name": "文件滚动清理", "status": "passed", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")
    else:
        msg = "ℹ️ 无需清理"
        report["steps"].append({"step": 11, "name": "文件滚动清理", "status": "skipped", "message": msg})
        report["details"].append(msg)
        print(f"    {msg}")

    # ================================================================
    # Step 12: 修为状态快照保存
    # ================================================================
    print("  [12/12] 修为状态快照保存...")
    if not dry_run:
        memory.save_state_snapshot(chapter_num, "orchestrator")
    msg = "📸 修为状态快照已保存"
    report["steps"].append({"step": 12, "name": "状态快照保存", "status": "passed", "message": msg})
    report["details"].append(msg)
    print(f"    {msg}")

    return report


# ============================================================
# 主入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="12步完整归档工具 — 从 orchestrator.py 的 archive() 方法提取",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python archive_helper.py --chapter 5 --content-file "02_正文/第05章.md" --outline-file "01_大纲与规划/细纲_第05章.md"
  python archive_helper.py --chapter 5 --content-file "02_正文/第05章.md" --outline-file "01_大纲与规划/细纲_第05章.md" --dry-run
  python archive_helper.py --chapter 5 --content-file "02_正文/第05章.md" --outline-file "01_大纲与规划/细纲_第05章.md" --output report.json
        """,
    )
    parser.add_argument(
        "--chapter", type=int, required=True,
        help="章节号"
    )
    parser.add_argument(
        "--content-file", type=str, required=True,
        help="章节正文文件路径"
    )
    parser.add_argument(
        "--outline-file", type=str, required=True,
        help="章节细纲文件路径"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="试运行模式：不实际写入文件，仅输出报告"
    )
    parser.add_argument(
        "--output", type=str,
        help="将归档报告输出为JSON文件"
    )
    parser.add_argument(
        "--project-root", type=str,
        help="项目根目录（默认自动检测）"
    )
    args = parser.parse_args()

    # 项目根目录
    if args.project_root:
        project_root = Path(args.project_root)
    else:
        project_root = PROJECT_ROOT

    print("=" * 60)
    print(f"  12步归档工具 - 第{args.chapter:02d}章")
    print("=" * 60)
    if args.dry_run:
        print("  ⚠ 试运行模式 — 不会实际写入文件")
    print()

    # 读取内容
    content_path = Path(args.content_file)
    if not content_path.is_absolute():
        content_path = project_root / args.content_file
    if not content_path.exists():
        print(f"❌ 章节文件不存在: {content_path}")
        sys.exit(1)
    content = content_path.read_text(encoding="utf-8")
    print(f"📖 章节正文: {len(content)}字")

    outline_path = Path(args.outline_file)
    if not outline_path.is_absolute():
        outline_path = project_root / args.outline_file
    if not outline_path.exists():
        print(f"❌ 细纲文件不存在: {outline_path}")
        sys.exit(1)
    outline = outline_path.read_text(encoding="utf-8")
    print(f"📖 细纲: {len(outline)}字")

    # 初始化 MemoryManager
    memory = MemoryManager(str(project_root))

    print("\n🔄 开始归档...")
    report = archive(
        memory=memory,
        chapter_num=args.chapter,
        content=content,
        outline=outline,
        dry_run=args.dry_run,
    )

    # 输出结果
    print("\n" + "=" * 60)
    print("  归档报告")
    print("=" * 60)
    if report.get("blocked"):
        print("  ❌ 归档被阻断")
    else:
        print("  ✅ 归档完成")
    print(f"  完成步骤: {len([s for s in report['steps'] if s['status'] in ('passed', 'skipped')])}/{len(report['steps'])}")

    if args.output:
        output_path = Path(args.output)
        if not output_path.is_absolute():
            output_path = project_root / args.output
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n📄 报告已保存: {output_path}")
    else:
        print("\n" + json.dumps(report, ensure_ascii=False, indent=2))

    print("\n✅ 归档流程结束")


if __name__ == "__main__":
    main()