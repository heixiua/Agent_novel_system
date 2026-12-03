"""数据安全核心测试：原子插入 / 文件缺失 409 / 对账 / 备份恢复。

对应豆包审查 ①②⑦。全部用隔离 data_dir，不碰真实书库。
"""
from __future__ import annotations

import urllib.parse
from pathlib import Path

import pytest


def _mkch(client, auth, bid, n, text, title=""):
    r = client.post(f"/api/books/{bid}/chapters",
                    json={"number": n, "title": title, "text": text}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def _root(client, auth, bid) -> Path:
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    return Path((info.get("book") or info)["content_root"])


# ---------------- ① 原子插入 ----------------

def test_insert_chapter_preserves_all_text(client, auth, book):
    """中间插入一章：原有正文一字不丢，章号正确顺延。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "甲章")
    _mkch(client, auth, bid, 2, "乙章")
    _mkch(client, auth, bid, 3, "丙章")

    r = client.post(f"/api/books/{bid}/chapters/insert",
                    json={"anchor": 1, "where": "below"}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["inserted"] == 2

    texts = {n: client.get(f"/api/books/{bid}/chapters/{n}", headers=auth).json()["text"]
             for n in (1, 2, 3, 4)}
    assert texts[1] == "甲章"
    assert texts[2] == ""        # 新插入的空章
    assert texts[3] == "乙章"
    assert texts[4] == "丙章"


def test_insert_at_top_shifts_all(client, auth, book):
    """在最前面插入：全部顺延，正文不丢。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "一")
    _mkch(client, auth, bid, 2, "二")
    r = client.post(f"/api/books/{bid}/chapters/insert",
                    json={"anchor": 1, "where": "above"}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["inserted"] == 1
    assert client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()["text"] == ""
    assert client.get(f"/api/books/{bid}/chapters/2", headers=auth).json()["text"] == "一"
    assert client.get(f"/api/books/{bid}/chapters/3", headers=auth).json()["text"] == "二"


def test_insert_anchor_missing_404(client, auth, book):
    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    r = client.post(f"/api/books/{bid}/chapters/insert",
                    json={"anchor": 99, "where": "below"}, headers=auth)
    assert r.status_code == 404


def _four_chapters(client, auth, bid):
    for n, text in ((1, "甲"), (2, "乙"), (3, "丙"), (4, "丁")):
        _mkch(client, auth, bid, n, text)


def _assert_four_intact(client, auth, bid, root: Path):
    texts = {n: client.get(f"/api/books/{bid}/chapters/{n}", headers=auth).json()["text"]
             for n in (1, 2, 3, 4)}
    assert texts == {1: "甲", 2: "乙", 3: "丙", 4: "丁"}
    # DB 索引也没有多/少章
    nums = sorted(c["number"] for c in client.get(f"/api/books/{bid}/chapters", headers=auth).json()["chapters"])
    assert nums == [1, 2, 3, 4]
    # 磁盘不留 .ibak / .tmp / 多余第05章
    chdir = root / "chapters"
    left = sorted(p.name for p in chdir.iterdir()
                  if p.name.endswith(".ibak") or p.name.endswith(".tmp"))
    assert left == [], f"回滚残留临时/备份文件：{left}"
    assert not (chdir / "第05章.md").exists()


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_insert_rename_failure_does_not_delete_originals(client, auth, book, monkeypatch, fail_at):
    """备份改名阶段第 N 次失败：不能把尚未改名的原章当「已落位新文件」删掉。

    2026-12-02 复核复现的回归：第 2 次 rename 失败会把第03章.md 删掉。
    正确实现只删 placed（真正 os.replace 成功的 final）。
    """
    import pathlib

    bid = book["id"]
    _four_chapters(client, auth, bid)
    root = _root(client, auth, bid)

    real_rename = pathlib.Path.rename
    calls = {"n": 0}

    def flaky_rename(self, target):
        calls["n"] += 1
        if calls["n"] == fail_at:
            raise OSError(f"injected rename failure #{fail_at}")
        return real_rename(self, target)

    monkeypatch.setattr(pathlib.Path, "rename", flaky_rename)

    r = client.post(f"/api/books/{bid}/chapters/insert",
                    json={"anchor": 1, "where": "below"}, headers=auth)
    assert r.status_code == 500, r.text
    assert "已回滚" in r.text
    _assert_four_intact(client, auth, bid, root)


def test_insert_replace_failure_rolls_back_all_files(client, auth, book, monkeypatch):
    """os.replace 第 2 次失败：已落位的第 1 个新文件要删，原章全部还原。"""
    bid = book["id"]
    _four_chapters(client, auth, bid)
    root = _root(client, auth, bid)

    from server.routers import chapters as C

    real_replace = C.os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("injected replace failure #2")
        return real_replace(src, dst)

    monkeypatch.setattr(C.os, "replace", flaky_replace)

    r = client.post(f"/api/books/{bid}/chapters/insert",
                    json={"anchor": 1, "where": "below"}, headers=auth)
    assert r.status_code == 500, r.text
    _assert_four_intact(client, auth, bid, root)


# ---------------- ② 文件缺失 409 / 对账 ----------------

def test_missing_file_returns_409_not_empty(client, auth, book):
    """文件被删后必须 409，绝不能在用户眼前返回空正文。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "真实正文")
    root = _root(client, auth, bid)
    (root / "chapters" / "第01章.md").unlink()

    r = client.get(f"/api/books/{bid}/chapters/1", headers=auth)
    assert r.status_code == 409, r.text
    assert "版本历史" in r.text or "reindex" in r.text


def test_export_chapter_missing_409(client, auth, book):
    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    root = _root(client, auth, bid)
    (root / "chapters" / "第01章.md").unlink()
    assert client.get(f"/api/books/{bid}/chapters/1/export", headers=auth).status_code == 409


def test_reindex_adds_and_reports(client, auth, book):
    """磁盘有文件但索引缺失 → 补；索引有文件缺 → 报告 missing。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "甲")
    _mkch(client, auth, bid, 2, "乙")
    root = _root(client, auth, bid)

    # A: 磁盘多一个第 5 章
    (root / "chapters" / "第05章.md").write_text("磁盘独有", encoding="utf-8")
    # B: 删掉第 2 章文件
    (root / "chapters" / "第02章.md").unlink()
    # C: 改第 1 章内容（md5 会陈旧）
    (root / "chapters" / "第01章.md").write_text("甲改", encoding="utf-8")

    r = client.post(f"/api/books/{bid}/reindex", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert 5 in d["added"]
    assert 2 in d["missing"]
    assert 1 in d["fixed_md5"]

    assert client.get(f"/api/books/{bid}/chapters/5", headers=auth).json()["text"] == "磁盘独有"
    assert client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()["text_matches_index"] is True

    # 幂等：再跑一次无新增
    d2 = client.post(f"/api/books/{bid}/reindex", headers=auth).json()
    assert d2["added"] == []


# ---------------- ⑦ 备份 / 恢复 ----------------

def test_backup_restore_roundtrip(client, auth, book):
    """备份 → 破坏 → 恢复：内容完整回来，多余文件消失。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "第一章原文")
    _mkch(client, auth, bid, 2, "第二章原文")
    root = _root(client, auth, bid)

    bp = client.get(f"/api/books/{bid}/backup", headers=auth).json()
    assert bp["ok"] and bp["missing_chapters"] == []
    name = bp["filename"]

    # 破坏
    (root / "chapters" / "第01章.md").write_text("被破坏", encoding="utf-8")
    (root / "chapters" / "第02章.md").unlink()
    (root / "chapters" / "第99章.md").write_text("多余", encoding="utf-8")

    rs = client.post(f"/api/books/{bid}/restore-backup?name={urllib.parse.quote(name)}",
                     headers=auth)
    assert rs.status_code == 200, rs.text
    assert client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()["text"] == "第一章原文"
    assert client.get(f"/api/books/{bid}/chapters/2", headers=auth).json()["text"] == "第二章原文"
    assert client.get(f"/api/books/{bid}/chapters/99", headers=auth).status_code == 404


def test_backup_warns_when_files_missing(client, auth, book):
    """缺文件时备份必须告警，不能让用户以为备份完整。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    root = _root(client, auth, bid)
    (root / "chapters" / "第01章.md").unlink()
    bp = client.get(f"/api/books/{bid}/backup", headers=auth).json()
    assert bp["missing_chapters"] == [1]
    assert "不完整" in bp["note"]


def test_two_backups_same_second_not_overwrite(client, auth, book):
    """同秒连续两次备份不能互相覆盖（豆包抓到的 bug）。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    a = client.get(f"/api/books/{bid}/backup", headers=auth).json()
    b = client.get(f"/api/books/{bid}/backup", headers=auth).json()
    assert a["filename"] != b["filename"], "同秒备份被覆盖了"


def test_restore_rejects_cross_book(client, auth, book, client2_book=None):
    """防穿越：非法名一律 400。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    r = client.post(f"/api/books/{bid}/restore-backup?name=../../etc/passwd", headers=auth)
    assert r.status_code == 400


def test_restore_missing_backup_404(client, auth, book):
    """不存在的备份：文件名不以当前书 slug 开头 → 400（归属校验）；
    以 slug 开头但文件不存在 → 404。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    # 不符合归属 → 400
    r1 = client.post(f"/api/books/{bid}/restore-backup?name=nope_1.zip", headers=auth)
    assert r1.status_code == 400, r1.text
    # 符合归属但不存在 → 404
    b = client.get(f"/api/books/{bid}", headers=auth).json()
    slug = (b.get("book") or b)["slug"]
    r2 = client.post(f"/api/books/{bid}/restore-backup?name={slug}_20990101_000000_000.zip",
                     headers=auth)
    assert r2.status_code == 404, r2.text


def test_restore_rejects_other_book_backup(client, auth, book):
    """豆包审查 ⑦：不能把 B 书的备份恢复到 A 书。"""
    import os

    bid = book["id"]
    _mkch(client, auth, bid, 1, "x")
    r = client.post(f"/api/books/{bid}/restore-backup?name=另一本书_20260101_000000_000.zip",
                    headers=auth)
    assert r.status_code == 400, r.text
    assert "不属于" in r.text


def test_backup_prefix_collision_a_vs_a_b(client, auth):
    """同前缀书名 A / A_B：A 的列表/清理不能误碰 A_B 的备份。

    2026-12-02 复核残留：原实现 startswith(f"{slug}_")，A 会匹配 A_B_...zip。
    """
    from server.services import backup_service as B
    books = {}
    for name in ("边界A", "边界A_B"):
        r = client.post("/api/books", json={"name": name, "genre": "test"}, headers=auth)
        assert r.status_code == 200, r.text
        b = r.json()
        bid = (b.get("book") or b)["id"]
        slug = (b.get("book") or b)["slug"]
        _mkch(client, auth, bid, 1, name)
        books[name] = (bid, slug)

    for name, (bid, slug) in books.items():
        times = 2 if name == "边界A" else 1
        for _ in range(times):
            bp = client.get(f"/api/books/{bid}/backup", headers=auth).json()
            assert bp["ok"], bp

    bid_a, slug_a = books["边界A"]
    bid_ab, slug_ab = books["边界A_B"]
    names_a = [x["name"] for x in client.get(f"/api/books/{bid_a}/backups", headers=auth).json()["backups"]]
    names_ab = [x["name"] for x in client.get(f"/api/books/{bid_ab}/backups", headers=auth).json()["backups"]]
    assert names_a and all(B.backup_belongs_to(slug_a, n) for n in names_a)
    assert names_ab and all(B.backup_belongs_to(slug_ab, n) for n in names_ab)
    assert not any(n.startswith(f"{slug_ab}_") for n in names_a), f"A 列表串入了 A_B 的备份：{names_a}"

    # 直接跑 A 的清理，A_B 的备份必须原样保留
    bdir = B._backup_root() / client.get("/api/auth/me", headers=auth).json()["user"]["id"]
    B._prune(bdir, slug_a, keep=1)
    ab_files = [p for p in bdir.glob(f"{slug_ab}_*.zip")]
    assert ab_files, "A_B 的备份被 A 的 _prune 误删了"


def test_old_second_level_backup_listed_and_restorable(client, auth, book):
    """升级前的秒级备份（<slug>_YYYYMMDD_HHMMSS.zip）不能被新正则在门外。

    2026-12-02 复审：真实 storage 里还有 `恢复测试书_20261202_024021.zip` /
    `我在南梁写死法_20261202_022647.zip`，只认毫秒格式会导致「文件在、列表空、
    恢复报不属于」。
    """
    import shutil

    from server.services import backup_service as B

    bid = book["id"]
    _mkch(client, auth, bid, 1, "旧备份恢复正文")
    bp = client.get(f"/api/books/{bid}/backup", headers=auth).json()
    assert bp["ok"], bp

    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    slug = b["slug"]
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]
    bdir = B._backup_root() / uid

    # 复制成旧格式：秒级时间戳，无毫秒段
    old_name = f"{slug}_20261202_024021.zip"
    old_path = bdir / old_name
    shutil.copy2(bp["path"], old_path)
    try:
        assert B.backup_belongs_to(slug, old_name) is True
        listed = [x["name"] for x in client.get(f"/api/books/{bid}/backups", headers=auth).json()["backups"]]
        assert old_name in listed, f"旧格式备份没出现在列表：{listed}"

        dl = client.get(f"/api/books/{bid}/backup/download?name={old_name}", headers=auth)
        assert dl.status_code == 200, dl.text
        assert dl.json()["bytes"] > 0

        rs = client.post(f"/api/books/{bid}/restore-backup?name={old_name}", headers=auth)
        assert rs.status_code == 200, rs.text
        assert client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()["text"] == "旧备份恢复正文"
    finally:
        old_path.unlink(missing_ok=True)


# ---------------- ⑦ 整书导出 ----------------

def test_export_book_md_and_txt(client, auth, book):
    """整书导出：md/txt 两种格式都能出，章数正确，非法格式被拒。"""
    bid = book["id"]
    _mkch(client, auth, bid, 1, "第一章正文")
    _mkch(client, auth, bid, 2, "第二章正文")

    md = client.get(f"/api/books/{bid}/export?fmt=md", headers=auth)
    assert md.status_code == 200, md.text
    d = md.json()
    assert d["chapters"] == 2
    assert "第一章正文" in d["text"]
    assert d["text"].startswith("# ")  # md 有书名标题
    assert d["missing_files"] == []
    assert d["bytes"] > 0

    txt = client.get(f"/api/books/{bid}/export?fmt=txt", headers=auth)
    assert txt.status_code == 200
    assert "第一章正文" in txt.json()["text"]
    assert not txt.json()["text"].startswith("# ")

    bad = client.get(f"/api/books/{bid}/export?fmt=pdf", headers=auth)
    assert bad.status_code == 400
