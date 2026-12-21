"""结构模式开关（阶段AQ 起默认 production = 轮A配置；旧模式保留为可选实验）。

- `production`（默认，阶段AQ 固化轮A）：AM 三内核（外化 5 拍章纲 → 依据章纲成稿 → 定向自审返工）
  + AK 六类一致性捉虫接入返工（含心理模板限频 / 账目数字组合计频）+ AO 跨场账本接入返工
  + 温度硬校验（实际请求体 temperature 必须 == 0.8，tier 静默回落则拦截出稿）。
  实现见 `production_mode_service.run_production_chapter`。
- `full`（旧默认，保留可选实验）：拆场多角色场景模拟 + 统稿链路。
- `minimal`：极简结构测底——章纲卡「本章必发生的 1 件事」、拆场固定 1 场等。
- `onebrain`（阶段AL）：单脑一次成稿实验，由 `onebrain_service` 独立调用（路由层显式拒绝）。
- `am`（阶段AM）：复现马良三内核实验，`am_service` 独立调用（路由层显式拒绝）。
- `an`（阶段AN）：AM+AK 四类捉虫实验，`am_service(with_debug=True)` 独立调用（路由层显式拒绝）。

`normalize_structure` 对缺失/空/未知值一律回落到 `production`（默认出稿走轮A）；显式传
`full/minimal/onebrain/am/an` 才切到对应旧实验模式。
"""
from __future__ import annotations

from typing import Any

STRUCTURE_PRODUCTION = "production"
STRUCTURE_FULL = "full"
STRUCTURE_MINIMAL = "minimal"
STRUCTURE_ONEBRAIN = "onebrain"
STRUCTURE_AM = "am"
STRUCTURE_AN = "an"
STRUCTURE_MODES = (
    STRUCTURE_PRODUCTION, STRUCTURE_FULL, STRUCTURE_MINIMAL,
    STRUCTURE_ONEBRAIN, STRUCTURE_AM, STRUCTURE_AN,
)
DEFAULT_STRUCTURE = STRUCTURE_PRODUCTION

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
    """规整为 production/full/minimal/onebrain/am/an；缺失或未知一律回落默认 production。"""
    s = str(value or "").strip().lower()
    if s == STRUCTURE_PRODUCTION:
        return STRUCTURE_PRODUCTION
    if s == STRUCTURE_FULL:
        return STRUCTURE_FULL
    if s == STRUCTURE_MINIMAL:
        return STRUCTURE_MINIMAL
    if s == STRUCTURE_ONEBRAIN:
        return STRUCTURE_ONEBRAIN
    if s == STRUCTURE_AM:
        return STRUCTURE_AM
    if s == STRUCTURE_AN:
        return STRUCTURE_AN
    return DEFAULT_STRUCTURE


def is_production(value: Any) -> bool:
    """是否默认轮A出稿模式（仅 exact 'production' 或缺失/未知回落后的默认值为真）。"""
    return normalize_structure(value) == STRUCTURE_PRODUCTION


def is_minimal(value: Any) -> bool:
    """是否极简实验模式（仅 exact 'minimal' 为真）。"""
    return normalize_structure(value) == STRUCTURE_MINIMAL


def is_onebrain(value: Any) -> bool:
    """是否单脑一次成稿实验模式（仅 exact 'onebrain' 为真）。"""
    return normalize_structure(value) == STRUCTURE_ONEBRAIN


def is_am(value: Any) -> bool:
    """是否马良内核复现实验模式（仅 exact 'am' 为真）。"""
    return normalize_structure(value) == STRUCTURE_AM


def is_an(value: Any) -> bool:
    """是否 AM+AK 捉虫返工实验模式（仅 exact 'an' 为真）。"""
    return normalize_structure(value) == STRUCTURE_AN


def allowed_structure(value: Any) -> bool:
    """路由层入参校验：空/缺省、production、full、minimal、onebrain、am、an 合法；其它拼写错误拒绝。"""
    s = str(value or "").strip().lower()
    return s in (
        "", STRUCTURE_PRODUCTION, STRUCTURE_FULL, STRUCTURE_MINIMAL,
        STRUCTURE_ONEBRAIN, STRUCTURE_AM, STRUCTURE_AN,
    )