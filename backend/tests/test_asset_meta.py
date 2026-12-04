"""设定卡结构化字段：别名 / 标签 / 核心属性。

用户验收标准是「按钮必须真的能用」，所以这里验证的是**点下去真的落库、读回还在**，
不是"接口返回 ok"——落盘读回是重灾区（T3）。
"""
from __future__ import annotations


def test_asset_meta_roundtrip(client, auth, book):
    bid = book["id"]
    r = client.post(
        f"/api/books/{bid}/assets",
        json={
            "kind": "setting",
            "name": "雨夜城",
            "summary": "常年下雨的城",
            "text": "# 雨夜城\n\n城墙终年湿透。\n",
            "aliases": ["雨城", "水城"],
            "tags": ["主要场景"],
            "attributes": [{"k": "气候", "v": "常年降雨"}, {"k": "人口", "v": "八十万"}],
        },
        headers=auth,
    )
    assert r.status_code == 200, r.text
    aid = r.json()["asset"]["id"]

    got = client.get(f"/api/books/{bid}/assets/{aid}", headers=auth)
    assert got.status_code == 200, got.text
    a = got.json()["asset"]
    assert a["aliases"] == ["雨城", "水城"]
    assert a["tags"] == ["主要场景"]
    assert a["attributes"] == [{"k": "气候", "v": "常年降雨"}, {"k": "人口", "v": "八十万"}]
    # 正文没被元数据污染
    assert got.json()["text"].startswith("# 雨夜城")


def test_asset_meta_patch_and_rename(client, auth, book):
    bid = book["id"]
    aid = client.post(
        f"/api/books/{bid}/assets",
        json={"kind": "character", "name": "陈皮", "summary": "老刑警"},
        headers=auth,
    ).json()["asset"]["id"]

    # 重命名（列表 ⋮ → 重命名 走的就是这条）
    r = client.patch(f"/api/books/{bid}/assets/{aid}", json={"name": "陈皮皮"}, headers=auth)
    assert r.status_code == 200 and r.json()["asset"]["name"] == "陈皮皮"

    # 追加属性 + 改别名
    r = client.patch(
        f"/api/books/{bid}/assets/{aid}",
        json={"aliases": ["老陈"], "attributes": [{"k": "年龄", "v": "42"}]},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    a = r.json()["asset"]
    assert a["aliases"] == ["老陈"]
    assert a["attributes"] == [{"k": "年龄", "v": "42"}]
    assert a["tags"] == []  # 不传就不动


def test_asset_meta_rejects_blank_rows(client, auth, book):
    """空别名/空属性名不落库（前端也会滤，但后端必须自己兜）。"""
    bid = book["id"]
    r = client.post(
        f"/api/books/{bid}/assets",
        json={
            "kind": "item",
            "name": "断刀",
            "aliases": ["", "  "],
            "attributes": [{"k": "", "v": "无主"}, {"k": "  ", "v": "x"}, {"k": "重量", "v": "三斤"}],
        },
        headers=auth,
    )
    assert r.status_code == 200, r.text
    a = r.json()["asset"]
    assert a["aliases"] == []
    assert a["attributes"] == [{"k": "重量", "v": "三斤"}]


def test_asset_meta_corrupted_json_does_not_500(client, auth, book):
    """老库/手改坏了的 JSON 列不能让列表接口崩（列表一崩整页白屏）。"""
    import sqlite3

    from lib.config import settings

    bid = book["id"]
    aid = client.post(
        f"/api/books/{bid}/assets", json={"kind": "place", "name": "北境"}, headers=auth
    ).json()["asset"]["id"]

    db_path = settings.database_url.replace("sqlite+aiosqlite:///", "")
    con = sqlite3.connect(db_path)
    con.execute("UPDATE assets SET aliases='{坏掉的', tags='null', attributes='\"x\"' WHERE id=?", (aid,))
    con.commit()
    con.close()

    r = client.get(f"/api/books/{bid}/assets", headers=auth)
    assert r.status_code == 200, r.text
    row = next(a for a in r.json()["assets"] if a["id"] == aid)
    assert row["aliases"] == [] and row["tags"] == [] and row["attributes"] == []
