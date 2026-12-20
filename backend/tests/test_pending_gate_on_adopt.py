"""采纳路径的新实体门禁（bug1：新命名角色不能直接进正式卡）。

场景还原：第 4 章「吴贴书」出现 32 次，章纲卡没有、characters.json 里也没有，
最后只能手改 characters.json —— 因为多角色场景模拟关掉时，采纳路径完全没跑新实体回写。

覆盖：
- 采纳后正文里的新角色进 canon/待确认实体.json（status=待确认 + 原文引文 + 章号）
- 正式卡（characters.json）不出现该名字，文件也不被创建
- 已登记角色不产生候选；重复采纳幂等
- 已提升条目不被回写打扰（人审结论优先）
- 对话 write_asset 不能整份覆写正式卡
- 之后走 promote 接口才建卡（门禁闭环，而不是"永远建不了卡"）

注意：模块级不 import lib.*/server.*，只在函数/fixture 内 import。
"""
import json
from pathlib import Path


def _book_root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    book = d.get("book") or d
    return Path(book["content_root"])


def _seed_chapters(root: Path, n: int = 1) -> None:
    (root / "chapters").mkdir(parents=True, exist_ok=True)
    (root / "chapters" / "第01章.md").write_text("第1章正文。周砚推开门。", encoding="utf-8")


def _seed_characters(root: Path, names: list[str]) -> None:
    (root / "canon").mkdir(parents=True, exist_ok=True)
    rows = [{"id": n, "name": n, "role": "", "description": "", "voice": ""} for n in names]
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": rows}, ensure_ascii=False, indent=2), encoding="utf-8")


def _seed_pending(root: Path, items: list[dict]) -> Path:
    p = root / "canon" / "待确认实体.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": 1, "updated_at": "", "items": items},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _draft(root: Path, name: str, chapter: int, text: str) -> str:
    d = root / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    # 2026-12-19 A1 人审闸口：本文件测的是实体门禁，草稿按已过审（check.pass=true）构造
    (d / name).write_text(json.dumps({"chapter": chapter, "text": text,
                                      "created_at": "2026-12-11T00:00:00",
                                      "check": {"pass": True, "p1_count": 0, "p2_count": 0}},
                                     ensure_ascii=False), encoding="utf-8")
    return name


NEW_ROLE_TEXT = (
    "第2章正文。周砚把纸推过去。\n"
    "吴贴书道：「这名字写得不对，贴书两个字要压在名下。」\n"
    "周砚没抬头，笔尖在纸上顿了半拍。\n"
    "吴贴书又说：「你要是照这样交上去，胡师爷一眼就看出来。」\n"
    "吴贴书把袖口往上撸了撸，露出半截发青的手腕。\n"
)


def test_adopt_sends_new_role_to_pending_not_formal_card(client, auth, book):
    """新命名角色走采纳路径：先进待确认，正式卡一个字不写。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    _seed_characters(root, ["周砚"])
    name = _draft(root, "ch02_20261211_000000.json", 2, NEW_ROLE_TEXT)

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True
    assert d["new_entities"]["from_text"]["names"] == ["吴贴书"], d["new_entities"]

    # T3：待确认文件真的落盘，字段齐全、可追溯
    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    rows = [x for x in pend["items"] if x["name"] == "吴贴书"]
    assert len(rows) == 1, pend
    row = rows[0]
    assert row["kind"] == "角色" and row["status"] == "待确认"
    assert row["seen_in"] == [2]
    assert any("贴书两个字要压在名下" in q for q in row["evidence_quotes"]), row
    assert row["confidence"] == "low" and row["source"] == "正文名词扫描"

    # 正式卡不许出现新名字（文件只有原有一个角色，条目数不变）
    chars = json.loads((root / "canon" / "characters.json").read_text(encoding="utf-8"))["characters"]
    assert [c["name"] for c in chars] == ["周砚"], chars


def test_adopt_creates_no_characters_json_when_missing(client, auth, book):
    """书里原本没有 characters.json：采纳也不能顺手建出正式卡文件。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    assert not (root / "canon" / "characters.json").exists()
    name = _draft(root, "ch02_20261211_000001.json", 2, NEW_ROLE_TEXT)

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    assert not (root / "canon" / "characters.json").exists(), "采纳不许建正式卡"
    assert (root / "canon" / "待确认实体.json").is_file()


def test_single_occurrence_name_is_filtered(client, auth, book):
    """只出现一次的名字多半是误切（「边上两道」），不进待确认。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    _seed_characters(root, ["周砚"])
    text = "第2章正文。周砚把纸推过去，旧痕横在指根往上两寸，边上两道新的浅些。"
    name = _draft(root, "ch02_20261211_000009.json", 2, text)

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["new_entities"]["from_text"]["names"] == [], r.json()


def test_known_roles_produce_no_candidates(client, auth, book):
    """已登记角色（含同名字尾的常见写法）不产生待确认噪声。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    _seed_characters(root, ["周砚", "胡师爷", "陈七"])
    text = ("第2章正文。周砚道：「册子呢。」胡师爷道：「在案上。」"
            "陈七说：「茶凉了。」")
    name = _draft(root, "ch02_20261211_000002.json", 2, text)

    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["new_entities"]["from_text"]["names"] == []
    assert not (root / "canon" / "待确认实体.json").exists()


def test_adopt_twice_is_idempotent(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    _seed_characters(root, ["周砚"])
    n1 = _draft(root, "ch02_20261211_000003.json", 2, NEW_ROLE_TEXT)
    assert client.post(f"/api/books/{bid}/drafts/{n1}/adopt", headers=auth).status_code == 200
    n2 = _draft(root, "ch02_20261211_000004.json", 2, NEW_ROLE_TEXT)
    r = client.post(f"/api/books/{bid}/drafts/{n2}/adopt", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["new_entities"]["from_text"]["added"] == 0, r.json()

    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    rows = [x for x in pend["items"] if x["name"] == "吴贴书"]
    assert len(rows) == 1 and rows[0]["seen_in"] == [2], pend


def test_promoted_entry_not_disturbed_by_adopt(client, auth, book):
    """已提升（人审过）的条目：再采纳同章正文也不改状态、不重复建。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    _seed_characters(root, ["周砚", "吴贴书"])
    _seed_pending(root, [{
        "kind": "角色", "name": "吴贴书", "seen_in": [2], "evidence_quotes": ["旧引文"],
        "possible_match": "", "status": "已提升", "confidence": "low",
        "promoted_to": "canon/characters.json::吴贴书",
        "promoted_at": "2026-12-11T00:00:00",
    }])
    name = _draft(root, "ch02_20261211_000005.json", 2, NEW_ROLE_TEXT)
    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth)
    assert r.status_code == 200, r.text

    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    row = next(x for x in pend["items"] if x["name"] == "吴贴书")
    assert row["status"] == "已提升", row
    assert row["evidence_quotes"] == ["旧引文"], row


def test_after_pending_human_promote_creates_card(client, auth, book):
    """门禁不是死墙：待确认之后人调 promote，正式卡才出现。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_chapters(root)
    _seed_characters(root, ["周砚"])
    name = _draft(root, "ch02_20261211_000006.json", 2, NEW_ROLE_TEXT)
    assert client.post(f"/api/books/{bid}/drafts/{name}/adopt", headers=auth).status_code == 200

    r = client.post(f"/api/books/{bid}/entities/promote",
                    json={"kind": "角色", "name": "吴贴书"}, headers=auth)
    assert r.status_code == 200, r.text
    chars = json.loads((root / "canon" / "characters.json").read_text(encoding="utf-8"))["characters"]
    assert "吴贴书" in [c["name"] for c in chars]
    got = next(c for c in chars if c["name"] == "吴贴书")
    assert "贴书两个字" in got["source"]["evidence_quote"]

    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    row = next(x for x in pend["items"] if x["name"] == "吴贴书")
    assert row["status"] == "已提升" and row["promoted_to"] == "canon/characters.json::吴贴书"


def test_chat_cannot_overwrite_formal_cards(tmp_path):
    """对话 write_asset 整份覆写正式卡：门禁直接拦，不给理由绕。"""
    from server.services.chat_service import guard_proposal

    for target in ("canon/characters.json", "canon/locations.json",
                   "canon/items.json", "canon/待确认实体.json"):
        r = guard_proposal({"op": "write_asset", "target": target,
                            "content": '{"characters":[]}'}, tmp_path)
        assert r["ok"] is False, (target, r)
        assert "entities/promote" in r["reason"], r["reason"]

    # 普通设定 md 不受影响
    ok = guard_proposal({"op": "write_asset", "target": "canon/设定.md",
                         "content": "# 设定\n"}, tmp_path)
    assert ok["ok"] is True, ok
