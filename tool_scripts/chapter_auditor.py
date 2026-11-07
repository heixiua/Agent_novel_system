"""
章节审计Agent — 逐行追问逻辑漏洞、人设矛盾、叙事问题

用法：
    py tool_scripts/chapter_auditor.py --chapter 1
    py tool_scripts/chapter_auditor.py --chapter 1 --output audit_report.json

审计维度：
    P0: 逻辑漏洞（人物行为不合理、因果关系断裂、时间线矛盾）
    P1: 人设矛盾（角色言行不符合设定、出场人物错误）
    P2: 叙事质量（AI模板句、感官细节不足、节奏问题）
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
CHAPTERS_DIR = bc.chapters_dir()
OUTLINE_DIR = bc.outline_dir()
API_CALL_SCRIPT = PROJECT_ROOT / "tool_scripts" / "codex_api_call.py"
PYTHON_EXE = sys.executable

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("chapter_auditor")


def read_chapter(chapter_num: int) -> str:
    """读取章节正文"""
    path = CHAPTERS_DIR / f"第{chapter_num:02d}章.md"
    if not path.exists():
        raise FileNotFoundError(f"章节文件不存在: {path}")
    return path.read_text(encoding="utf-8")


def read_outline(chapter_num: int) -> str:
    """读取对应细纲"""
    path = OUTLINE_DIR / f"细纲_第{chapter_num:02d}章.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def read_zonggang() -> str:
    """读取总纲（世界观设定文档）。

    2026-11 修：原来硬编码 PROJECT_ROOT / "worldbuilding_output"，
    那个目录多书化后已归档到 _legacy，于是审计拿不到世界观，
    「是否违背世界观」这一项等于没查。现在走 book_context。
    """
    return bc.load_worldview()


def run_audit(chapter_num: int, chapter_text: str, outline_text: str, zonggang_text: str) -> dict:
    """调用LLM进行审计"""

    # 提取总纲中当前章节的约束
    chapter_constraints = ""
    if zonggang_text:
        # 提取出场人物表和禁止出场表
        chapter_constraints = zonggang_text[:3000]

    prompt = f"""你是一个不留情面的章节审计员。你的工作只有一个：逐段逐句找出本章的所有问题。

## 审计对象
第{chapter_num}章正文。

## 对照材料
细纲（本章应该写成什么样）：
{outline_text[:2000]}

总纲约束（本章必须遵守的规则）：
{chapter_constraints}

## 审计规则

### P0 级 — 逻辑漏洞（必须发现）
逐句检查以下问题，每个问题必须给出具体行号和原文引用：
1. 人物行为是否合理？——角色的每个行动是否有动机？有没有"为了剧情需要"强行做的行为？
2. 因果关系是否断裂？——A导致B，B导致C，中间是否有跳跃？
3. 时间线是否有矛盾？——同一场景内时间是否前后一致？动作完成时间是否合理？
4. 对话是否有"偷听"漏洞？——角色是否知道他们不应该知道的事？
5. 场景转换是否突兀？——从一个场景跳到另一个场景，中间是否有过渡？
6. 信息交代是否生硬？——是否有"说明书式"的旁白解释？

### P1 级 — 人设矛盾（必须发现）
1. 出场人物是否与总纲一致？——总纲禁止出场的人是否出现了？
2. 人物言行是否符合设定？——角色说的话、做的事是否符合其性格和身份？
3. 人物关系是否正确？——角色之间的称呼、关系是否前后一致？

### P2 级 — 叙事质量（可发现，不合格强制打回重写）
1. 是否大量使用直白心理概括旁白？——比如「林渊心中猛地一缩」「他感到绝望」，所有情绪必须通过动作/感官外化，否则违规。
2. 是否直接对话揭秘伏笔/世界观？——比如「你母亲不是意外死亡，她发现了神骨秘密」，所有秘密只允许通过碎片线索暗示，直白揭秘违规。
3. 是否缺失延续性感官/道具锚点？——本章是否没有延续糖纸/虎口伤疤/豆浆等前文核心意象，完全丢掉前两章情绪主线？
4. 是否出现AI模板句？——"心口猛地一缩"「心中一震」「面色惨白」「嘴角勾起一抹弧度」「眼底闪过一丝异色」「眸光幽深」「空气瞬间凝固」，这些都是模板句，违规。
5. 节奏是否有快慢变化？——紧张冲突场景是否用了长句？日常舒缓场景是否用了短句？长短句混乱违规。
6. 感官描写是否达到要求？——每段至少一个感官锚点，全文至少10个，过少违规。

## 输出格式

严格按以下JSON格式输出，不要有任何额外文字：

```json
{{
  "chapter": {chapter_num},
  "passed": true/false,
  "p0_issues": [
    {{
      "line": 行号,
      "quote": "原文引用",
      "problem": "问题描述",
      "severity": "P0",
      "fix_suggestion": "修复建议"
    }}
  ],
  "p1_issues": [...],
  "p2_issues": [...],
  "overall_assessment": "一句话总结本章最大问题"
}}
```

## 审计要求
- 不要放过任何可疑之处。宁可多报，不可漏报。
- 每个问题必须有具体行号和原文引用。
- 如果某类问题没有发现，对应数组留空[]。
- 如果有任何P0或P1问题，passed必须为false。

---

## 正文（逐段审计）

{chapter_text}"""

    cmd = [
        PYTHON_EXE,
        str(API_CALL_SCRIPT),
        "--agent", "auditor",
        "--prompt", prompt,
        "--max-tokens", "4096",
        "--temperature", "0.3",
        "--json",
    ]

    logger.info(f"  正在审计第{chapter_num}章...")
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(PROJECT_ROOT), timeout=360)

    if result.returncode != 0:
        logger.error(f"  审计调用失败: {result.stderr[:300]}")
        return {"chapter": chapter_num, "passed": False, "error": result.stderr[:300]}

    try:
        content = json.loads(result.stdout).get("content", result.stdout)
        # 尝试解析JSON
        # 清理可能的markdown代码块
        if isinstance(content, str):
            content = content.strip()
            if content.startswith("```"):
                content = content.split("\n", 1)[1] if "\n" in content else content[3:]
                if content.endswith("```"):
                    content = content[:-3]
            report = json.loads(content)
        else:
            report = content
        return report
    except json.JSONDecodeError:
        raw = result.stdout.strip()
        logger.warning(f"  审计输出非JSON格式，返回原始文本")
        return {"chapter": chapter_num, "passed": None, "raw_output": raw[:2000]}


def print_report(report: dict):
    """打印审计报告"""
    print(f"\n{'='*60}")
    print(f"  第{report.get('chapter', '?')}章 审计报告")
    print(f"{'='*60}")

    if report.get("error"):
        print(f"  ❌ 审计失败: {report['error']}")
        return

    passed = report.get("passed")
    if passed is True:
        print(f"  ✅ 通过 — 未发现P0/P1问题")
    elif passed is False:
        print(f"  ❌ 未通过")
    else:
        print(f"  ⚠️ 审计结果无法解析")

    for level, label in [("p0_issues", "P0 逻辑漏洞"), ("p1_issues", "P1 人设矛盾"), ("p2_issues", "P2 叙事质量")]:
        issues = report.get(level, [])
        if issues:
            print(f"\n  [{label}] ({len(issues)}个)")
            for i, issue in enumerate(issues, 1):
                print(f"    {i}. L{issue.get('line', '?')}: {issue.get('problem', '')}")
                if issue.get("quote"):
                    print(f"       原文: {issue['quote'][:80]}")
                if issue.get("fix_suggestion"):
                    print(f"       修复: {issue['fix_suggestion'][:80]}")

    assessment = report.get("overall_assessment", "")
    if assessment:
        print(f"\n  总结: {assessment}")

    print(f"{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="章节审计Agent")
    parser.add_argument("--chapter", "-c", type=int, required=True, help="章节号")
    parser.add_argument("--output", "-o", type=str, help="审计报告输出路径")
    args = parser.parse_args()

    ch = args.chapter

    # 读取章节
    chapter_text = read_chapter(ch)
    logger.info(f"  已读取第{ch}章 ({len(chapter_text)}字符)")

    # 读取对照材料
    outline_text = read_outline(ch)
    zonggang_text = read_zonggang()

    # 运行审计
    report = run_audit(ch, chapter_text, outline_text, zonggang_text)

    # 打印报告
    print_report(report)

    # 保存报告
    output_path = args.output or str(PROJECT_ROOT / "03_报告与日志" / f"audit_report_ch{ch:02d}.json")
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"  审计报告已保存: {output_path}")


if __name__ == "__main__":
    main()