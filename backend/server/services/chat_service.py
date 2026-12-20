"""统一 AI 会话服务（参考旧稿 session：读全书 + 写逐条确认 + 可撤销）。

设计：
- 材料确定性装配（复用 production.assemble_context），不靠 AI 自觉读什么
- LLM 回复里解析 <<PROPOSE>> 块 → 存成待确认的 proposed（不自动落盘）
- 人点确认 → 写前备份 → 写文件 → 记 ChatRevert（可撤销）
- 撤销 → 从备份还原 → 标记 reverted（留痕）

T1：所有写操作必须人逐条确认；AI 只在 proposed 里提方案。
"""
from __future__ import annotations

import hashlib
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

# 正式卡与待确认清单是结构化真源：只允许 promote_entity / 设定页单卡编辑写，
# 不许对话整份覆写（否则一句话就能绕过"先待确认、人审提升"）。
FORMAL_CARD_TARGETS = {
    "canon/characters.json",
    "canon/locations.json",
    "canon/items.json",
    "canon/待确认实体.json",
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


def parse_proposals(text: str) -> tuple[str, list[dict[str, str]], list[str]]:
    """从回复里剥出 PROPOSE 块，返回 (干净正文, 提议列表, 解析错误列表)。

    解析失败不静默（P2-04）：每个无法解析成 JSON 对象、或 op 不在白名单的
    PROPOSE 块都记一条错误，含原始片段前 200 字；未闭合（缺 <<END>>）的
    <<PROPOSE>> 同样记错误，不允许原样留在正文里被当成普通文本忽略。
    """
    proposals: list[dict[str, str]] = []
    errors: list[str] = []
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
        snippet = raw[:200]
        if not isinstance(parsed, dict):
            errors.append(f"PROPOSE 块不是可解析的 JSON 对象：{snippet}")
        else:
            errors.append(f"PROPOSE 块 op 非法（{parsed.get('op')}）：{snippet}")
        return ""

    clean = PROPOSE_RE.sub(_sub, clean).strip()

    # 未闭合的 <<PROPOSE>>（缺 <<END>> 或正则未匹配）：同样记错误并剥除标记。
    if "<<PROPOSE>>" in clean:
        idx = clean.find("<<PROPOSE>>")
        snippet = clean[idx : idx + 200]
        errors.append(f"PROPOSE 块缺少 <<END>> 闭合或无法解析：{snippet}")
        clean = clean.replace("<<PROPOSE>>", "").strip()

    return clean, proposals, errors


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


_CHAR_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_FORESHADOW_NO_RE = re.compile(r"F\s*0*(\d+)")


def _strip_heading_paren(name: str) -> str:
    """角色标题去末尾括号补充：`沈砚（主角，夜班经理）` → `沈砚`。"""
    return re.sub(r"[（(][^）)]*[）)]\s*$", "", name).strip(" ·-—")


def character_names_from_md(text: str) -> set[str]:
    """从角色卡 Markdown 提取角色名集合（## 标题行，去末尾括号）。"""
    names: set[str] = set()
    for line in text.splitlines():
        m = _CHAR_HEADING_RE.match(line.strip())
        if not m:
            continue
        nm = _strip_heading_paren(m.group(1))
        if nm:
            names.add(nm)
    return names


def foreshadow_entries_from_md(text: str) -> dict[str, str]:
    """从伏笔.md 提取 {F1: 整行条目, ...}；按 F 编号归一化。"""
    entries: dict[str, str] = {}
    for line in text.splitlines():
        m = _FORESHADOW_NO_RE.search(line)
        if m:
            entries[f"F{int(m.group(1))}"] = line.strip()
    return entries


def guard_proposal(p: dict[str, str], book_root: Path | None) -> dict[str, Any]:
    """写操作内容守卫（T1：确定性代码，不靠模型自觉）。

    返回：
    - ok=False：默认阻断（角色名整体改名），reason 给人确认提示；
    - f_changed：已有伏笔条目正文变化，仅供确认卡展示 diff，不阻断；
    - preview_sha256 / old_sha256：写入前后内容哈希，供写回校验。
    """
    target = str(p.get("target") or "").replace("\\", "/")
    content = str(p.get("content") or "")
    preview_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    result: dict[str, Any] = {
        "ok": True,
        "reason": "",
        "renames": [],
        "f_changed": [],
        "old_sha256": "",
        "preview_sha256": preview_sha256,
    }

    old_text = ""
    if book_root is not None:
        existing = book_root / target
        if existing.is_file():
            try:
                old_text = existing.read_text(encoding="utf-8", errors="replace")
                result["old_sha256"] = hashlib.sha256(old_text.encode("utf-8")).hexdigest()
            except OSError:
                old_text = ""

    if target == "canon/角色.md":
        old_names = character_names_from_md(old_text)
        new_names = character_names_from_md(content)
        removed = sorted(old_names - new_names)
        added = sorted(new_names - old_names)
        if removed and added:
            result["ok"] = False
            result["renames"] = [{"old": o, "new": n} for o in removed for n in added]
            pairs = "、".join(f"{o}→{n}" for o in removed for n in added[:1])
            result["reason"] = f"疑似角色改名：{pairs}；如确需改名，请先明确确认"
    elif target in FORMAL_CARD_TARGETS:
        # 2026-12-11 修 bug1：正式卡是结构化真源，不许对话整份覆写。
        # 原先 write_asset 允许把 canon/characters.json 整段盖掉 —— 新名字可以
        # 一句话就"进正式卡"，绕过待确认→人审提升门禁（T1：门禁在代码里）。
        result["ok"] = False
        result["reason"] = (
            "正式卡不能由对话整份覆写：新角色/地点/物品先落 canon/待确认实体.json，"
            "人审后调 POST /api/books/{id}/entities/promote 建卡；"
            "已有条目请到设定页改单张卡"
        )
    elif target == "canon/伏笔.md":
        old_entries = foreshadow_entries_from_md(old_text)
        new_entries = foreshadow_entries_from_md(content)
        for fid, old_body in old_entries.items():
            new_body = new_entries.get(fid)
            if new_body is not None and new_body != old_body:
                result["f_changed"].append({"f": fid, "old": old_body, "new": new_body})

    return result


def build_system_prompt(book_title: str, materials_text: str, history_hint: str) -> str:
    """渲染对话助手系统提示词（书名、材料、历史提示）。"""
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
