"""P2 批量修复 · 前端/模型批 回归测试（隔离库 + 固定 fixture，不碰真实书库）。

覆盖本分区三条后端可测口径：
- R10-P2-02：建书 style / target_words 落库、空值兼容、老库自动补列、负数拒绝；
- R10-P2-04：角色改名守卫阻断且不落盘；非改名写入逐字节一致（双哈希）；伏笔 F 条目 diff；
- R10-P2-07：gate-status 后端口径——无 evidence 0%，有 evidence 100%（不本地猜）。

铁律：lib.*/server.* 只在函数/fixture 内 import，避免收集阶段固化 settings.data_dir。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


def _content_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _write(p: Path, s: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8", newline="\n")


def _proposal_text(target: str, content: str, reason: str = "P2-04 回归") -> str:
    p = {"op": "write_asset", "target": target, "content": content, "reason": reason}
    return "确认一下。\n\n<<PROPOSE>>\n" + json.dumps(p, ensure_ascii=False) + "\n<<END>>"


def _post_proposal(client, auth, bid: str, text: str, monkeypatch) -> str:
    from server.services import llm_service as L

    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": text, "model": "stub-guard",
    })
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "P2-04"},
                      headers=auth).json()["session_id"]
    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                    json={"content": "按提议写入"}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()["message"]["id"]


# ---------------- R10-P2-02 ----------------

def test_r10_p2_02_book_style_and_target_words_roundtrip(client, auth, book):
    """新建带风格/目标字数：响应与再次读取都带回；空值不破坏旧书。"""
    bid = book["id"]
    r = client.post("/api/books", headers=auth, json={
        "name": "风格字数回归书", "genre": "悬疑", "style": "冷峻悬疑", "target_words": 200000,
    })
    assert r.status_code == 200, r.text
    b = r.json()["book"]
    assert b["style"] == "冷峻悬疑"
    assert b["target_words"] == 200000

    # 再次拉取（模拟重启后从库读回）：字段仍在
    g = client.get(f"/api/books/{b['id']}", headers=auth)
    assert g.status_code == 200, g.text
    gb = g.json()["book"]
    assert gb["style"] == "冷峻悬疑"
    assert gb["target_words"] == 200000

    # 不传风格/目标字数：默认空串 / 0，不报错
    r2 = client.post("/api/books", headers=auth, json={"name": "空值兼容书"})
    assert r2.status_code == 200, r2.text
    b2 = r2.json()["book"]
    assert b2["style"] == ""
    assert b2["target_words"] == 0

    # 负数目标字数拒绝（ge=0 → 422）
    r3 = client.post("/api/books", headers=auth, json={
        "name": "负数书", "target_words": -5,
    })
    assert r3.status_code == 422, r3.text

    # PATCH 同步两个字段
    pr = client.patch(f"/api/books/{b['id']}", headers=auth,
                      json={"style": "厚重史诗", "target_words": 120000})
    assert pr.status_code == 200, pr.text
    assert pr.json()["book"]["style"] == "厚重史诗"
    assert pr.json()["book"]["target_words"] == 120000


def test_r10_p2_02_old_db_gets_missing_columns(tmp_path):
    """老库没有 style / target_words 列：启动自愈补列，旧行可读默认值。"""
    from lib.db import Base, _add_missing_columns
    from sqlalchemy import create_engine

    db = tmp_path / "old_books.db"
    con = sqlite3.connect(db)
    # 模拟加字段前的 books 表（不含 style / target_words）
    con.execute(
        """
        CREATE TABLE books (
            id VARCHAR(32) PRIMARY KEY,
            owner_id VARCHAR(32) NOT NULL,
            slug VARCHAR(128) NOT NULL,
            name VARCHAR(200) NOT NULL,
            genre VARCHAR(64) NOT NULL,
            phase VARCHAR(32) NOT NULL,
            flow VARCHAR(32) NOT NULL,
            content_root VARCHAR(500) NOT NULL,
            content_root_external BOOLEAN NOT NULL,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        )
        """
    )
    con.execute(
        "INSERT INTO books VALUES ('b1','u1','old','老书','都市','drafting','idle','','0',"
        "'2026-12-01','2026-12-01')"
    )
    con.commit()
    con.close()

    eng = create_engine(f"sqlite:///{db}")
    with eng.begin() as conn:
        Base.metadata.create_all(conn)
        _add_missing_columns(conn)
        _add_missing_columns(conn)  # 幂等
    eng.dispose()

    con = sqlite3.connect(db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(books)")]
    assert {"style", "target_words"} <= set(cols)
    row = con.execute("SELECT name, style, target_words FROM books WHERE id='b1'").fetchone()
    assert row[0] == "老书"
    assert row[1] == "" and row[2] == 0
    con.close()


# ---------------- R10-P2-04 ----------------

def test_r10_p2_04_rename_guard_blocks_and_exact_write(client, auth, book, monkeypatch):
    """角色整体改名默认阻断、不落盘；非改名写入逐字节一致（preview==written 哈希）。"""
    bid = book["id"]
    root = _content_root(client, auth, bid)

    # 1) 角色卡：沈照夜 → 林见微（旧名消失 + 新名出现）必须阻断
    role_old = "# 角色\n\n## 沈照夜\n主角，二十岁。\n\n## 顾长平\n配角。\n"
    role_new = "# 角色\n\n## 林见微\n主角，二十岁。\n\n## 顾长平\n配角。\n"
    _write(root / "canon" / "角色.md", role_old)
    old_sha = hashlib.sha256(role_old.encode("utf-8")).hexdigest()

    mid = _post_proposal(client, auth, bid, _proposal_text("canon/角色.md", role_new), monkeypatch)
    c = client.post(f"/api/books/{bid}/chat/messages/{mid}/confirm", headers=auth)
    assert c.status_code == 409, c.text
    assert "疑似角色改名" in c.json()["detail"]
    # 不落盘：文件仍是旧内容
    on_disk = (root / "canon" / "角色.md").read_text(encoding="utf-8")
    assert hashlib.sha256(on_disk.encode("utf-8")).hexdigest() == old_sha
    assert "沈照夜" in on_disk and "林见微" not in on_disk

    # 2) 非角色/伏笔文件：正常写入，读回与提议逐字节一致，双哈希相等
    setting_old = "# 设定\n\n旧环境描述。\n"
    setting_new = "# 设定\n\n雨夜城，旧港，灯雾。\n"
    _write(root / "canon" / "设定.md", setting_old)
    mid2 = _post_proposal(client, auth, bid, _proposal_text("canon/设定.md", setting_new), monkeypatch)
    c2 = client.post(f"/api/books/{bid}/chat/messages/{mid2}/confirm", headers=auth)
    assert c2.status_code == 200, c2.text
    body2 = c2.json()
    assert body2["preview_sha256"] == body2["written_sha256"]
    assert (root / "canon" / "设定.md").read_text(encoding="utf-8") == setting_new

    # 3) 伏笔 F3 条目改写：确认卡 diff 必须列出 F3，不静默替换；写入成功
    fubi_old = (
        "# 伏笔\n\n"
        "- F1：旧巷灯｜埋设：第1章\n"
        "- F2：旧钥匙｜埋设：第1章\n"
        "- F3：旧信封｜埋设：第2章\n"
    )
    fubi_new = (
        "# 伏笔\n\n"
        "- F1：旧巷灯｜埋设：第1章\n"
        "- F2：旧钥匙｜埋设：第1章\n"
        "- F3：新信封｜埋设：第3章\n"
    )
    _write(root / "canon" / "伏笔.md", fubi_old)
    mid3 = _post_proposal(client, auth, bid, _proposal_text("canon/伏笔.md", fubi_new), monkeypatch)
    c3 = client.post(f"/api/books/{bid}/chat/messages/{mid3}/confirm", headers=auth)
    assert c3.status_code == 200, c3.text
    changed = [x["f"] for x in c3.json()["guard"]["f_changed"]]
    assert changed == ["F3"], c3.json()["guard"]
    f3 = next(x for x in c3.json()["guard"]["f_changed"] if x["f"] == "F3")
    assert "旧信封" in f3["old"] and "新信封" in f3["new"]
    assert (root / "canon" / "伏笔.md").read_text(encoding="utf-8") == fubi_new


# ---------------- R10-P2-07 ----------------

def test_r10_p2_07_gate_status_after_adopt(client, auth, book):
    """后端口径：无 evidence → 0%；落 evidence 后 → 100%。前端采纳/保存/体检后按此刷新。"""
    bid = book["id"]
    root = _content_root(client, auth, bid)
    r = client.post(f"/api/books/{bid}/chapters", headers=auth,
                    json={"number": 1, "title": "雨夜", "text": "正文" * 200})
    assert r.status_code == 200, r.text

    # 没有 evidence：必须 0%，不能伪装通过
    g0 = client.get(f"/api/books/{bid}/chapters/1/gate-status", headers=auth)
    assert g0.status_code == 200, g0.text
    assert g0.json()["percent"] == 0

    # 落一份 evidence（glob: evidence/*第01章*.json）
    evd = root / "evidence"
    evd.mkdir(parents=True, exist_ok=True)
    _write(evd / "gate_第01章.json", json.dumps({
        "verdict": "pass", "ts": "2026-12-07T00:00:00Z",
        "tot": {"p0": 0, "p1": 0, "p2": 0}, "chars": 800,
    }, ensure_ascii=False))

    g1 = client.get(f"/api/books/{bid}/chapters/1/gate-status", headers=auth)
    assert g1.status_code == 200, g1.text
    assert g1.json()["percent"] == 100
