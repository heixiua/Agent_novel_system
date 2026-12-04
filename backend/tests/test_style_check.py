"""文风检查接口（P0-4 章头「文风检查」）。

三态必须分清：通过 / 有漂移 / 检不了（没基准、闸门不可用、正文为空）。
「检不了」不能显示成通过——踩过的坑（机检说谎）。
"""
from __future__ import annotations

import json
from pathlib import Path

SAMPLE = (
    "雨是半夜落下来的。巷口的灯罩破了一角，光斜斜地切进来，把水洼照成一条细长的河。\n"
    "他站在屋檐下，手里捏着那封还没拆的信。纸边被汗浸软了，指纹留在上面。\n"
    "「你还要站多久？」门里有人问。\n"
    "「等到天亮。」他说。\n"
    "门那头静了一会儿，然后是一声很轻的笑，像是不信，又像是信了。\n"
)


def _content_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _make_chapter(client, auth, bid: str, text: str) -> None:
    r = client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "第1章 雨夜"}, headers=auth)
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/books/{bid}/chapters/1", json={"text": text}, headers=auth)
    assert r.status_code == 200, r.text


def _write_baseline(root: Path) -> None:
    (root / "materials").mkdir(parents=True, exist_ok=True)
    (root / "materials" / "style_fingerprint.json").write_text(
        json.dumps({"sent_mean": 14, "note": "测试基准样本"}, ensure_ascii=False), encoding="utf-8"
    )


def test_style_check_without_baseline_is_not_pass(client, auth, book):
    """没基准 → available=False + 原因，不能算通过。"""
    bid = book["id"]
    _make_chapter(client, auth, bid, SAMPLE)
    r = client.post(f"/api/books/{bid}/chapters/1/style-check", json={}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True
    assert d["available"] is False
    assert "基准" in (d["reason"] or "")
    assert "pass" not in d or d.get("pass") is not True


def test_style_check_with_baseline_returns_fingerprints(client, auth, book):
    """有基准 → 返回 before/after 指纹，四项指标都在。"""
    bid = book["id"]
    _make_chapter(client, auth, bid, SAMPLE)
    _write_baseline(_content_root(client, auth, bid))

    r = client.post(f"/api/books/{bid}/chapters/1/style-check", json={}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    # 引擎加载失败时也只能是 available=False（带原因），绝不能是 500
    assert d["available"] is True, d.get("reason")
    assert isinstance(d["pass"], bool)
    assert d["source"] == "file"
    for k in ("sent_mean", "short_ratio", "wenbai", "dialogue_ratio"):
        assert k in d["before"] and k in d["after"]
    assert "灌水" not in json.dumps(d["issues"], ensure_ascii=False)


def test_style_check_uses_editor_text(client, auth, book):
    """传了编辑区内容就用它，不读磁盘。"""
    bid = book["id"]
    _make_chapter(client, auth, bid, "磁盘上的旧正文。")
    _write_baseline(_content_root(client, auth, bid))

    r = client.post(
        f"/api/books/{bid}/chapters/1/style-check",
        json={"text": SAMPLE},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["source"] == "editor"
    assert d["available"] is True, d.get("reason")
    assert d["chars"] >= 80


def test_style_check_empty_chapter(client, auth, book):
    """正文为空 → 明确说没有正文，不报错也不当通过。"""
    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "第1章"}, headers=auth)
    _write_baseline(_content_root(client, auth, bid))

    r = client.post(f"/api/books/{bid}/chapters/1/style-check", json={}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["available"] is False
    assert "正文" in (d["reason"] or "")


def test_style_check_missing_chapter_404(client, auth, book):
    bid = book["id"]
    r = client.post(f"/api/books/{bid}/chapters/9/style-check", json={}, headers=auth)
    assert r.status_code == 404
