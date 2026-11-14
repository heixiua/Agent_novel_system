# -*- coding: utf-8 -*-
"""book_profile.py — 书专属设定加载器（去硬编码的地基，2026-11-09）

问题：以前 6 份 Agent system prompt 和 compact_context 里写死了旧《九曲锈河》
设定（金阙市/神骨/钝化/七阶/糖纸/龙族）。在插件里新建书、生成新大纲和世界观后，
投喂给 Agent 的 prompt 却没变 —— 新书会串到旧书设定。

本模块从「书库/<书>/」的正式数据里抽出书专属设定，供两处注入：
  1. codex_api_call.py 拼 system prompt 时，注入到通用 Agent prompt 前
  2. compact_context.py 构建上下文时，替换写死的「七阶体系/糖纸意象」

权威数据源（全部按书隔离，无跨书回退）：
  - 00_元数据/book.json      题材/主角/点子/对标/设定问卷
  - 01_大纲与规划/世界观设定.md   力量体系/势力/禁忌/核心概念（独立世界观阶段产出）
  - 04_规则/rules.json       realm_order(境界表)/power_rules_md/禁用词

通用铁律（视角/情绪外化/去AI味/标点）留在 01_代码/codex_config 通用 prompt 里，
不放这里 —— 那是跨书不变的。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

import book_context as bc

# 世界观设定里要抽的段落（对应 step_world_bible 的七段结构）
_WORLD_SECTIONS = ["一、世界基础", "二、力量体系", "三、势力与组织",
                   "四、规则与禁忌", "五、资源与道具", "六、核心概念与独有名词",
                   "七、对写作的硬约束"]


def _meta(book: str) -> dict:
    p = bc.meta_path(book)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _worldview_section(text: str, name: str, cap: int = 1200) -> str:
    """从世界观设定.md 里抽某个二级标题段落。"""
    if not text:
        return ""
    # 匹配 "## 一、世界基础" 到下一个 "## " 或文末
    m = re.search(rf"^##\s*{re.escape(name)}[^\n]*\n(.*?)(?=^##\s|\Z)",
                  text, re.MULTILINE | re.DOTALL)
    return (m.group(1).strip()[:cap] if m else "")


def load_profile(book: Optional[str] = None) -> dict:
    """返回该书专属设定 dict。字段都是"通用语义"，不含任何具体书名专有名词。

    {
      name, genre, protagonist, idea, benchmark,
      realm_order: [...], power_rules_md, forbidden_terms: [...],
      world_brief: 世界基础段, realm_text: 力量体系段,
      factions: 势力段, taboos: 禁忌段, concepts: 核心概念段,
      hard_rules: 对写作硬约束段, imagery: [意象名...],
      has_worldview: bool
    }
    """
    name = book or _safe_active()
    meta = _meta(name)
    wv = ""
    try:
        wv = bc.load_worldview(name) or ""
    except Exception:
        wv = ""
    rules = {}
    try:
        rp = bc.rules_path(name)
        if rp.exists():
            rules = json.loads(rp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        rules = {}

    # 意象：从世界观「资源与道具」+「核心概念」段抽名词，或用 rules 意象配置；
    # 抽不到就给空列表（绝不回退到旧书糖纸）。
    imagery = []
    prop_sec = _worldview_section(wv, "五、资源与道具", 600)
    for tok in re.findall(r"\*\*([^*]{2,12})\*\*", prop_sec):
        t = tok.strip()
        if t and t not in imagery and not t.startswith(("第", "一", "二")):
            imagery.append(t)
    imagery = imagery[:8]

    return {
        "name": name,
        "genre": meta.get("genre", "") or "（未指定题材）",
        "protagonist": meta.get("protagonist", "") or "（未指定主角）",
        "idea": meta.get("one_line_idea", "") or "",
        "benchmark": meta.get("benchmark", "") or "",
        "settings": meta.get("settings", {}) or {},
        "realm_order": rules.get("realm_order", []) or [],
        "power_rules_md": rules.get("power_rules_md", "") or "",
        "forbidden_terms": (rules.get("worldview", {}) or {}).get("forbidden_terms", []) or [],
        "world_brief": _worldview_section(wv, "一、世界基础", 1000),
        "realm_text": _worldview_section(wv, "二、力量体系", 1600),
        "factions": _worldview_section(wv, "三、势力与组织", 900),
        "taboos": _worldview_section(wv, "四、规则与禁忌", 900),
        "concepts": _worldview_section(wv, "六、核心概念与独有名词", 700),
        "hard_rules": _worldview_section(wv, "七、对写作的硬约束", 900),
        "imagery": imagery,
        "has_worldview": bool(wv.strip()),
    }


def _safe_active() -> str:
    try:
        return bc.active_book()
    except Exception:
        return ""


def render_book_block(profile: Optional[dict] = None) -> str:
    """把书专属设定渲染成一段可注入 system prompt 的文本。

    无书/空书库时返回空串（调用方用通用 prompt，不注入任何具体设定）。
    这段是"书专属设定块"，与 01_代码/codex_config 里的"通用 Agent 身份/铁律"拼接。
    """
    p = profile or load_profile()
    if not p.get("name"):
        return ""
    lines = [
        "【本书专属设定（最高优先级，覆盖任何与通用示例冲突的默认印象）】",
        f"- 书名：《{p['name']}》",
        f"- 题材：{p['genre']}",
        f"- 主角：{p['protagonist']}",
    ]
    if p["benchmark"]:
        lines.append(f"- 对标/文风参照：{p['benchmark']}")
    if p["idea"]:
        lines.append(f"- 一句话点子：{p['idea'][:200]}")
    if p["realm_order"]:
        lines.append(f"- 力量/境界体系（从低到高，必须遵守）：{' → '.join(map(str, p['realm_order']))}")
    if p["world_brief"]:
        lines.append(f"\n[世界基础]\n{p['world_brief']}")
    if p["realm_text"]:
        lines.append(f"\n[力量体系与代价]\n{p['realm_text']}")
    if p["factions"]:
        lines.append(f"\n[势力与组织]\n{p['factions']}")
    if p["taboos"]:
        lines.append(f"\n[规则与禁忌]\n{p['taboos']}")
    if p["concepts"]:
        lines.append(f"\n[核心概念与独有名词]\n{p['concepts']}")
    if p["imagery"]:
        lines.append(f"\n[本书核心意象/道具]：{' · '.join(p['imagery'])}"
                     "（按需取用，禁止每章打卡式重复）")
    if p["forbidden_terms"]:
        lines.append(f"- 本书世界观禁用词：{'、'.join(map(str, p['forbidden_terms']))}")
    if p["power_rules_md"]:
        lines.append(f"\n[能力铁律]\n{p['power_rules_md'][:800]}")
    if p["hard_rules"]:
        lines.append(f"\n[对写作的硬约束]\n{p['hard_rules']}")
    lines.append("\n【通用写法铁律见下方 Agent 身份说明；上面的本书设定优先】")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    b = sys.argv[1] if len(sys.argv) > 1 else None
    prof = load_profile(b)
    print("字段:", {k: (len(v) if isinstance(v, (str, list)) else v)
                   for k, v in prof.items() if k not in ("settings",)})
    print("\n---- render_book_block ----\n")
    print(render_book_block(prof)[:3000])
