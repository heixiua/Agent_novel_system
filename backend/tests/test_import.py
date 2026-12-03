"""旧稿导入回归：拆章规则 + dry_run 预览 + 真导入落盘。

用户迁移 100 章旧稿是付费理由之一，拆错章比不导入更糟（要手工重来），
所以这里既测解析器，也测接口落盘与索引一致。
"""
from __future__ import annotations


def test_parse_by_heading():
    from server.services import import_service

    text = (
        "书名：测试\n作者：某人\n\n"
        "第一章 雨夜\n\n雨下了一整夜，他把伞收起来。\n\n"
        "第二章 灯下\n\n灯下有人在写字，写的是旧事。\n\n"
        "第三章 出城\n\n城门外一片白。\n"
    ).encode("utf-8")

    r = import_service.parse(text)
    assert r.ok, r.error
    assert r.mode == "heading"
    assert len(r.chapters) == 3
    assert r.chapters[0].title.startswith("第一章")
    assert "雨下了一整夜" in r.chapters[0].text
    # 标题行不该留在正文里
    assert not r.chapters[0].text.startswith("第一章")


def test_parse_gbk_and_length_mode():
    from server.services import import_service

    raw = ("没有章节标题的一段话。" * 400).encode("gb18030")
    r = import_service.parse(raw, mode="auto", target_chars=800)
    assert r.ok, r.error
    assert r.mode == "length"
    assert len(r.chapters) >= 2
    assert "编码" in r.note


def test_import_dry_run_then_real(client, auth):
    text = (
        "第一章 开端\n\n" + "他推开门，屋里很暗。" * 30 + "\n\n"
        "第二章 转身\n\n" + "她回头看了一眼。" * 30 + "\n"
    ).encode("utf-8")

    files = {"file": ("旧稿.txt", text, "text/plain")}
    data = {"name": "导入测试书", "mode": "auto", "dry_run": "true"}
    r = client.post("/api/books/import", files=files, data=data, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dry_run"] is True and body["count"] == 2

    files = {"file": ("旧稿.txt", text, "text/plain")}
    data = {"name": "导入测试书", "mode": "auto", "dry_run": "false"}
    r2 = client.post("/api/books/import", files=files, data=data, headers=auth)
    assert r2.status_code == 200, r2.text
    res = r2.json()
    assert res["chapters"] == 2
    bid = res["book"]["id"]

    # 章节索引与磁盘一致
    chs = client.get(f"/api/books/{bid}/chapters", headers=auth).json()["chapters"]
    assert len(chs) == 2
    first = client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()
    assert "他推开门" in first["text"]
    assert first["text_matches_index"] is True

    # 字数口径：预览与入库必须是同一个数（审查 P3，曾经预览 53 / 入库 68）
    assert body["total_chars"] == res["total_chars"], (body["total_chars"], res["total_chars"])
    assert sum(c["word_count"] for c in chs) == body["total_chars"], (
        [c["word_count"] for c in chs], body["total_chars"]
    )

    client.delete(f"/api/books/{bid}", headers=auth)


def test_import_rejects_empty(client, auth):
    r = client.post("/api/books/import",
                    files={"file": ("empty.txt", b"", "text/plain")},
                    data={"dry_run": "true"}, headers=auth)
    assert r.status_code == 400
