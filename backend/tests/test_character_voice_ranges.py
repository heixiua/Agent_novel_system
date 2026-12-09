"""声纹量化约束回归：中文「」引号、句长区间、区间外 P1。"""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "engine" / "gates" / "checks" / "character_voice_check.py"
_spec = importlib.util.spec_from_file_location("character_voice_check_t", _PATH)
assert _spec and _spec.loader
voice_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(voice_check)


def test_parse_voice_flags_reads_corner_quotes_and_range():
    flags = voice_check.parse_voice_flags(
        "句长中位4–9字；口头禅「页数错了」；禁「您」；拿账目打比方。"
    )
    assert flags["marks"] == ["页数错了"]
    assert flags["banned"] == ["您"]
    assert flags["min_len"] == 4
    assert flags["max_len"] == 9


def test_parse_voice_flags_reads_corner_quotes_in_ban():
    flags = voice_check.parse_voice_flags(
        "句长中位18–28字；口头禅「按规矩来」；禁「你给我听好」。"
    )
    assert flags["marks"] == ["按规矩来"]
    assert flags["banned"] == ["你给我听好"]
    assert flags["min_len"] == 18
    assert flags["max_len"] == 28


def test_len_median_counts_sentences_not_whole_quote_block():
    # 合成器允许同一角色把多个短句放一对引号；声纹“句长中位”应按句子算。
    assert voice_check._len_median(["一二三。四五六。七八九。"]) == 3


def test_utterances_attributes_paragraph_leading_subject():
    # v13 常见句式：段首“周砚把纸抽回来……”接引号，原规则只认“人名+说/道/：”，
    # 会把整段记未归属；现在允许段首 0–2 位人名作主体。
    text = "周砚把纸抽回来，指尖在纸边敲了两下：“你瞧瞧，这上头有没有字。”"
    out, un = voice_check.utterances(text, ["周砚", "陈七"])
    assert out["周砚"] == ["你瞧瞧，这上头有没有字。"]
    assert un == []


def test_utterances_does_not_guess_when_no_leading_name():
    text = "“你瞧瞧，这上头有没有字。”"
    out, un = voice_check.utterances(text, ["周砚", "陈七"])
    assert out["周砚"] == [] and out["陈七"] == []
    assert un == ["你瞧瞧，这上头有没有字。"]


def test_drift_check_flags_below_floor_and_above_ceiling():
    flags = {
        "甲": {"marks": [], "weak": [], "banned": [], "max_len": 9, "min_len": 4,
              "must_each": False},
        "乙": {"marks": [], "weak": [], "banned": [], "max_len": 28, "min_len": 18,
              "must_each": False},
    }
    # 甲的台词中位 2 字，低于下限 4；乙的台词中位 10 字，低于下限 18
    assert voice_check.drift_check("甲", ["短。"], flags)
    assert voice_check.drift_check("乙", ["这一句只有十个字。"], flags)
    # 区间内不报
    assert not voice_check.drift_check("甲", ["这一句大概七个字。"], flags)
