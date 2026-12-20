"""RoundEngine 张力驱动：沉默原因推断 + 不同沉默渲染（阶段X，保守版）。

不改角色回合输出 schema：用已有 `emotion` + `subtext` 推断 `pass_reason`（模型若直接填了
合法值则采信）。旧事件没有 `pass_reason` 时渲染回退为原文「沉默，没接话」。
"""
from __future__ import annotations

PASS_REASONS = ("fear", "avoid", "contempt", "unknown")

_FEAR_WORDS = ("怕", "怵", "惧", "慌", "畏", "不敢", "心跳", "腿软", "发紧", "冷汗", "心惊")
_AVOID_WORDS = ("躲", "避", "岔开", "糊弄", "含糊", "不想接", "不接", "推脱", "拖", "搪塞", "装没", "装傻", "低头")
_CONTEMPT_WORDS = ("嗤", "不屑", "轻蔑", "瞧不起", "懒得", "嫌", "撇嘴", "白眼", "冷笑", "冷哼", "冷眼", "不配")

_SILENCE_TEXT = {
    "fear": "把话咽回去",
    "avoid": "低头拨手里的东西，没应",
    "contempt": "嗤了一声，没接",
    "unknown": "沉默，没接话",
}


def infer_pass_reason(emotion: str = "", subtext: str = "") -> str:
    """从 emotion + subtext 推沉默原因；推不出返回 unknown。"""
    blob = f"{emotion or ''} {subtext or ''}"
    for reason, words in (
        ("fear", _FEAR_WORDS),
        ("contempt", _CONTEMPT_WORDS),
        ("avoid", _AVOID_WORDS),
    ):
        if any(w in blob for w in words):
            return reason
    return "unknown"


def normalize_pass_reason(raw: object, emotion: str = "", subtext: str = "") -> str:
    """模型显式给合法 pass_reason 就采信；否则用 emotion + subtext 推断。"""
    val = str(raw or "").strip().lower()
    if val in PASS_REASONS:
        return val
    return infer_pass_reason(emotion, subtext)


def silence_text(pass_reason: str | None = None) -> str:
    """沉默事件的渲染文本；旧事件无 pass_reason 回退「沉默，没接话」。"""
    key = str(pass_reason or "unknown").strip().lower()
    return _SILENCE_TEXT.get(key, _SILENCE_TEXT["unknown"])