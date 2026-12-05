"""统一 AI 会话服务（借鉴马良 session：读全书 + 写逐条确认 + 可撤销）。

设计：
- 材料确定性装配（复用 production.assemble_context），不靠 AI 自觉读什么
- LLM 回复里解析 <<PROPOSE>> 块 → 存成待确认的 proposed（不自动落盘）
- 人点确认 → 写前备份 → 写文件 → 记 ChatRevert（可撤销）
- 撤销 → 从备份还原 → 标记 reverted（留痕）

T1：所有写操作必须人逐条确认；AI 只在 proposed 里提方案。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from server.services import llm_service

# 写操作白名单（op → 允许的目录前缀）
WRITE_OPS: dict[str, tuple[str, ...]] = {
    "write_chapter": ("chapters/",),
    "write_outline": ("outlines/",),
    "write_asset": ("canon/", "assets/"),
}

PROPOSE_RE = re.compile(r"<<PROPOSE>>\s*(.*?)\s*<<END>>", re.S)
TOOL_RE = re.compile(r"<<TOOL>>\s*(.*?)\s*<<END>>", re.S)

# 会话可调用的工具（对应现有后端能力，不重造）
CHAT_TOOLS: dict[str, str] = {
    "continue_chapter": "光标级定向续写（6 意图 + 多候选）",
    "generate_chapter": "整章生成草稿（含 LLM 质检 + engine 机检）",
    "check_chapter": "当前章写作诊断（机检闸门）",
}


def parse_tool_call(text: str) -> tuple[str, dict | None]:
    """从回复里剥出 TOOL 调用标记，返回 (干净正文, tool 调用 dict)。

    tool 形如 {"name":"continue_chapter","intent":"conflict"}。
    解析失败/未知工具名返回 None，不静默执行。
    """
    found: list[dict] = []

    def _sub(m: re.Match) -> str:
        parsed = llm_service.parse_json_loose(m.group(1).strip())
        if isinstance(parsed, dict) and parsed.get("name") in CHAT_TOOLS:
            found.append(parsed)
        return ""

    clean = TOOL_RE.sub(_sub, text).strip()
    return clean, (found[0] if found else None)


def parse_proposals(text: str) -> tuple[str, list[dict[str, str]]]:
    """从回复里剥出 PROPOSE 块，返回 (干净正文, 提议列表)。解析失败不静默。"""
    proposals: list[dict[str, str]] = []
    clean = text

    def _sub(m: re.Match) -> str:
        raw = m.group(1).strip()
        parsed = llm_service.parse_json_loose(raw)
        if isinstance(parsed, dict) and parsed.get("op") in WRITE_OPS:
            proposals.append(
                {
                    "op": str(parsed["op"]),
                    "target": str(parsed.get("target") or ""),
                    "content": str(parsed.get("content") or ""),
                    "reason": str(parsed.get("reason") or "")[:300],
                }
            )
        return ""  # 从正文里移除 PROPOSE 块

    clean = PROPOSE_RE.sub(_sub, clean).strip()
    return clean, proposals


def _canonical_card_target(target: str) -> str:
    """把 AI 常见错路径规范到装配器唯一读取的章纲卡位置。

    只处理章纲卡，不碰总纲/卷纲/细纲：
      outlines/第01章章纲.md
      outlines/第1章.md
      outlines/章纲卡/第01章.md
    → outlines/02_章纲卡/第01章.md
    """
    t = target.replace("\\", "/").lstrip("/")
    if not t.startswith("outlines/"):
        return target
    if t.startswith("outlines/02_章纲卡/"):
        m = re.match(r"^outlines/02_章纲卡/第0*(\d+)章(?:章纲卡?|章纲)?\.md$", t)
        return f"outlines/02_章纲卡/第{int(m.group(1)):02d}章.md" if m else target
    m = re.match(r"^outlines/(?:章纲卡/)?第0*(\d+)章(?:章纲卡?|章纲)?\.md$", t)
    if m:
        return f"outlines/02_章纲卡/第{int(m.group(1)):02d}章.md"
    return target


def normalize_proposal(p: dict[str, str]) -> dict[str, str]:
    """返回带规范化 target 的提议；发生改动时保留原路径供确认卡展示。"""
    if p.get("op") != "write_outline":
        return p
    target = str(p.get("target") or "")
    fixed = _canonical_card_target(target)
    if fixed == target:
        return p
    out = dict(p)
    out["target"] = fixed
    out["normalized_from"] = target
    out["note"] = f"章纲卡路径已规范化：{target} → {fixed}"
    return out


def validate_proposal(
    p: dict[str, str], available_paths: set[str], book_root: Path | None = None
) -> tuple[bool, str]:
    """机器校验提议：op 合法 / target 在白名单目录 / 已存在文件必须在已挂载材料里 / content 非空。"""
    op = p.get("op", "")
    target = p.get("target", "")
    if op not in WRITE_OPS:
        return False, f"非法操作：{op}"
    if not target.startswith(WRITE_OPS[op]):
        return False, f"目标路径不在 {op} 允许目录：{target}"
    if ".." in target or target.startswith("/"):
        return False, f"目标路径不合法：{target}"
    # 允许“新建”未挂载的文件（0→1 写设定/章纲），但不许静默覆盖已存在且未挂载的文件。
    exists = bool(book_root and (book_root / target).is_file())
    if available_paths and target not in available_paths and exists:
        return False, f"目标不在已挂载材料里（不许改未挂载的文件）：{target}"
    if not p.get("content", "").strip():
        return False, "提议内容为空"
    return True, ""


def build_system_prompt(book_title: str, materials_text: str, history_hint: str) -> str:
    from server.prompting.registry import get_prompt

    return get_prompt("chat_system").render(
        book_title=book_title,
        materials=materials_text or "（未挂载材料）",
        history_hint=history_hint or "（新会话）",
    )


def materials_to_text(materials: dict[str, Any], ctx: dict | None = None) -> tuple[str, set[str]]:
    """把会话挂载的 materials + 装配上下文拼成可读文本，并收集可用路径。"""
    lines: list[str] = []
    paths: set[str] = set()

    if ctx and ctx.get("parts"):
        for part in ctx["parts"]:
            if part.get("missing"):
                continue
            lines.append(f"### {part['label']}（来源：{part['source']}）")
            lines.append(part["text"][:6000])  # 单件截断防超预算
            # source 可能是 "canon/xxx + canon/yyy"，拆出真实路径
            for seg in str(part.get("source") or "").split("+"):
                seg = seg.strip().split(" ")[0]
                if "/" in seg:
                    paths.add(seg)

    # 作者额外挂的文件路径（如明确指定某章纲）
    for p in (materials.get("paths") or []):
        if isinstance(p, str) and p:
            paths.add(p)
            lines.append(f"### 作者指定材料：{p}")

    chapter = materials.get("chapter")
    if chapter:
        lines.append(f"### 当前章节：第 {chapter} 章")

    # 当前章正文（供对话式修改）
    draft = materials.get("draft_text")
    if draft:
        rel = f"chapters/第{int(chapter):02d}章.md" if chapter else "chapters/第01章.md"
        lines.append(f"### 当前草稿（{rel}，含未保存修改）")
        lines.append(str(draft)[:12000])
        paths.add(rel)

    return "\n\n".join(lines), paths
