"""数值总账/时间线单一真源（2026-12-19 全盘升级 A2+A9）。

验收：
- 采纳链路对中文金额（三斗 / 二钱一分）生成非空数值总账，generated_by == chapter_archive.sync_ledger；
- 之后再跑 build_archive 不覆盖数值总账（items 仍在、generated_by 不变）；
- 时间线由 chapter_archive.sync_timeline 生成，build_archive 不覆盖。

注意：模块级不 import lib.*/server.*，只在函数内 import。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    return Path((d.get("book") or d)["content_root"])


def _seed(root: Path) -> None:
    (root / "canon").mkdir(parents=True, exist_ok=True)
    (root / "canon" / "numbers.json").write_text(json.dumps({
        "facts": [
            {"key": "田租", "value": "三斗", "aliases": []},
            {"key": "茶钱", "value": "二钱一分", "aliases": []},
        ]
    }, ensure_ascii=False, indent=2), encoding="utf-8")


_TEXT = "九月十五，周砚付了田租三斗。随后周砚付了茶钱二钱一分。"
_DRAFT = {
    "chapter": 1,
    "text": _TEXT,
    "created_at": "2026-12-19T00:00:00",
    "check": {"pass": True, "p1_count": 0, "p2_count": 0},
}


def _adopt(client, auth, book_id: str, root: Path) -> dict:
    _seed(root)
    (root / "drafts").mkdir(parents=True, exist_ok=True)
    (root / "drafts" / "ch01_ledger.json").write_text(
        json.dumps(_DRAFT, ensure_ascii=False), encoding="utf-8")
    r = client.post(f"/api/books/{book_id}/drafts/ch01_ledger.json/adopt", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def test_case_a_adopt_writes_cn_amounts_to_ledger(client, auth, book):
    """用例 a：采纳后数值总账 items 非空（抽到中文金额），generated_by 为 sync_ledger。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    body = _adopt(client, auth, bid, root)

    lp = root / "canon" / "数值总账.json"
    assert lp.is_file(), "采纳后必须生成 canon/数值总账.json"
    doc = json.loads(lp.read_text(encoding="utf-8"))
    assert doc.get("generated_by") == "chapter_archive.sync_ledger", doc.get("generated_by")
    items = doc.get("items") or []
    assert len(items) >= 2, doc
    names = {it.get("item") for it in items}
    assert {"田租", "茶钱"} <= names, names
    assert body.get("ledger_sync", {}).get("ledger", {}).get("ok") is True


def test_case_b_build_archive_does_not_overwrite_ledger(client, auth, book):
    """用例 b：再跑 build_archive，数值总账不被覆盖成空（items 仍在、generated_by 不变）。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    _adopt(client, auth, bid, root)

    lp = root / "canon" / "数值总账.json"
    before = _md5(lp)
    before_doc = json.loads(lp.read_text(encoding="utf-8"))

    from server.services.archive_build_service import build_archive
    res = build_archive(root)
    assert res.get("ok") is True
    # build_archive 不再声称生成总账/时间线
    assert "canon/数值总账.json" not in (res.get("files") or [])

    after_doc = json.loads(lp.read_text(encoding="utf-8"))
    assert _md5(lp) == before, "build_archive 覆盖了数值总账"
    assert after_doc.get("items"), "数值总账被覆盖成空"
    assert after_doc.get("generated_by") == "chapter_archive.sync_ledger"
    assert len(after_doc["items"]) == len(before_doc["items"])


def test_case_c_timeline_from_sync_timeline_not_overwritten(client, auth, book):
    """用例 c：时间线由 sync_timeline 生成（九月十五），build_archive 不覆盖。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    _adopt(client, auth, bid, root)

    tp = root / "canon" / "时间线.json"
    assert tp.is_file(), "采纳后必须生成 canon/时间线.json"
    doc = json.loads(tp.read_text(encoding="utf-8"))
    assert doc.get("generated_by") == "chapter_archive.sync_timeline", doc.get("generated_by")
    rows = doc.get("chapters") or []
    assert any(int(r.get("chapter") or 0) == 1 and "九月十五" in str(r.get("mark") or "")
               for r in rows), rows

    before = _md5(tp)
    from server.services.archive_build_service import build_archive
    build_archive(root)
    after = json.loads(tp.read_text(encoding="utf-8"))
    assert _md5(tp) == before, "build_archive 覆盖了时间线"
    assert after.get("generated_by") == "chapter_archive.sync_timeline"
    assert any("九月十五" in str(r.get("mark") or "") for r in after.get("chapters") or [])