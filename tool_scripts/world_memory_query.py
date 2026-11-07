"""
世界状态记忆查询系统 — 为 Codex 生成章节提供长记忆上下文

v2.0：改为调用 memory_api（SQLite事实库 + Chroma向量检索），不再依赖 Neo4j 和全文扫描。

用法：
    python world_memory_query.py --chapter 23 --compact   # 精简版(适合作为prompt前缀)
    python world_memory_query.py --chapter 23             # 完整版
    python world_memory_query.py --init                   # 初始化记忆库
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
STYLE_LOCKS_DIR = bc.style_locks_dir()
OUTLINE_DIR = bc.outline_dir()


def _load_foreshadows() -> list:
    """伏笔清单：优先读追踪库（tracking_db，已含按书键控），
    失败才回退到书层 rules.json 的 foreshadow_seed（新书尚无追踪库时）。"""
    import sqlite3
    tp = bc.tracking_db_path()
    if tp.exists():
        conn = sqlite3.connect(tp)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT id, content, status, planted_chapter "
                "FROM foreshadows WHERE status NOT IN ('resolved','abandoned') "
                "ORDER BY planted_chapter").fetchall()
            if rows:
                return [{"id": r["id"], "content": r["content"],
                         "status": r["status"],
                         "first_chapter": r["planted_chapter"] or 0} for r in rows]
        except sqlite3.OperationalError:
            pass
        finally:
            conn.close()
    return bc.load_rules().get("foreshadow_seed", []) or []


def _get_memory():
    """懒加载 memory_api（路径全部走 book_context，按书隔离）"""
    from memory_api import MemoryAPI
    return MemoryAPI(str(bc.facts_db_path()), str(bc.chroma_path()))


def read_mirofish_report():
    """读取最新的 MiroFish 推演报告"""
    report_dir = OUTLINE_DIR / "卷一沙盘推演报告"
    if report_dir.exists():
        report_path = report_dir / "full_report.md"
        if report_path.exists():
            return report_path.read_text(encoding="utf-8")[:3000]
    return None


def load_core_image() -> str:
    """加载全文统一情绪意象库"""
    path = STYLE_LOCKS_DIR / "core_image.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def load_character_actions() -> str:
    """加载人物专属微动作/语气库"""
    path = STYLE_LOCKS_DIR / "character_action.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def load_world_unlocked() -> str:
    """加载卷级渐进设定解锁追踪（仅返回'尚未解锁'部分，作为禁止提前揭露的约束）

    ⚠️ 文件约定：world_unlocked.md 中「## 尚未解锁的设定」必须是最后一个 ## 小节。
    未写章节的剧情计划放 书库/.../卷一_第6-10章_后续计划.md，不得混入本文件
    （2026-11 修复：旧版本文件里混入过第6-10章废稿剧情，导致 Writer 照抄剧本）。
    """
    path = STYLE_LOCKS_DIR / "world_unlocked.md"
    if path.exists():
        content = path.read_text(encoding="utf-8")
        # 只取"尚未解锁"小节：先锚定标题行，再截到下一个 ## 标题（或文件末尾）
        match = re.search(r'## 尚未解锁的设定[^\n]*\n(.*?)(?=\n## |\Z)', content, re.DOTALL)
        if match:
            return "## 尚未解锁的设定" + "\n" + match.group(1).strip()
    return ""


def build_world_context(chapter_num: int, compact: bool = False) -> str:
    """构建世界状态上下文，作为 Codex 的 prompt 前缀"""
    memory = _get_memory()

    # 1. 从记忆库获取核心上下文
    memory_context = memory.get_world_context(chapter_num)

    # 2. MiroFish 推演结果
    mirofish_report = read_mirofish_report()

    if compact:
        return _build_compact_context(chapter_num, memory_context, mirofish_report)
    else:
        return _build_full_context(chapter_num, memory_context, mirofish_report)


def _build_compact_context(chapter_num, memory_context, mirofish_report):
    """精简版 — 适合放入 prompt，含分层权重标记（豆包建议：防止Lost in the Middle）"""
    lines = []
    lines.append(f"【最高权重·全局固定设定 — 写第{chapter_num}章前必读，以下内容绝对不可违反】\n")

    # 🔴 改造4：注入全文统一意象库 + 人物行为库（最高权重，不可违反）
    core_image = load_core_image()
    char_actions = load_character_actions()
    if core_image:
        lines.append("## 🔴【最高权重·全文情绪意象库 — 每章取2-4种，禁止章首章尾打卡式使用】")
        lines.append(core_image)
        lines.append("")
    if char_actions:
        lines.append("## 🔴【最高权重·人物微动作/语气锁死库 — 全程统一，禁止OOC】")
        lines.append(char_actions)
        lines.append("")

    # 🔴 改造5：注入尚未解锁的设定（反向约束，禁止提前揭露）
    world_unlocked = load_world_unlocked()
    if world_unlocked:
        lines.append("## 🔴【最高权重·禁止提前揭露的设定 — 以下内容在当前章节中绝对不能出现】")
        lines.append(world_unlocked)
        lines.append("")

    # 记忆库上下文（人物境界/关系/事件/物品/P0铁律）
    lines.append(memory_context)
    lines.append("")

    # 伏笔
    lines.append("## 【高权重·当前伏笔清单（不可遗忘，不可重复触发已回收伏笔）】")
    for f in _load_foreshadows():
        lines.append(f"- [{f['status']}] {f['content']}（第{f['first_chapter']}章起）")
    lines.append("")

    # MiroFish 推演摘要
    if mirofish_report:
        lines.append("## 【中权重·卷一沙盘推演约束（参考素材，不可违背硬性规则）】")
        for line in mirofish_report.split("\n"):
            if any(kw in line for kw in ["内鬼", "渗透", "记忆", "皇子", "玉佩", "归墟", "夺嫡", "神骨", "钝化", "稳定剂", "清理"]):
                if line.strip().startswith("-") or line.strip().startswith("*"):
                    lines.append(line.strip())
                elif len(line.strip()) > 20:
                    lines.append(f"- {line.strip()[:100]}")
        lines.append("")

    lines.append("---")
    lines.append(f"【低权重·本章写作目标】以上为记忆系统注入的上下文。请在写第{chapter_num}章时优先遵守高权重区块信息，低权重区块仅作参考。")

    return "\n".join(lines)


def _build_full_context(chapter_num, memory_context, mirofish_report):
    """完整版 — 详细输出"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"  {bc.active_book()} 世界状态报告 — 第{chapter_num}章前")
    lines.append(f"  生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("=" * 60)

    lines.append("\n## 记忆库状态")
    lines.append(memory_context)

    lines.append("\n## 伏笔追踪")
    for f in _load_foreshadows():
        lines.append(f"  [{f['status']}] {f['content']}（第{f['first_chapter']}章）")

    lines.append("\n## MiroFish 卷一推演约束")
    if mirofish_report:
        lines.append(f"  报告长度：{len(mirofish_report)}字")
    else:
        lines.append("  未找到推演报告")

    lines.append("\n" + "=" * 60)
    return "\n".join(lines)


# ============================================================================
# CLI
# ============================================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="九曲锈河世界状态记忆查询")
    parser.add_argument("--chapter", type=int, help="目标章节号")
    parser.add_argument("--compact", action="store_true", help="精简输出（适合作为prompt前缀）")
    parser.add_argument("--init", action="store_true", help="初始化记忆库")
    args = parser.parse_args()

    if args.init:
        memory = _get_memory()
        memory.init_from_settings()
        print("记忆库初始化完成")
        sys.exit(0)

    chapter = args.chapter or 1
    context = build_world_context(chapter, compact=args.compact)
    print(context)