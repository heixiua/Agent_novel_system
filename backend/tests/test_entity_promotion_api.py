"""待确认实体 → 正式卡人审提升（POST /api/books/{id}/entities/promote）。

覆盖：三类提升成功 + 落盘读回一致 + 正式卡结构、待确认条目标「已提升」并留痕、
重复提升拒绝、不存在拒绝、正式卡重名拒绝、鉴权（未登录 / 别人的书 / 不存在的书）、
参数校验、坏 JSON 不炸 500、不调接口就不建卡（不自动提升）、不碰正式章。

注意：模块级不 import lib.*/server.*，只在函数/fixture 内 import（AGENTS.md 测试规矩）。
"""
import json
from pathlib import Path


def _book_root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    book = d.get("book") or d
    return Path(book["content_root"])


def _seed_pending(root: Path, items: list) -> Path:
    """造 canon/待确认实体.json（模拟 scene_sim 落盘结果，文件即真源）。"""
    p = root / "canon" / "待确认实体.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"version": 1, "updated_at": "2026-12-10T14:23:51",
           "items": items}
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _pending_item(kind: str, name: str, seen_in=(2,), quotes=None, **extra) -> dict:
    item = {"kind": kind, "name": name, "seen_in": list(seen_in),
            "evidence_quotes": list(quotes or []), "possible_match": "",
            "status": "待确认", "confidence": "medium"}
    item.update(extra)
    return item


def _other_user_headers(client):
    import os as _os

    uname = "ent" + _os.urandom(3).hex()
    r = client.post("/api/auth/register",
                    json={"username": uname, "password": "Ent#2026xxx", "display_name": "e"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def _promote(client, auth, bid, **body):
    return client.post(f"/api/books/{bid}/entities/promote", json=body, headers=auth)


def test_promote_place_writes_card_and_marks_pending(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item(
        "地点", "县前街中段陈七茶摊", seen_in=[2, 3],
        quotes=["陈七把茶摊挪到县前街中段，芦苇棚下支两张矮桌。"],
        possible_match="县前街")])

    r = _promote(client, auth, bid, kind="地点", name="县前街中段陈七茶摊")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["saved_to"] == "canon/locations.json", d
    assert d["name"] == "县前街中段陈七茶摊" and d["kind"] == "地点"

    # T3：正式卡真的落盘，结构与现有 locations.json 一致
    loc_path = root / "canon" / "locations.json"
    assert loc_path.is_file()
    locs = json.loads(loc_path.read_text(encoding="utf-8"))["locations"]
    assert len(locs) == 1, locs
    card = locs[0]
    assert set(card) >= {"name", "type", "description", "region", "source"}
    assert card["name"] == "县前街中段陈七茶摊"
    assert card["type"] == "" and card["region"] == ""      # 事实字段留空交人补，不猜
    src = card["source"]
    assert src["promoted_from"] == "canon/待确认实体.json"
    assert src["seen_in"] == [2, 3]
    assert "芦苇棚" in src["evidence_quote"]
    assert src["promoted_at"]

    # 待确认条目改「已提升」，留可追溯指针
    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    row = pend["items"][0]
    assert row["status"] == "已提升"
    assert row["promoted_to"] == "canon/locations.json::县前街中段陈七茶摊"
    assert row["promoted_at"]
    assert row["seen_in"] == [2, 3] and "芦苇棚" in row["evidence_quotes"][0]


def test_promote_character_with_as_name(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item(
        "角色", "茶摊陈七", quotes=["陈七缩了缩脖子，没敢应声。"])])

    r = _promote(client, auth, bid, kind="角色", name="茶摊陈七", as_name="陈七")
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "陈七", r.json()

    chars = json.loads((root / "canon" / "characters.json").read_text(encoding="utf-8"))["characters"]
    assert len(chars) == 1
    c = chars[0]
    assert c["id"] == "陈七" and c["name"] == "陈七"
    # 与现有 characters.json 同字段集（空串＝人审待填，不是编造）
    for k in ("role", "description", "voice", "syntax_ban", "want_deep",
              "believes_wrong", "weakness_bait", "tension"):
        assert c[k] == "", (k, c[k])
    assert "缩了缩脖子" in c["source"]["evidence_quote"]

    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    assert pend["items"][0]["promoted_as"] == "陈七"
    assert pend["items"][0]["promoted_to"] == "canon/characters.json::陈七"


def test_promote_item_keeps_state_shape(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("物品", "糙米口袋", seen_in=[2, 4], quotes=[])])

    r = _promote(client, auth, bid, kind="物品", name="糙米口袋")
    assert r.status_code == 200, r.text

    items = json.loads((root / "canon" / "items.json").read_text(encoding="utf-8"))["items"]
    card = items[0]
    assert set(card) >= {"name", "kind", "owner", "state", "source"}
    assert card["name"] == "糙米口袋"
    assert set(card["state"]) == {"unit", "price", "scarcity"}
    assert card["source"]["seen_in"] == [2, 4]
    assert card["source"]["evidence_quote"] == ""


def test_promote_twice_rejected(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "河工段堤脚")])

    first = _promote(client, auth, bid, kind="地点", name="河工段堤脚")
    assert first.status_code == 200, first.text
    again = _promote(client, auth, bid, kind="地点", name="河工段堤脚")
    assert again.status_code == 400, again.text
    assert "已提升" in again.json()["detail"], again.json()

    locs = json.loads((root / "canon" / "locations.json").read_text(encoding="utf-8"))["locations"]
    assert len(locs) == 1, "重复提升不能建出第二张卡"


def test_promote_unknown_name_rejected(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "县前街")])

    r = _promote(client, auth, bid, kind="地点", name="不存在的街")
    assert r.status_code == 400, r.text
    assert "没有" in r.json()["detail"], r.json()
    assert not (root / "canon" / "locations.json").exists()


def test_promote_wrong_kind_rejected(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "县前街")])

    r = _promote(client, auth, bid, kind="组织", name="县前街")
    assert r.status_code == 400, r.text
    assert "kind" in r.json()["detail"]


def test_promote_existing_card_name_rejected(client, auth, book):
    """正式卡已有同名 → 不重复建卡、不自动合并（冲突交人判）。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "户房值房内", possible_match="户房值房")])
    canon = root / "canon"
    canon.mkdir(parents=True, exist_ok=True)
    (canon / "locations.json").write_text(json.dumps({"locations": [
        {"name": "户房值房内", "type": "官署", "description": "旧卡", "region": "青溪县衙前院"}
    ]}, ensure_ascii=False, indent=2), encoding="utf-8")

    r = _promote(client, auth, bid, kind="地点", name="户房值房内")
    assert r.status_code == 400, r.text
    assert "已有" in r.json()["detail"], r.json()

    locs = json.loads((canon / "locations.json").read_text(encoding="utf-8"))["locations"]
    assert len(locs) == 1 and locs[0]["description"] == "旧卡", "原卡不能被改写"
    # 拒绝时待确认条目状态不动
    pend = json.loads((canon / "待确认实体.json").read_text(encoding="utf-8"))
    assert pend["items"][0]["status"] == "待确认"


def test_promote_requires_auth_and_ownership(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "县前街")])

    anon = client.post(f"/api/books/{bid}/entities/promote",
                       json={"kind": "地点", "name": "县前街"})
    assert anon.status_code in (401, 403), anon.text

    other = _other_user_headers(client)
    denied = client.post(f"/api/books/{bid}/entities/promote",
                         json={"kind": "地点", "name": "县前街"}, headers=other)
    assert denied.status_code == 404, denied.text

    missing = _promote(client, auth, "nope-entities", kind="地点", name="县前街")
    assert missing.status_code == 404, missing.text

    # 越权/不存在都不能建卡
    assert not (root / "canon" / "locations.json").exists()


def test_promote_payload_validation(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "县前街")])

    assert _promote(client, auth, bid, kind="地点", name="").status_code == 422
    assert _promote(client, auth, bid, name="县前街").status_code == 422
    assert _promote(client, auth, bid, kind="地点").status_code == 422


def test_promote_broken_pending_json_is_400(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    p = root / "canon" / "待确认实体.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{ not json", encoding="utf-8")

    r = _promote(client, auth, bid, kind="地点", name="县前街")
    assert r.status_code == 400, r.text
    assert "解析失败" in r.json()["detail"]


def test_promote_missing_pending_file_is_400(client, auth, book):
    bid = book["id"]
    r = _promote(client, auth, bid, kind="地点", name="县前街")
    assert r.status_code == 400, r.text
    assert "待确认实体" in r.json()["detail"]


def test_pending_alone_creates_no_formal_card(client, auth, book):
    """不调接口就绝不建正式卡（不自动提升）。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("角色", "赵包头"),
                         _pending_item("地点", "工棚"),
                         _pending_item("物品", "名册")])

    assert not (root / "canon" / "characters.json").exists()
    assert not (root / "canon" / "locations.json").exists()
    assert not (root / "canon" / "items.json").exists()
    # 读资产列表也不应把待确认项变成卡（列表只读 canon 正式卡）
    r = client.get(f"/api/books/{bid}/assets", headers=auth)
    assert r.status_code == 200, r.text
    names = {a["name"] for a in r.json()["assets"]}
    assert not ({"赵包头", "工棚", "名册"} & names), names


def test_promote_visible_in_asset_list(client, auth, book):
    """提升后重同步进 DB，设定页立刻能看到新卡（不会只写文件不可见）。"""
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [_pending_item("地点", "青溪码头北栈桥")])

    r = _promote(client, auth, bid, kind="地点", name="青溪码头北栈桥")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["assets_sync"].get("ok") is not False, d["assets_sync"]

    got = client.get(f"/api/books/{bid}/assets?kind=place", headers=auth)
    assert got.status_code == 200, got.text
    names = {a["name"] for a in got.json()["assets"]}
    assert "青溪码头北栈桥" in names, names


def test_promote_leaves_chapters_untouched(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    chdir = root / "chapters"
    before = {p.name: (p.stat().st_size, p.read_bytes()) for p in chdir.glob("*.md")} if chdir.is_dir() else {}
    _seed_pending(root, [_pending_item("地点", "县前街西头")])

    r = _promote(client, auth, bid, kind="地点", name="县前街西头")
    assert r.status_code == 200, r.text

    after = {p.name: (p.stat().st_size, p.read_bytes()) for p in chdir.glob("*.md")} if chdir.is_dir() else {}
    assert before == after, "提升实体不许碰正式章"
