"""P2 补修 S1 · P2-06 恢复路径 0 字节守卫回归（dist79 / 2026-12-07）。

覆盖 restore（POST /books/{id}/chapters/{n}/restore）：
- 当前章 0 字节 + 有效 .bak：恢复成功，正文等于 .bak，目录不新增 0 字节 .bak；
- .bak 为 0 字节：400，正文不变，不生成新 .bak；
- 当前章非空 + 有效 .bak：恢复前备份字节数等于原文件，恢复后正文等于 .bak。

另补一条 adopt 回归：0 字节目标采纳也不产生 0 字节 .bak（两条路径同口径）。

规矩：lib.*/server.* 一律在函数/fixture 内 import；临时库走 pytest 隔离
DATA_DIR，绝不指向真实库。
"""
from __future__ import annotations

import json
from pathlib import Path


def _root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _chap_dir(root: Path) -> Path:
    d = root / "chapters"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _bak_name(number: int, stamp: str) -> str:
    return f"第{number:02d}章.{stamp}.md.bak"


def _write_bak(root: Path, number: int, stamp: str, text: str) -> Path:
    p = _chap_dir(root) / _bak_name(number, stamp)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def _baks(root: Path, number: int) -> list[Path]:
    return sorted(_chap_dir(root).glob(f"第{number:02d}章.*.md.bak"))


def _zero_byte_baks(root: Path) -> list[Path]:
    return [b for b in _chap_dir(root).glob("*.bak") if b.stat().st_size == 0]


def _read_chapter(client, auth, bid: str, number: int) -> str:
    r = client.get(f"/api/books/{bid}/chapters/{number}", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()["text"]


def test_s1_restore_zero_byte_current_no_zero_bak(client, auth, book):
    """当前章 0 字节 + 有效 .bak：恢复成功；不新增备份，更不产 0 字节 .bak。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    # 0 字节当前章
    cr = client.post(f"/api/books/{bid}/chapters",
                     json={"number": 1, "title": "一", "text": ""}, headers=auth)
    assert cr.status_code == 200, cr.text
    cur = _chap_dir(root) / "第01章.md"
    assert cur.stat().st_size == 0

    bak_text = "备份里恢复回来的有效正文，字数足够。"
    _write_bak(root, 1, "20261207_120000_000", bak_text)
    before = len(_baks(root, 1))

    r = client.post(f"/api/books/{bid}/chapters/1/restore",
                    json={"backup_name": _bak_name(1, "20261207_120000_000")}, headers=auth)
    assert r.status_code == 200, r.text

    # 正文等于 .bak
    assert _read_chapter(client, auth, bid, 1) == bak_text
    # 0 字节当前章不产生新备份：备份数不变
    assert len(_baks(root, 1)) == before
    # 全目录无 0 字节 .bak
    assert _zero_byte_baks(root) == []


def test_s1_restore_zero_byte_bak_rejected_400(client, auth, book):
    """.bak 为 0 字节：400；正文不变；不生成新 .bak。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    orig = "原始正文，恢复被拒后一个字都不能变。"
    cr = client.post(f"/api/books/{bid}/chapters",
                     json={"number": 2, "title": "二", "text": orig}, headers=auth)
    assert cr.status_code == 200, cr.text

    # 0 字节坏备份（测试夹具，不是接口生成的）
    _write_bak(root, 2, "20261207_120000_001", "")
    before = len(_baks(root, 2))

    r = client.post(f"/api/books/{bid}/chapters/2/restore",
                    json={"backup_name": _bak_name(2, "20261207_120000_001")}, headers=auth)
    assert r.status_code == 400, r.text
    assert "备份为空" in str(r.json()["detail"])

    # 正文不变
    assert _read_chapter(client, auth, bid, 2) == orig
    # 接口没有新增 .bak（夹具那张 0 字节 bak 原样留在磁盘上）
    assert len(_baks(root, 2)) == before
    # 除夹具外，接口未再写 0 字节备份
    fresh_zero = [b for b in _baks(root, 2) if b.stat().st_size == 0]
    assert len(fresh_zero) == 1 and fresh_zero[0].name == _bak_name(2, "20261207_120000_001")


def test_s1_restore_nonempty_current_bak_matches_original_bytes(client, auth, book):
    """当前章非空 + 有效 .bak：恢复前备份字节数等于原文件；恢复后正文等于 .bak。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    old = "恢复前的旧正文，字节数固定可比对。"
    cr = client.post(f"/api/books/{bid}/chapters",
                     json={"number": 3, "title": "三", "text": old}, headers=auth)
    assert cr.status_code == 200, cr.text
    cur = _chap_dir(root) / "第03章.md"
    old_bytes = cur.read_bytes()
    assert len(old_bytes) > 0

    bak_text = "备份版本里的新正文，与旧稿不同。"
    _write_bak(root, 3, "20261207_120000_002", bak_text)
    before = len(_baks(root, 3))

    r = client.post(f"/api/books/{bid}/chapters/3/restore",
                    json={"backup_name": _bak_name(3, "20261207_120000_002")}, headers=auth)
    assert r.status_code == 200, r.text

    # 恢复后正文等于 .bak
    assert _read_chapter(client, auth, bid, 3) == bak_text

    # 新增一张恢复前备份，字节数等于原文件，且非空
    after = _baks(root, 3)
    assert len(after) == before + 1
    pre_bak = [b for b in after if b.name != _bak_name(3, "20261207_120000_002")]
    assert len(pre_bak) == 1
    assert pre_bak[0].read_bytes() == old_bytes
    assert pre_bak[0].stat().st_size > 0
    assert _zero_byte_baks(root) == []


def test_s1_adopt_zero_byte_target_no_zero_bak(client, auth, book):
    """adopt 路径回归：0 字节目标被采纳，也不产生 0 字节 .bak（与 restore 同口径）。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    cr = client.post(f"/api/books/{bid}/chapters",
                     json={"number": 4, "title": "四", "text": ""}, headers=auth)
    assert cr.status_code == 200, cr.text

    drafts = root / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    dname = "ch04_20261207_120000_003.json"
    (drafts / dname).write_text(
        json.dumps({"chapter": 4, "text": "采纳后的新正文。", "model": "test",
                    "check": {"pass": True, "p1_count": 0, "p2_count": 0}},
                   ensure_ascii=False),
        encoding="utf-8", newline="\n",
    )

    r = client.post(f"/api/books/{bid}/drafts/{dname}/adopt", headers=auth)
    assert r.status_code == 200, r.text

    assert _read_chapter(client, auth, bid, 4) == "采纳后的新正文。"
    assert _baks(root, 4) == []
    assert _zero_byte_baks(root) == []
