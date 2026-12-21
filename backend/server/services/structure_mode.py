"""结构模式开关（默认 full / 可切换实验模式 minimal、onebrain）。

背景（测底实验，不是产品形态变更）：
- 默认 `full`：现有链路完全不动——章纲卡「本章必发生的 3 件事」、拆场 3–6 场。
- `minimal`：极简结构测底——章纲卡「本章必发生的 1 件事」、拆场固定 1 场、在场人物 ≤2、
  max_turns 6–8（全章 ≥24 回合的约束对单场不适用）、规则要在前 500 字内正面撞出、
  债务压力只允许一句内心独白或一张催缴单（不允许演一场讨债戏）。
- `onebrain`（阶段AL）：单脑自规划 + 一次成稿实验——由 `onebrain_service` 独立调用，
  不接入一键开书/下一章默认链路（路由层显式拒绝，避免静默回落到 full）。

只有显式传入 `structure=minimal` 才会切到极简模式；一键开书/下一章的默认调用不传 minimal，
`normalize_structure` 对缺失/空/未知值一律回落到 `full`（默认链路零改动，T1）。
"""
from __future__ import annotations

from typing import Any

STRUCTURE_FULL = "full"
STRUCTURE_MINIMAL = "minimal"
STRUCTURE_ONEBRAIN = "onebrain"
STRUCTURE_MODES = (STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_ONEBRAIN)

# 极简模式章纲卡必须逐字写进「五、给写手的口气与拍感」第一句（`_normalize_card` 确定性校验）。
MINIMAL_RULE_ANCHOR = "本章要在前 500 字内正面撞出一条规则"

# 极简模式拆场硬约束（`_normalize_plan` 确定性校验，违反 → SceneSimError 走拆场节点重试）。
MINIMAL_MAX_SCENES = 1
MINIMAL_MAX_PRESENT = 2
# 极简单场 max_turns 建议区间（prompt 用；代码仍按 AH 的 [4, 8] clamp，不额外加下限）。
MINIMAL_TURNS_LO = 6
MINIMAL_TURNS_HI = 8

# 章纲卡第一节标题：默认 3 件事 / 极简 1 件事。
CARD_FIRST_HEADING_FULL = "## 一、本章必发生的 3 件事"
CARD_FIRST_HEADING_MINIMAL = "## 一、本章必发生的 1 件事"


def normalize_structure(value: Any) -> str:
    """把外部传入的 structure 规整为 `full` / `minimal` / `onebrain`；缺失或未知一律 `full`。"""
    s = str(value or "").strip().lower()
    if s == STRUCTURE_MINIMAL:
        return STRUCTURE_MINIMAL
    if s == STRUCTURE_ONEBRAIN:
        return STRUCTURE_ONEBRAIN
    return STRUCTURE_FULL


def is_minimal(value: Any) -> bool:
    """是否极简实验模式（仅 exact 'minimal' 为真）。"""
    return normalize_structure(value) == STRUCTURE_MINIMAL


def is_onebrain(value: Any) -> bool:
    """是否单脑一次成稿实验模式（仅 exact 'onebrain' 为真）。"""
    return normalize_structure(value) == STRUCTURE_ONEBRAIN


def allowed_structure(value: Any) -> bool:
    """路由层入参校验：空/缺省、full、minimal、onebrain 合法；其它拼写错误拒绝。"""
    s = str(value or "").strip().lower()
    return s in ("", STRUCTURE_FULL, STRUCTURE_MINIMAL, STRUCTURE_ONEBRAIN)