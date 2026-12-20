"""改稿经验写入口（POST/GET /api/books/{id}/revisions）。

覆盖：新增 + 落盘读回一致、幂等、按章过滤、鉴权（未登录 / 别人的书）、参数校验、
只写 canon/改稿经验.json 不碰正式章。

注意：模块级不 import lib.*/server.*，只在函数/fixture 内 import（AGENTS.md 测试规矩）。
"""
import json
import os
from pathlib import Path


def _book_root(client, auth, book_id: str) -> Path:
    """从 API 取书的 content_root（不猜路径，也不自己开 DB 连接）。"""
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    book = d.get("book") or d
    return Path(book["content_root"])


def _other_user_headers(client):
    import os as _os

    uname = "rev" + _os.urandom(3).hex()
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": "Rev#2026xxx", "display_name": "r"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_add_revision_writes_and_reads_back(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    target = root / "canon" / "改稿经验.json"
    assert not target.exists(), "测试书起始不应有改稿经验文件"

    r = client.post(f"/api/books/{bid}/revisions",
                    json={"chapter": 2, "note": "章末压灯芯改成停在暗记上",
                          "evidence": "「灯芯爆了一下」→「暗记在纸上浮出来」"},
                    headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["skipped"] is False, d
    assert d["total"] == 1, d
    assert d["rel_path"] == "canon/改稿经验.json"
    assert d["item"]["chapter"] == 2 and "暗记" in d["item"]["note"]

    # T3 读回：文件真的落盘，且内容与返回一致
    assert target.is_file()
    on_disk = json.loads(target.read_text(encoding="utf-8"))
    assert len(on_disk["items"]) == 1
    row = on_disk["items"][0]
    assert row["chapter"] == 2 and row["note"] == "章末压灯芯改成停在暗记上"
    assert "灯芯" in row["evidence"]
    assert row["by"] == "人审"


def test_add_revision_idempotent(client, auth, book):
    bid = book["id"]
    body = {"chapter": 3, "note": "把「一钱二分」统一成「一钱五分」"}
    first = client.post(f"/api/books/{bid}/revisions", json=body, headers=auth)
    assert first.status_code == 200, first.text
    assert first.json()["skipped"] is False
    again = client.post(f"/api/books/{bid}/revisions", json=body, headers=auth)
    assert again.status_code == 200, again.text
    assert again.json()["skipped"] is True, again.text
    assert again.json()["total"] == 1, again.text

    root = _book_root(client, auth, bid)
    items = json.loads((root / "canon" / "改稿经验.json").read_text(encoding="utf-8"))["items"]
    assert len(items) == 1, items


def test_list_revisions_filter_and_order(client, auth, book):
    bid = book["id"]
    for ch, note in ((1, "甲"), (2, "乙"), (3, "丙")):
        r = client.post(f"/api/books/{bid}/revisions",
                        json={"chapter": ch, "note": f"第{ch}章改动{note}"}, headers=auth)
        assert r.status_code == 200, r.text

    allr = client.get(f"/api/books/{bid}/revisions", headers=auth)
    assert allr.status_code == 200, allr.text
    d = allr.json()
    assert d["ok"] is True and d["count"] == 3, d
    assert [x["chapter"] for x in d["revisions"]] == [3, 2, 1], d["revisions"]

    before = client.get(f"/api/books/{bid}/revisions?before_chapter=3", headers=auth)
    assert before.status_code == 200, before.text
    got = [x["chapter"] for x in before.json()["revisions"]]
    assert got == [2, 1], got          # 与装配层 list_revisions 同口径：只取本章之前
    assert before.json()["mode"] == "before_chapter=3"


def test_list_limit_clamped(client, auth, book):
    bid = book["id"]
    r = client.get(f"/api/books/{bid}/revisions?limit=999", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["count"] <= 50


def test_revisions_empty_book_returns_empty_list(client, auth, book):
    bid = book["id"]
    r = client.get(f"/api/books/{bid}/revisions", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["revisions"] == [] and r.json()["count"] == 0


def test_revisions_require_auth(client, book):
    bid = book["id"]
    r1 = client.post(f"/api/books/{bid}/revisions", json={"chapter": 1, "note": "x"})
    assert r1.status_code in (401, 403), r1.text
    r2 = client.get(f"/api/books/{bid}/revisions")
    assert r2.status_code in (401, 403), r2.text


def test_revisions_other_user_cannot_write(client, auth, book):
    bid = book["id"]
    other = _other_user_headers(client)
    r = client.post(f"/api/books/{bid}/revisions",
                    json={"chapter": 1, "note": "越权写"}, headers=other)
    assert r.status_code == 404, r.text
    r2 = client.get(f"/api/books/{bid}/revisions", headers=other)
    assert r2.status_code == 404, r2.text
    # 越权失败不能留下文件
    assert not (_book_root(client, auth, bid) / "canon" / "改稿经验.json").exists()


def test_revisions_unknown_book_404(client, auth):
    r = client.post("/api/books/nope-revisions/revisions",
                    json={"chapter": 1, "note": "x"}, headers=auth)
    assert r.status_code == 404, r.text


def test_revision_payload_validation(client, auth, book):
    bid = book["id"]
    assert client.post(f"/api/books/{bid}/revisions",
                       json={"chapter": 0, "note": "x"}, headers=auth).status_code == 422
    assert client.post(f"/api/books/{bid}/revisions",
                       json={"chapter": 1, "note": ""}, headers=auth).status_code == 422
    assert client.post(f"/api/books/{bid}/revisions",
                       json={"note": "缺章号"}, headers=auth).status_code == 422


def test_revision_does_not_touch_formal_chapters(client, auth, book):
    """只写 canon/改稿经验.json：正式章目录不新增/不修改文件。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    chdir = root / "chapters"
    before = {p.name: p.stat().st_size for p in chdir.glob("*.md")} if chdir.is_dir() else {}

    r = client.post(f"/api/books/{bid}/revisions",
                    json={"chapter": 1, "note": "只记经验，不动正文"}, headers=auth)
    assert r.status_code == 200, r.text

    after = {p.name: p.stat().st_size for p in chdir.glob("*.md")} if chdir.is_dir() else {}
    assert before == after, (before, after)


def test_revisions_file_survives_broken_json(client, auth, book):
    """文件被写坏时不炸 500，按空处理（文件即真源的容错口径）。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _p = root / "canon" / "改稿经验.json"
    _p.parent.mkdir(parents=True, exist_ok=True)
    _p.write_text("{ not json", encoding="utf-8")

    r = client.get(f"/api/books/{bid}/revisions", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["revisions"] == []

    fixed = client.post(f"/api/books/{bid}/revisions",
                        json={"chapter": 1, "note": "坏文件后再写一条"}, headers=auth)
    assert fixed.status_code == 200, fixed.text
    on_disk = json.loads(_p.read_text(encoding="utf-8"))
    assert len(on_disk["items"]) == 1, on_disk

