"""伏笔状态机随章推进（阶段9 D）。

验证 `chapter_archive.sync_foreshadow_state` 与采纳路径：
- `canon/伏笔.json`（五段式结构化，装配优先读取）为状态真源；
- `canon/foreshadow.json` 为 build_archive 派生快照，只镜像 status；
- 状态机：待埋 → 待回收（planted ≤ chapter < recover）→ 已回收（recover ≤ chapter），
  单调不回退、同章重跑幂等、落盘读回一致。

模块级不 import lib.*/server.*，只在函数内 import。
"""
from __future__ import annotations

import json
from pathlib import Path


def _write_json(p: Path, obj: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _five_rows() -> list[dict]:
    return [
        {"id": "F001", "name": "旧红痕", "planted_chapter": 1, "planned_recover_chapter": 3,
         "plant": "第1章。手背旧红痕。", "use": "第2章对账｜第3章翻单。",
         "recover": "第3章揭出暗记来历。", "reader_feel": "读者回头想起第1章扯袖口。",
         "discipline": "不许第1章说破暗记。", "type": "five_stage", "status": "待埋"},
        {"id": "F002", "name": "油纸包", "planted_chapter": 4, "planned_recover_chapter": 6,
         "plant": "第4章。油纸包工票。", "use": "第5章换算｜第6章对名册。",
         "recover": "第6章对出病故栏笔迹。", "reader_feel": "读者想起第4章的十二天。",
         "discipline": "不许第4章解释工票来历。", "type": "five_stage", "status": "待埋"},
    ]


def _foreshadow_md() -> str:
    return (
        "# 伏笔（第 1 卷·五段式）\n\n"
        "## F001｜旧红痕\n\n"
        "### 埋在哪\n第1章。手背旧红痕。\n\n"
        "### 用在哪儿\n第2章对账｜第3章翻单。\n\n"
        "### 回收在哪\n第3章揭出暗记来历。\n\n"
        "### 回收时读者会怎样\n读者回头想起第1章扯袖口。\n\n"
        "### 写作纪律\n不许第1章说破暗记。\n\n"
        "## F002｜油纸包\n\n"
        "### 埋在哪\n第4章。油纸包工票。\n\n"
        "### 用在哪儿\n第5章换算｜第6章对名册。\n\n"
        "### 回收在哪\n第6章对出病故栏笔迹。\n\n"
        "### 回收时读者会怎样\n读者想起第4章的十二天。\n\n"
        "### 写作纪律\n不许第4章解释工票来历。\n"
    )


def _statuses(root: Path) -> dict[str, str]:
    rows = _read_json(root / "canon" / "伏笔.json")["foreshadows"]
    return {str(r["id"]): str(r.get("status")) for r in rows}


def test_sync_foreshadow_state_advances_and_never_regresses(tmp_path: Path):
    """planted 到了 → 待回收；recover 到了 → 已回收；重跑旧章不回退。"""
    from server.services.chapter_archive import sync_foreshadow_state

    _write_json(tmp_path / "canon" / "伏笔.json",
                {"foreshadows": _five_rows(), "no_plant": "第一章不埋身份谜。"})
    _write_json(tmp_path / "canon" / "foreshadow.json",
                {"generated_by": "test", "items": [
                    {"id": "F001", "status": "待回收"},
                    {"id": "F002", "status": "待回收"},
                ]})

    r1 = sync_foreshadow_state(tmp_path, 1)
    assert r1["ok"] is True, r1
    assert _statuses(tmp_path) == {"F001": "待回收", "F002": "待埋"}
    # 派生快照镜像 status，读回一致
    snap = _read_json(tmp_path / "canon" / "foreshadow.json")
    assert {x["id"]: x["status"] for x in snap["items"]} == {"F001": "待回收", "F002": "待埋"}

    r3 = sync_foreshadow_state(tmp_path, 3)
    assert r3["ok"] is True and r3["changed"] == 1, r3
    assert _statuses(tmp_path) == {"F001": "已回收", "F002": "待埋"}

    r4 = sync_foreshadow_state(tmp_path, 4)
    assert r4["ok"] is True
    assert _statuses(tmp_path) == {"F001": "已回收", "F002": "待回收"}

    r6 = sync_foreshadow_state(tmp_path, 6)
    assert r6["ok"] is True
    assert _statuses(tmp_path) == {"F001": "已回收", "F002": "已回收"}

    # 重跑旧章：状态单调不回退，且幂等 changed=0
    r2 = sync_foreshadow_state(tmp_path, 2)
    assert r2["ok"] is True and r2["changed"] == 0, r2
    assert _statuses(tmp_path) == {"F001": "已回收", "F002": "已回收"}
    # 读回文件与内存一致
    back = _read_json(tmp_path / "canon" / "伏笔.json")
    assert [x["status"] for x in back["foreshadows"]] == ["已回收", "已回收"]
    assert back["foreshadows"][0]["plant"] == "第1章。手背旧红痕。"


def test_adopt_advances_foreshadow_and_keeps_readback_consistent(client, auth, book):
    """走真实 /adopt：第1章采纳后 F001=待回收，第2章采纳后 F001=已回收；文件读回一致。"""
    bid = book["id"]
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    root = Path((d.get("book") or d)["content_root"])

    canon = root / "canon"
    canon.mkdir(parents=True, exist_ok=True)
    _write_json(canon / "伏笔.json", {"foreshadows": _five_rows(), "no_plant": ""})
    (canon / "伏笔.md").write_text(_foreshadow_md(), encoding="utf-8")
    (canon / "角色.md").write_text("# 角色\n\n## 周砚\n账房。\n", encoding="utf-8")
    (canon / "设定.md").write_text("# 设定\n\n## 县衙值房\n户房值房。\n", encoding="utf-8")

    def _draft(name: str, chapter: int, text: str) -> None:
        _write_json(root / "drafts" / name, {
            "chapter": chapter, "text": text,
            "check": {"pass": True, "p1_count": 0, "p2_count": 0},
            "created_at": "2026-12-19T00:00:00",
        })

    _draft("ch01_fs.json", 1, "第1章。周砚翻册页，手背旧红痕露了一线。\n")
    a1 = client.post(f"/api/books/{bid}/drafts/ch01_fs.json/adopt", headers=auth)
    assert a1.status_code == 200, a1.text
    b1 = a1.json()
    assert b1["foreshadow_sync"]["ok"] is True, b1.get("foreshadow_sync")
    assert _statuses(root)["F001"] == "待回收"
    assert _statuses(root)["F002"] == "待埋"
    snap1 = _read_json(canon / "foreshadow.json")
    s1 = {x["id"]: x["status"] for x in snap1["items"]}
    assert s1["F001"] == "待回收" and s1["F002"] == "待埋"

    _draft("ch02_fs.json", 2, "第2章。周砚对账，旧痕还在。\n")
    a2 = client.post(f"/api/books/{bid}/drafts/ch02_fs.json/adopt", headers=auth)
    assert a2.status_code == 200, a2.text
    b2 = a2.json()
    assert b2["foreshadow_sync"]["ok"] is True, b2.get("foreshadow_sync")
    assert _statuses(root)["F001"] == "待回收"
    assert _statuses(root)["F002"] == "待埋"

    _draft("ch03_fs.json", 3, "第3章。周砚翻出旧派差单，对上了旧红痕。\n")
    a3 = client.post(f"/api/books/{bid}/drafts/ch03_fs.json/adopt", headers=auth)
    assert a3.status_code == 200, a3.text
    b3 = a3.json()
    assert b3["foreshadow_sync"]["ok"] is True, b3.get("foreshadow_sync")
    assert _statuses(root)["F001"] == "已回收"
    assert _statuses(root)["F002"] == "待埋"
    snap3 = _read_json(canon / "foreshadow.json")
    s3 = {x["id"]: x["status"] for x in snap3["items"]}
    assert s3["F001"] == "已回收" and s3["F002"] == "待埋"
    # 读回文件与回执 statuses 一致
    assert b3["foreshadow_sync"]["statuses"] == _statuses(root)


def test_sync_foreshadow_state_skips_when_no_five_stage_file(tmp_path: Path):
    """没有 canon/伏笔.json 的旧书：返回 skipped，不报错、不造文件。"""
    from server.services.chapter_archive import sync_foreshadow_state

    r = sync_foreshadow_state(tmp_path, 1)
    assert r["ok"] is True and r.get("skipped") is True
    assert not (tmp_path / "canon" / "伏笔.json").exists()