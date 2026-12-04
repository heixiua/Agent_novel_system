"""AI 检测历史接口（P1-B 章节菜单项）。

数据源是书目录下真实的 evidence/*第NN章*.json；没有就返回空，不编造。
"""
from __future__ import annotations

import json
from pathlib import Path


def _root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _chapter(client, auth, bid: str, n: int = 1) -> None:
    r = client.post(f"/api/books/{bid}/chapters", json={"number": n, "title": f"第{n}章"}, headers=auth)
    assert r.status_code == 200, r.text


def test_history_empty_is_not_fabricated(client, auth, book):
    bid = book["id"]
    _chapter(client, auth, bid)
    r = client.get(f"/api/books/{bid}/chapters/1/gate-history", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["count"] == 0 and d["records"] == []


def test_history_lists_all_records_newest_first(client, auth, book):
    bid = book["id"]
    _chapter(client, auth, bid)
    evd = _root(client, auth, bid) / "evidence"
    evd.mkdir(parents=True, exist_ok=True)
    (evd / "gate_第01章_a.json").write_text(
        json.dumps({"ts": "2026-12-01T10:00:00", "verdict": "PASS", "tot": {"p0": 0, "p1": 1, "p2": 2}},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    (evd / "gate_第01章_b.json").write_text(
        json.dumps({"ts": "2026-12-02T10:00:00", "verdict": "BLOCK", "tot": {"p0": 2, "p1": 3, "p2": 4}},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    # 第 2 章的文件不能被算进第 1 章
    (evd / "gate_第02章_c.json").write_text(json.dumps({"verdict": "PASS"}), encoding="utf-8")
    # 两个文件写得一样快，mtime 会撞同一秒 → 显式压时间，测的才是"按时间倒序"
    import os
    os.utime(evd / "gate_第01章_a.json", (1_764_500_000, 1_764_500_000))
    os.utime(evd / "gate_第01章_b.json", (1_764_600_000, 1_764_600_000))

    r = client.get(f"/api/books/{bid}/chapters/1/gate-history", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["count"] == 2, d
    verdicts = [x["verdict"] for x in d["records"]]
    assert set(verdicts) == {"PASS", "BLOCK"}
    # 按 mtime 倒序：后写的 b 在前面
    assert d["records"][0]["file"] == "gate_第01章_b.json"
    assert d["records"][0]["p0"] == 2 and d["records"][0]["p1"] == 3 and d["records"][0]["p2"] == 4


def test_history_broken_file_is_reported_not_crashing(client, auth, book):
    bid = book["id"]
    _chapter(client, auth, bid)
    evd = _root(client, auth, bid) / "evidence"
    evd.mkdir(parents=True, exist_ok=True)
    (evd / "gate_第01章_bad.json").write_text("{ not json", encoding="utf-8")
    r = client.get(f"/api/books/{bid}/chapters/1/gate-history", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["count"] == 1
    assert d["records"][0].get("error")
