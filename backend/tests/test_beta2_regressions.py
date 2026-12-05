"""内测第二轮验收（2026-12-05）修复项回归。

覆盖：
- P2-08 设置保存：内部键跳过、未知键 400 且不存一半、可写键真落库
- P2-09 / P2-13 删章 → 回收站 → 一键恢复，标题/章号/正文不变
- P2-09 reindex 空标题回填（不再「未命名」）
- P1-02 / P2-11 / P2-12 体检耗时 + 超短章拒绝 + 配置阈值
- P3-05 导出标题不重复「第N章」
"""
from __future__ import annotations

import json
from pathlib import Path


def _mk_chapter(client, auth, book_id: str, number: int, title: str, text: str):
    r = client.post(f"/api/books/{book_id}/chapters",
                    json={"number": number, "title": title, "text": text}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()["chapter"]


def test_settings_ignores_internal_keys(client, auth):
    """P2-08：password_changed 这类内部键跳过并记录，不再让整批保存 400。"""
    r = client.patch("/api/settings", json={"values": {
        "password_changed": "1",
        "custom_models": "[]",
        "temp.writer": "0.8",
    }}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] == {"temp.writer": "0.8"}
    assert "password_changed" in body["ignored"]
    assert "custom_models" in body["ignored"]

    got = client.get("/api/settings", headers=auth).json()["values"]
    assert got.get("temp.writer") == "0.8"


def test_settings_unknown_key_is_400_and_writes_nothing(client, auth):
    """错误 Key 要有明确错误，且不能保存一半。"""
    before = client.get("/api/settings", headers=auth).json()["values"].get("temp.writer")
    r = client.patch("/api/settings", json={"values": {
        "temp.writer": "1.5",
        "model.nosuchrole": "x",
        "random.key": "1",
    }}, headers=auth)
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "model.nosuchrole" in detail and "random.key" in detail
    after = client.get("/api/settings", headers=auth).json()["values"].get("temp.writer")
    assert after == before, "整批应被拒绝，temp.writer 不能被写进去"


def test_chapter_trash_restore_keeps_title_number_and_text(client, auth, book):
    """P2-09 / P2-13：删章 → 回收站可见 → 一键恢复，标题（中文含空格）与章号不变。"""
    bid = book["id"]
    text = "第一段。\n\n第二段，带空格 的标题测试。\n" + "正文" * 60
    _mk_chapter(client, auth, bid, 1, "雨夜 来客", text)

    d = client.delete(f"/api/books/{bid}/chapters/1", headers=auth)
    assert d.status_code == 200, d.text
    assert d.json()["backup"].endswith(".deleted.md")

    lst = client.get(f"/api/books/{bid}/chapters/trash", headers=auth).json()
    assert lst["count"] == 1
    item = lst["items"][0]
    assert item["number"] == 1
    assert item["title"] == "雨夜 来客"

    r = client.post(f"/api/books/{bid}/chapters/trash/restore",
                    json={"file": item["file"]}, headers=auth)
    assert r.status_code == 200, r.text
    ch = r.json()["chapter"]
    assert ch["number"] == 1
    assert ch["title"] == "雨夜 来客", "恢复后标题不能变「未命名」"
    assert ch["word_count"] > 0

    back = client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()
    assert back["text"] == text

    assert client.get(f"/api/books/{bid}/chapters/trash", headers=auth).json()["count"] == 0


def test_chapter_restore_conflict_is_409(client, auth, book):
    bid = book["id"]
    _mk_chapter(client, auth, bid, 2, "旧标题", "旧正文" * 30)
    d = client.delete(f"/api/books/{bid}/chapters/2", headers=auth)
    f = d.json()["backup"]
    _mk_chapter(client, auth, bid, 2, "新占位", "新正文" * 30)
    r = client.post(f"/api/books/{bid}/chapters/trash/restore", json={"file": f}, headers=auth)
    assert r.status_code == 409, r.text
    assert "已经存在" in r.json()["detail"]


def test_reindex_backfills_empty_title(client, auth, book):
    """P2-09：DB 标题为空时，重建索引从正文首行回填，不写「未命名」。"""
    bid = book["id"]
    _mk_chapter(client, auth, bid, 3, "会被清空", "第三章 夜行\n\n正文内容。" + "字" * 40)
    p = client.patch(f"/api/books/{bid}/chapters/3", json={"title": ""}, headers=auth)
    assert p.status_code == 200, p.text
    assert client.get(f"/api/books/{bid}/chapters/3", headers=auth).json()["chapter"]["title"] == ""

    rr = client.post(f"/api/books/{bid}/reindex", headers=auth)
    assert rr.status_code == 200, rr.text
    title = client.get(f"/api/books/{bid}/chapters/3", headers=auth).json()["chapter"]["title"]
    assert title == "夜行", f"应从首行回填「夜行」，实际 {title!r}"


def test_gate_run_rejects_short_chapter_and_records_duration(client, auth, book):
    """P1-02 / P2-11 / P2-12：26 字章明确拒绝；正常章 evidence 带 duration_ms。"""
    bid = book["id"]
    _mk_chapter(client, auth, bid, 1, "短章", "只有二十六个字。" * 3)
    r = client.post(f"/api/books/{bid}/chapters/1/gate-run", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is False
    assert "低于体检下限" in body["reason"]
    assert body["min_chars"] == 100

    long_text = "他推开门，雨声灌进来。灯在风里晃了一下。" * 30
    client.patch(f"/api/books/{bid}/chapters/1", json={"text": long_text}, headers=auth)
    r2 = client.post(f"/api/books/{bid}/chapters/1/gate-run", headers=auth)
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert b2["available"] is True
    assert isinstance(b2["duration_ms"], (int, float)) and b2["duration_ms"] >= 0
    assert b2["chars"] >= 100
    assert "checks" in b2 and "passed" in b2 and "failed" in b2

    ev = client.get(f"/api/books/{bid}/chapters/1/gate-history", headers=auth).json()
    assert ev["count"] >= 1
    assert ev["records"][0]["duration_ms"] is not None


def test_export_title_not_duplicated(client, auth, book):
    """P3-05：标题本身已含「第一章」时，导出不再拼成「第1章 第一章 …」。"""
    bid = book["id"]
    _mk_chapter(client, auth, bid, 1, "第一章 长书测试1", "正文。" * 50)
    r = client.get(f"/api/books/{bid}/chapters/1/export?fmt=txt", headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    fn = data.get("filename") or ""
    assert "第1章 第一章" not in fn
    assert fn.startswith("第1章 长书测试1"), f"章节导出文件名重复了章号：{fn}"

    # 整书导出：标题行同样不能重复
    b = client.get(f"/api/books/{bid}/export?fmt=txt", headers=auth)
    assert b.status_code == 200, b.text
    body = b.json().get("text") or ""
    assert "第1章 第一章" not in body
    assert "第1章 长书测试1" in body


def test_gate_config_thresholds_are_configurable():
    from lib.config import settings
    from server.services import gate_service

    cfg = gate_service.gate_config()
    assert cfg["min_check_chars"] == 100
    assert cfg["low_confidence_chars"] == 300
    p = Path(settings.config_path) / "gate.json"
    assert p.is_file(), f"缺配置文件 {p}"
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    assert data["min_check_chars"] == 100
