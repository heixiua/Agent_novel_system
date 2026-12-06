"""第七轮 O1/O2/O5 的后端回归。"""
from __future__ import annotations

import os
from pathlib import Path


def test_book_content_root_stored_relative(client, auth):
    r = client.post("/api/books", json={"name": "O1相对路径书", "genre": "test"}, headers=auth)
    assert r.status_code == 200, r.text
    b = r.json()["book"]
    rel = b.get("content_root_rel")
    assert rel and not Path(rel).is_absolute()
    assert b.get("content_root_external") is False
    assert Path(b["content_root"]).is_dir()
    client.delete(f"/api/books/{b['id']}", headers=auth)


def test_normalize_book_root_copy_scenario(tmp_path):
    from lib.book_paths import normalize_book_root

    data = tmp_path / "new_data"
    old = tmp_path / "old_data" / "owner1" / "book1"
    new = data / "owner1" / "book1"
    new.mkdir(parents=True)
    old.mkdir(parents=True)
    rel, external = normalize_book_root(str(old), "owner1", "book1", data_path=data)
    assert (rel, external) == ("owner1/book1", False)

    outside = tmp_path / "outside" / "book"
    outside.mkdir(parents=True)
    rel2, external2 = normalize_book_root(str(outside), "owner2", "book2", data_path=data)
    assert external2 is True
    assert Path(rel2) == outside


def test_health_reports_data_dir_source(client, monkeypatch):
    monkeypatch.setenv("MOAN_DATA_DIR_SOURCE", "LOCALAPPDATA")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["data_dir_source"] == "LOCALAPPDATA"
    monkeypatch.setenv("MOAN_DATA_DIR_SOURCE", "DATA_DIR")
    assert client.get("/api/health").json()["data_dir_source"] == "DATA_DIR"


def test_open_data_dir_opens_current_data_dir(client, auth, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(path), raising=False)
    r = client.post("/api/system/open-data-dir", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert opened and Path(opened[0]).name

    def boom(_path):
        raise OSError("no explorer")

    monkeypatch.setattr(os, "startfile", boom, raising=False)
    r2 = client.post("/api/system/open-data-dir", headers=auth)
    assert r2.status_code == 500
