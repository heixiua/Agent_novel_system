"""阶段22：角色口气样本（voice_samples）注入测试。

约定：server.* / lib.* 只在函数/fixture 内 import，避免 pytest 收集阶段把
settings 固化到真实数据目录。
"""
import json
from pathlib import Path


def _full_char():
    return {
        "id": "周砚",
        "role": "主角",
        "description": "户房贴书",
        "voice": "句长中位4–9字",
        "voice_samples": ["三斗是册上的数。", "页数错了。", "先把数摆平。"],
        "syntax_ban": "不要每句打卡",
        "want_deep": "销差评",
        "believes_wrong": "账算得清就没人赖",
        "weakness_bait": "见不得人当众被逼",
        "tension": "他怀疑师爷做局",
    }


def test_char_card_includes_voice_samples():
    from server.services.scene_sim_service import _char_card

    card = _char_card(_full_char())
    assert card["voice_samples"] == ["三斗是册上的数。", "页数错了。", "先把数摆平。"]
    # 卡片序列化后进入 scene_character 的 {{character_card}}
    assert "voice_samples" in json.dumps(card, ensure_ascii=False)


def test_public_card_includes_voice_samples():
    from server.services.scene_sim_service import _public_card

    card = _public_card(_full_char())
    assert card["voice_samples"] == ["三斗是册上的数。", "页数错了。", "先把数摆平。"]
    assert "want_deep" not in card and "tension" not in card


def test_old_card_without_voice_samples_is_backward_compatible():
    from server.services.scene_sim_service import _char_card, _public_card

    old = {"id": "老角色", "role": "配角", "description": "旧卡", "voice": "短句"}
    assert _char_card(old)["voice_samples"] == []
    assert _public_card(old)["voice_samples"] == []
    # 非法类型也不报错
    weird = {"id": "怪卡", "voice_samples": 123}
    assert _char_card(weird)["voice_samples"] == []


def test_acceptance_book_five_characters_have_three_voice_samples():
    """旧验收书已按用户要求清理（2026-12-19），样本改从备份校验；备份缺失则跳过。"""
    import pytest
    root = Path(__file__).resolve().parents[2]
    path = (
        root / "_archive" / "旧书清理备份_20261219" / "验收moan_data"
        / "752e228afb204b88a1c252a78f75e64d" / "验收_差评_20261209"
        / "canon" / "characters.json"
    )
    if not path.is_file():
        pytest.skip("旧验收书备份不存在（旧书已清理）；跳过该只读校验")
    data = json.loads(path.read_text(encoding="utf-8"))
    by_name = {(c.get("id") or c.get("name")): c for c in data.get("characters", [])}
    for name in ("周砚", "老钱", "陈七", "胡师爷", "王氏"):
        samples = by_name[name].get("voice_samples")
        assert isinstance(samples, list) and len(samples) == 3, f"{name} 缺 3 句口气样本"
        assert all(isinstance(x, str) and x.strip() for x in samples)
        assert len(set(samples)) == 3