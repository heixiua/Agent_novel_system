"""机检闸口 8 项接线（2026-12-08）。

原来只跑 positive/fanqie/style/word_range；这里锁住新增四项：
ai_tone / character_voice / dialogue_wall / cliches，
以及 P0 必须计入 summary、统一 collect_issues 必须能分发。
"""
import json
from pathlib import Path

# 项目铁律：测试模块不许在模块级 import lib.* / server.*，
# 否则 settings.data_dir 在收集阶段被固化到真实目录（见 conftest 断言）。


def _mkbook(tmp_path: Path) -> Path:
    bd = tmp_path / "书"
    (bd / "canon").mkdir(parents=True)
    (bd / "chapters").mkdir()
    (bd / "canon" / "characters.json").write_text(json.dumps({
        "characters": [
            {"id": "甲", "name": "甲", "voice": "短句。口头禅“依据何在？”。"},
            {"id": "乙", "name": "乙", "voice": "粗哑。口头禅“老子不信”。"},
        ]
    }, ensure_ascii=False), encoding="utf-8")
    (bd / "canon" / "角色.md").write_text("## 甲\n\n- 声纹：短句\n\n## 乙\n\n- 声纹：粗哑\n", encoding="utf-8")
    return bd


TEXT = (
    "不是风干，是焙干。\n\n"
    "“依据何在？”乙问。\n\n"
    "“档案在。”甲说。\n\n"
    "“老子不信。”甲说。\n\n"
    "“查。”乙说。\n\n"
    "“查就查。”甲说。\n\n"
    "“查。”乙说。\n\n"
    "“查。”甲说。\n"
)


def test_eight_checks_all_run(tmp_path):
    from server.services import gate_service

    bd = _mkbook(tmp_path)
    r = gate_service.run_all(TEXT, "", bd, "书", baseline="", chapter=1)
    for name in ("positive_check", "fanqie", "ai_tone", "character_voice", "dialogue_wall", "cliches"):
        assert name in r["results"], name
        assert r["results"][name].get("ok") is True, (name, r["results"][name])


def test_p0_counts_and_blocks(tmp_path):
    from server.services import gate_service

    bd = _mkbook(tmp_path)
    r = gate_service.run_all(TEXT, "", bd, "书", baseline="", chapter=1)
    assert r["level_summary"]["p0"] >= 1
    assert r["level_summary"]["blocking"] is True
    assert gate_service.count_gate_p0(r) >= 1


def test_collect_issues_dispatches_all_checks(tmp_path):
    from server.services import gate_service

    bd = _mkbook(tmp_path)
    r = gate_service.run_all(TEXT, "", bd, "书", baseline="", chapter=1)
    issues = gate_service.collect_issues(r)
    src = {i["from"] for i in issues}
    assert "ai_tone" in src
    assert "dialogue_wall" in src
    assert any(i["level"] == "P0" for i in issues)


def test_voice_cross_catchphrase_flagged(tmp_path):
    from server.services import gate_service

    bd = _mkbook(tmp_path)
    r = gate_service.run_all(TEXT, "", bd, "书", baseline="", chapter=1)
    msgs = [i["detail"] for i in r["results"]["character_voice"]["result"]]
    assert any("口头禅" in m and "依据何在" in m for m in msgs), msgs


def test_cliches_uses_book_names(tmp_path):
    from server.services import gate_service

    bd = _mkbook(tmp_path)
    # 认知动词密度爆表，且主语是本书人物「甲」——名字必须按书读
    text = ("甲想起旧事。" * 30) + "\n\n" + ("乙走到门口。" * 30)
    r = gate_service.run_all(text, "", bd, "书", baseline="", chapter=1)
    kinds = [i["kind"] for i in r["results"]["cliches"]["result"]]
    assert any("认知动词" in k for k in kinds), kinds

