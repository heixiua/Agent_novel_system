"""采纳人审闸口 + Chapter.status 状态机（2026-12-19 全盘升级 A1+A10）。

策略（用户已拍板）：
- check.pass != True（含无 check 的老草稿）→ 默认拒绝采纳（409）；
- 带请求体 {"human_ok": true} → 放行采纳，Chapter.status 记为 review（未过审），
  响应回传 check_pass:false + status:"review"；
- check.pass == true → 正常采纳，Chapter.status 记为 sealed。

注意：模块级不 import lib.*/server.*，只在函数/夹具内 import。
"""
from __future__ import annotations

import json
from pathlib import Path


def _root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    return Path((d.get("book") or d)["content_root"])


_UNSET = object()


def _write_draft(root: Path, name: str, *, chapter: int = 1, text: str = "第1章正文。周砚合上册页。",
                 check=_UNSET) -> str:
    d = root / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    payload: dict = {"chapter": chapter, "text": text, "created_at": "2026-12-19T00:00:00"}
    if check is not _UNSET:
        payload["check"] = check
    (d / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return name


def _chapter_row(client, auth, book_id: str, number: int = 1) -> dict:
    r = client.get(f"/api/books/{book_id}/chapters", headers=auth)
    assert r.status_code == 200, r.text
    rows = [c for c in r.json()["chapters"] if c["number"] == number]
    return rows[0] if rows else {}


def test_adopt_unpassed_rejected_without_human_ok(client, auth, book):
    """用例 a：pass=false 且无 human_ok → 拒绝（4xx），不写正式章。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    name = _write_draft(root, "ch01_gate_a.json", check={"pass": False, "p1_count": 0, "p2_count": 6})

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert 400 <= r.status_code < 500, (r.status_code, r.text)
    assert r.status_code == 409
    assert "未过审" in r.json().get("detail", "")
    assert not (root / "chapters" / "第01章.md").exists()
    assert _chapter_row(client, auth, bid, 1) == {}


def test_adopt_unpassed_with_human_ok_marks_review(client, auth, book):
    """用例 b：pass=false 且 human_ok=true → 200，check_pass:false，status=review。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    text = "第1章人工确认稿。周砚把册页合上。"
    name = _write_draft(root, "ch01_gate_b.json", text=text,
                        check={"pass": False, "p1_count": 0, "p2_count": 6})

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt",
                    json={"human_ok": True}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["check_pass"] is False
    assert body["status"] == "review"
    assert (root / "chapters" / "第01章.md").read_text(encoding="utf-8") == text
    row = _chapter_row(client, auth, bid, 1)
    assert row.get("status") == "review", row


def test_adopt_passed_marks_sealed(client, auth, book):
    """用例 c：pass=true → 200，status=sealed（非 draft）。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    name = _write_draft(root, "ch01_gate_c.json",
                        check={"pass": True, "p1_count": 0, "p2_count": 0})

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["check_pass"] is True
    assert body["status"] == "sealed"
    row = _chapter_row(client, auth, bid, 1)
    assert row.get("status") == "sealed", row


def test_adopt_legacy_draft_without_check_rejected(client, auth, book):
    """用例 d：无 check 字段的老草稿 → 默认拒绝；human_ok=true 才放行并标 review。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    name = _write_draft(root, "ch01_gate_d.json")  # 不传 check

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert 400 <= r.status_code < 500, (r.status_code, r.text)
    assert not (root / "chapters" / "第01章.md").exists()

    r2 = client.post(f"/api/books/{bid}/drafts/{name}/adopt",
                     json={"human_ok": True}, headers=auth)
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["check_pass"] is False and body["status"] == "review"
    assert _chapter_row(client, auth, bid, 1).get("status") == "review"