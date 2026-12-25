"""结构模式开关（阶段AS 起默认 onebrain = 单脑直出；旧模式保留为可选实验）。

- `onebrain`（默认，阶段AS A''）：单脑一次成稿——一个模型同一次 writer 调用里先在心里按 5 拍想清，
  再直接写正文；温度仍硬校验 0.8（实际请求体未证实则拦截出稿）；AK 六类 + AO 跨场账本只记 P2 提示、
  不注入返工、不阻断。实现见 `onebrain_service.run_onebrain_from_context`。
- `production`（阶段AQ 轮A，保留可选实验）：AM 三内核（外化 5 拍章纲 → 依据章纲成稿 → 定向自审返工）
  + AK 六类一致性捉虫接入返工 + AO 跨场账本接入返工 + 温度硬校验 0.8。
  实现见 `production_mode_service.run_production_chapter`。
- `full`（旧默认，保留可选实验）：拆场多角色场景模拟 + 统稿链路。
- `minimal`：极简结构测底——章纲卡「本章必发生的 1 件事」、拆场固定 1 场等。
- `am`（阶段AM）：复现参考实现三内核实验，`am_service` 独立调用（路由层显式拒绝）。
- `an`（阶段AN）：AM+AK 四类捉虫实验，`am_service(with_debug=True)` 独立调用（路由层显式拒绝）。

`normalize_structure` 对缺失/空/未知值一律回落到 `onebrain`（默认出稿走单脑直出）；显式传
`production/full/minimal/onebrain/am/an` 才切到对应模式（am/an 仍只在独立实验服务里调用）。
"""
from __future__ import annotations

from typing import Any

STRUCTURE_ONEBRAIN = "onebrain"
STRUCTURE_PRODUCTION = "production"
STRUCTURE_FULL = "full"
STRUCTURE_MINIMAL = "minimal"
STRUCTURE_AM = "am"
STRUCTURE_AN = "an"
STRUCTURE_MODES = (
    STRUCTURE_ONEBRAIN, STRUCTURE_PRODUCTION, STRUCTURE_FULL,
    STRUCTURE_MINIMAL, STRUCTURE_AM, STRUCTURE_AN,
)
DEFAULT_STRUCTURE = STRUCTURE_ONEBRAIN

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
    """规整为 onebrain/production/full/minimal/am/an；缺失或未知一律回落默认 onebrain。"""
    s = str(value or "").strip().lower()
    if s == STRUCTURE_ONEBRAIN:
        return STRUCTURE_ONEBRAIN
    if s == STRUCTURE_PRODUCTION:
        return STRUCTURE_PRODUCTION
    if s == STRUCTURE_FULL:
        return STRUCTURE_FULL
    if s == STRUCTURE_MINIMAL:
        return STRUCTURE_MINIMAL
    if s == STRUCTURE_AM:
        return STRUCTURE_AM
    if s == STRUCTURE_AN:
        return STRUCTURE_AN
    return DEFAULT_STRUCTURE


def is_onebrain(value: Any) -> bool:
    """是否默认单脑直出模式（exact onebrain 或缺失/空/未知回落后的默认值为真）。"""
    return normalize_structure(value) == STRUCTURE_ONEBRAIN


def is_production(value: Any) -> bool:
    """是否轮A多节点返工实验模式（仅 exact production 为真）。"""
    return normalize_structure(value) == STRUCTURE_PRODUCTION


def is_minimal(value: Any) -> bool:
    """是否极简实验模式（仅 exact minimal 为真）。"""
    return normalize_structure(value) == STRUCTURE_MINIMAL


def is_am(value: Any) -> bool:
    """是否参考实现内核复现实验模式（仅 exact am 为真）。"""
    return normalize_structure(value) == STRUCTURE_AM


def is_an(value: Any) -> bool:
    """是否 AM+AK 捉虫返工实验模式（仅 exact an 为真）。"""
    return normalize_structure(value) == STRUCTURE_AN


def allowed_structure(value: Any) -> bool:
    """路由层入参校验：空/缺省、onebrain、production、full、minimal、am、an 合法；其它拼写错误拒绝。"""
    s = str(value or "").strip().lower()
    return s in (
        "", STRUCTURE_ONEBRAIN, STRUCTURE_PRODUCTION, STRUCTURE_FULL,
        STRUCTURE_MINIMAL, STRUCTURE_AM, STRUCTURE_AN,
    )