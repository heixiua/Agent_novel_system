"""统一闸门 summary 的机读契约（2026-12-07）。

门禁的下游（一键下一章 / 前端 / 任务系统）只该看一个稳定字段，
不再各自解释 rows/tot/exit。这里锁四件事：
  1. `{"issues": []}` 是合法零判据，不能被判成“输出脱钩”而记 P1；
  2. P1>0 → exit=2、blocking=true；
  3. P2 超量但 P1=0 → exit=0，但必须标 requires_human_accept；
  4. 工具崩溃/路径漂移进 infra_errors，和正文硬伤分开。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "engine"
for p in (str(ENGINE), str(ENGINE / "gates")):
    if p not in sys.path:
        sys.path.insert(0, p)

import gate  # noqa: E402


def test_empty_issues_is_zero_not_unparsed():
    c = gate.parse_counts('{"book": "x", "issues": []}')
    assert c == {"p0": 0, "p1": 0, "p2": 0}
    assert not c.get("_unparsed")


def test_issue_levels_are_counted():
    c = gate.parse_counts(
        '{"issues": [{"level": "P1", "msg": "a"}, {"level": "P2", "msg": "b"}]}'
    )
    assert c == {"p0": 0, "p1": 1, "p2": 1}


def test_summary_p1_blocks():
    res = {
        "tot": {"p0": 0, "p1": 2, "p2": 3},
        "effective_p1": 2,
        "p2_over": 0,
        "p2_max": 20,
        "exit": 2,
        "verdict": "不可放行(P1硬伤)",
        "ran": 2,
        "declared": 2,
        "rows": [
            {"check": "readability", "tool": "readability_check.py", "status": "BLOCK", "p1": 2, "tail": []},
        ],
    }
    s = gate.build_summary(res)
    assert s["blocking"] is True
    assert s["exit"] == 2
    assert s["p1"] == 2
    assert s["checks_blocking"] == ["readability"]
    assert s["infra_errors"] == []


def test_summary_p2_over_requires_human_but_not_blocking():
    res = {
        "tot": {"p0": 0, "p1": 0, "p2": 30},
        "effective_p1": 0,
        "p2_over": 10,
        "p2_max": 20,
        "exit": 0,
        "verdict": "可放行（P2 超极端量 10 条，须人审 --accept-p2-over 签放行）",
        "ran": 1,
        "declared": 1,
        "rows": [{"check": "dialogue_wall", "tool": "dialogue_wall_check.py", "status": "WARN", "p1": 0, "p2": 30}],
    }
    s = gate.build_summary(res)
    assert s["blocking"] is False
    assert s["requires_human_accept"] is True
    assert s["p2_over"] == 10


def test_summary_separates_infra_error():
    res = {
        "tot": {"p0": 0, "p1": 1, "p2": 0},
        "effective_p1": 1,
        "p2_over": 0,
        "p2_max": 20,
        "exit": 2,
        "verdict": "不可放行(P1硬伤)",
        "ran": 1,
        "declared": 1,
        "rows": [{
            "check": "state", "tool": "state_check.py", "status": "CRASH", "p1": 1,
            "tail": ["ModuleNotFoundError: No module named 'character_state'"],
        }],
    }
    s = gate.build_summary(res)
    assert s["blocking"] is True
    assert s["infra_errors"] and s["infra_errors"][0]["check"] == "state"
    assert s["checks_blocking"] == ["state"]


def test_gate_run_pass_path_exits_zero(tmp_path, monkeypatch):
    """合成一个零判据检查，跑完整 run()，锁住 exit=0 / blocking=false 的放行路径。"""
    import subprocess

    chapter = tmp_path / "第01章.md"
    chapter.write_text("这是一章用于放行回归的合成正文。", encoding="utf-8")
    fake_tool = tmp_path / "fake_check.py"
    fake_tool.write_text("# synthetic\n", encoding="utf-8")

    book = next(iter(gate.load_cfg()["books"]))
    monkeypatch.setattr(gate, "chapter_path", lambda b, c: chapter)
    monkeypatch.setattr(gate, "book_checks", lambda b: ["fake"])
    monkeypatch.setattr(gate, "EVERY_CHAPTER", {})
    monkeypatch.setattr(gate, "FIRST_CHAPTER_ONLY", {})
    monkeypatch.setattr(gate, "CHECK_SPEC", {"fake": ("fake_check.py", ["--book", "{b}"])})
    monkeypatch.setattr(gate, "CHECKS", tmp_path)
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        args=[], returncode=0, stdout="P0=0 P1=0 P2=0\n", stderr=""))

    res = gate.run(book, 1, 20)
    assert res["exit"] == 0, res
    assert res["summary"]["blocking"] is False
    assert res["summary"]["p1"] == 0
    assert res["summary"]["checks_ran"] == 1
    assert res["summary"]["checks_declared"] == 1


def test_gate_service_prefers_unified_summary():
    """backend 只认 summary 这一格，不再重算 rows。"""
    from server.services import gate_service as gs

    assert gs.count_gate_levels({"summary": {"p1": 2, "p2": 3}}) == (2, 3)
    assert gs.count_gate_levels({"level_summary": {"p1": 0, "p2": 7}}) == (0, 7)
    assert gs.count_gate_levels({"results": {
        "positive_check": {"ok": True, "result": [{"level": "P1"}]},
        "fanqie": {"ok": True, "result": [{"level": "P2"}, {"level": "P2"}]},
    }}) == (1, 2)


def test_gate_service_run_all_emits_level_summary(monkeypatch):
    """run_all 必须自己产出 level_summary，而不是让调用方再数一遍 results。"""
    from server.services import gate_service as gs

    monkeypatch.setattr(gs, "run_positive_check", lambda *a, **k: {
        "ok": True, "result": [{"level": "P1", "kind": "x"}]})
    monkeypatch.setattr(gs, "run_fanqie_check", lambda *a, **k: {
        "ok": True, "result": [{"level": "P2", "kind": "y"}], "p2": 1, "p1": 0})
    monkeypatch.setattr(gs, "run_word_range", lambda *a, **k: {
        "ok": True, "range": [1, 2], "drift": [], "drift_count": 0, "status": "checked"})
    monkeypatch.setattr(gs, "run_style_guard", lambda *a, **k: {"ok": True, "result": []})
    monkeypatch.setattr(gs, "run_alive_check", lambda *a, **k: {
        "ok": True, "result": [], "p0": 0, "p1": 0, "p2": 0, "metrics": {}})

    gates = gs.run_all("正文", "任务", Path("."), "测试书", baseline="基准")
    s = gates["level_summary"]
    assert s["p1"] == 1 and s["p2"] == 1
    assert s["exit"] == 2 and s["blocking"] is True


