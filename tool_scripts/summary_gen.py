#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
summary_gen.py — 章节摘要生成工具

调用LLM生成100字结构化摘要（新增人物/修为变化/关键事件/新伏笔/已回收伏笔）。
使用 APIClient 的多模型降级能力，摘要追加到 04_版本记录/章节摘要.md。

用法:
    python summary_gen.py --chapter 5 --content-file "02_正文/第05章.md"
    python summary_gen.py --chapter 5 --content-file "02_正文/第05章.md" --output stdout
"""

import argparse
import logging
import sys
from pathlib import Path
from datetime import datetime

# —— 项目根目录 ——
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from novel_agents.api_client import APIClient
from novel_agents.config import load_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("summary_gen")


# ============================================================
# 摘要生成
# ============================================================

def build_summary_prompt(chapter_num: int, content: str) -> str:
    """构建章节摘要生成的 prompt。"""
    body = content[:2500]
    if len(content) > 2800:
        body += "\n...\n" + content[-300:]

    return f"""你是一个小说章节摘要助手。请根据以下章节内容，提取结构化摘要。

## 提取要求
请按以下格式输出5个字段（不确定的字段写"无"）：

### 新增人物
- 姓名+身份（如：小桃·食堂员工、沈孤鸿·实战训练部首席）
（本章没有新出场人物则写"无"）

### 修为变化
- 谁+变化内容（如：林渊·第一阶·失语→钝化加深、秦烈·维持第一阶·失语）
（本章没有修为变化则写"无"）

### 关键事件
1-2句话概括本章核心剧情（50字以内）

### 新伏笔
- 伏笔内容（通过物品/碎片信息暗示，不是直白说明）
（本章没有新伏笔则写"无"）

### 已回收伏笔
- 伏笔内容（本章揭晓/回应的前文伏笔）
（本章没有回收伏笔则写"无"）

## 第{chapter_num}章正文
{body}"""


def generate_summary(
    api_client: APIClient,
    chapter_num: int,
    content: str,
) -> dict:
    """
    生成章节摘要。

    Returns:
        {"success": bool, "summary": str, "model_used": str, "error": str}
    """
    prompt = build_summary_prompt(chapter_num, content)

    model_priority = ["siliconflow_glm", "siliconflow_qwen", "agnes_enterprise"]

    try:
        summary_text, model_used = api_client.call_llm(
            system_prompt="你是一个专业的小说章节摘要助手。请严格按照要求格式输出，不要添加额外内容。",
            user_message=prompt,
            model_priority=model_priority,
            temperature=0.3,
            max_tokens=300,
        )

        summary_text = summary_text.strip()
        # 移除可能的正文标题行
        if summary_text.startswith("#"):
            lines = summary_text.split("\n")
            summary_text = "\n".join(
                line for line in lines
                if not line.strip().startswith("# ")
            ).strip()

        return {
            "success": True,
            "summary": summary_text,
            "model_used": model_used,
            "error": None,
        }

    except Exception as e:
        logger.error(f"摘要生成失败: {e}")
        return {
            "success": False,
            "summary": "",
            "model_used": "",
            "error": str(e),
        }


def append_summary_to_file(chapter_num: int, summary_text: str) -> bool:
    """将摘要追加到 04_版本记录/章节摘要.md。"""
    summary_path = PROJECT_ROOT / "04_版本记录/章节摘要.md"
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    entry = f"## 第{chapter_num:02d}章\n{summary_text}\n\n"

    try:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(entry)
        logger.info(f"第{chapter_num:02d}章摘要已追加到 {summary_path}")
        return True
    except Exception as e:
        logger.error(f"追加摘要失败: {e}")
        return False


# ============================================================
# 主入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="章节摘要生成工具 — 调用LLM生成结构化摘要",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python summary_gen.py --chapter 5 --content-file "02_正文/第05章.md"
  python summary_gen.py --chapter 5 --content-file "02_正文/第05章.md" --output stdout
  python summary_gen.py --chapter 5 --content-file "02_正文/第05章.md" --no-append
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
        "--output", type=str, default="file",
        choices=["file", "stdout", "both"],
        help="输出方式: file (追加到摘要文件), stdout (打印到终端), both (两者)"
    )
    parser.add_argument(
        "--no-append", action="store_true",
        help="不追加到摘要文件（仅输出到终端）"
    )
    parser.add_argument(
        "--project-root", type=str,
        help="项目根目录（默认自动检测）"
    )
    args = parser.parse_args()

    if args.project_root:
        project_root = Path(args.project_root)
    else:
        project_root = PROJECT_ROOT

    print("=" * 60)
    print(f"  章节摘要生成工具 - 第{args.chapter:02d}章")
    print("=" * 60)

    # 读取章节内容
    content_path = Path(args.content_file)
    if not content_path.is_absolute():
        content_path = project_root / args.content_file
    if not content_path.exists():
        print(f"❌ 章节文件不存在: {content_path}")
        sys.exit(1)
    content = content_path.read_text(encoding="utf-8")
    print(f"📖 章节正文: {len(content)}字")

    # 初始化 API 客户端
    print("🔌 初始化 API 客户端...")
    try:
        config = load_config()
        api_client = APIClient(config)
    except SystemExit:
        print("❌ 配置文件不存在，请先配置 novel_agents_config.yaml")
        sys.exit(1)
    except Exception as e:
        print(f"❌ 初始化失败: {e}")
        sys.exit(1)

    # 生成摘要
    print("🤖 调用LLM生成摘要...")
    print(f"   模型优先级: siliconflow_glm → siliconflow_qwen → agnes_enterprise")
    result = generate_summary(api_client, args.chapter, content)

    if result["success"]:
        print(f"✅ 摘要生成成功 | 模型: {result['model_used']}")
        print()

        summary = result["summary"]
        word_count = len(summary.replace("\n", "").replace(" ", ""))

        # 输出到终端
        if args.output in ("stdout", "both") or args.no_append:
            print("─" * 40)
            print(f"## 第{args.chapter:02d}章 摘要 ({word_count}字)")
            print(summary)
            print("─" * 40)

        # 追加到文件
        if not args.no_append and args.output in ("file", "both"):
            success = append_summary_to_file(args.chapter, summary)
            if success:
                print(f"✅ 摘要已追加到 04_版本记录/章节摘要.md")
            else:
                print("❌ 摘要追加失败")
    else:
        print(f"❌ 摘要生成失败: {result['error']}")
        sys.exit(1)

    print("\n✅ 完成")


if __name__ == "__main__":
    main()