"""番茄「投稿前必查」机检回归（2026-12-07）。

只测确定性判据：乱分行 / 短句排比 / 清单罗列 / 特殊符号空格 / 章末断句。
判据只报 P2，不阻塞 gate；比喻贴切度等语义项由 LLM 审稿负责。
"""
from __future__ import annotations

import sys
from pathlib import Path


def _check(text: str):
    engine = Path(__file__).resolve().parents[2] / "engine"
    if str(engine) not in sys.path:
        sys.path.insert(0, str(engine))
    from gates.checks import fanqie_check

    return fanqie_check.check(text)


def test_fanqie_catches_mechanical_problems():
    text = (
        "他走进门，\n"
        "又退了出去。\n\n"
        "他坐下。他抬头。他说话。\n\n"
        "- 第一项\n- 第二项\n- 第三项\n\n"
        "中文 空格，还有半角逗号,和 emoji 😀。\n\n"
        "最后一行停在：\n"
    )
    kinds = {i["kind"] for i in _check(text)}
    assert "乱分行" in kinds
    assert "短句排比" in kinds
    assert "清单罗列" in kinds
    assert "特殊符号/空格" in kinds
    assert "章末断句" in kinds
    assert all(i["level"] == "P2" for i in _check(text))


def test_fanqie_does_not_flag_normal_prose():
    text = (
        "沈砚推开门，屋里没有人。\n\n"
        "他把伞靠在墙边，看见桌上有一封信。信封上没有署名，只压着一枚旧铜钱。\n\n"
        "“你找谁？”门房问。\n\n"
        "“找陈阿满。”沈砚说。\n"
    )
    assert _check(text) == []
