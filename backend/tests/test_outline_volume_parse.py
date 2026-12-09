"""卷弧格式回归：一键开书写的是「弧1：...（第1–3章）」，不是 V1-A。"""
from pathlib import Path


def test_parse_bootstrap_arc_format(tmp_path: Path) -> None:
    from server.services.outline_roll import parse_volume_arcs

    p = tmp_path / "卷弧_第1卷.md"
    p.write_text(
        "### 弧1：刮漆堵门（第1–3章）\n"
        "- 弧内节拍：刮漆，被记过。\n"
        "### 弧2：后巷对账（第4–6章）\n"
        "- 弧内节拍：算账。\n",
        encoding="utf-8",
    )
    info = parse_volume_arcs(p)
    assert info["volume"] == 1
    assert [a["start"] for a in info["arcs"]] == [1, 4]
    assert [a["end"] for a in info["arcs"]] == [3, 6]
    assert info["arcs"][0]["code"] == "弧1"
    assert info["arcs"][0]["name"] == "刮漆堵门"
