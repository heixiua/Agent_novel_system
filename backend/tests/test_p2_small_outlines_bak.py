"""补漏收口 A 项 · outlines.py 三处 0 字节 .bak 守卫（dist80 / 2026-12-07）。

覆盖：
- update_outline：0 字节源不产 .bak；非空源产 .bak 且字节数等于原文件；new_name 分支同样。
- patch_card_fields：0 字节卡不产 .bak；非空卡产 .bak 且字节数等于原文件。
- roll_detail：0 字节细纲不产 .bak；非空细纲产 .bak 且字节数等于原文件。

规矩：lib.*/server.* 一律在函数/fixture 内 import；临时库走 pytest 隔离
DATA_DIR，绝不指向真实库。
"""
from __future__ import annotations

from pathlib import Path


def _root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def _baks(d: Path) -> list[Path]:
    return sorted(d.glob("*.bak"))


def _zero_baks(d: Path) -> list[Path]:
    return [b for b in d.glob("*.bak") if b.stat().st_size == 0]


# ============ update_outline ============


def test_update_outline_zero_byte_source_no_bak(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    rel = "01_大纲与规划/总纲.md"
    d = root / "outlines" / "01_大纲与规划"

    r = client.post(f"/api/books/{bid}/outlines", json={"rel_path": rel, "text": ""}, headers=auth)
    assert r.status_code == 200, r.text
    assert (d / "总纲.md").stat().st_size == 0

    r2 = client.patch(f"/api/books/{bid}/outlines", params={"rel_path": rel},
                      json={"text": "新总纲正文。"}, headers=auth)
    assert r2.status_code == 200, r2.text
    assert (d / "总纲.md").read_text(encoding="utf-8") == "新总纲正文。"
    assert _baks(d) == []
    assert _zero_baks(d) == []


def test_update_outline_nonempty_source_bak_matches_original(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    rel = "01_大纲与规划/卷纲.md"
    d = root / "outlines" / "01_大纲与规划"
    old = "旧卷纲正文，字节数固定可比对。"
    old_bytes = old.encode("utf-8")

    r = client.post(f"/api/books/{bid}/outlines", json={"rel_path": rel, "text": old}, headers=auth)
    assert r.status_code == 200, r.text

    r2 = client.patch(f"/api/books/{bid}/outlines", params={"rel_path": rel},
                      json={"text": "新卷纲正文。"}, headers=auth)
    assert r2.status_code == 200, r2.text
    baks = _baks(d)
    assert len(baks) == 1, [b.name for b in baks]
    assert baks[0].read_bytes() == old_bytes
    assert baks[0].stat().st_size > 0


def test_update_outline_new_name_zero_byte_source_no_bak(client, auth, book):
    """new_name 改名分支：源文件 0 字节时也不产 .bak，旧文件被删除。"""
    bid = book["id"]
    root = _root(client, auth, bid)
    rel = "01_大纲与规划/旧名.md"
    d = root / "outlines" / "01_大纲与规划"

    r = client.post(f"/api/books/{bid}/outlines", json={"rel_path": rel, "text": ""}, headers=auth)
    assert r.status_code == 200, r.text

    r2 = client.patch(f"/api/books/{bid}/outlines", params={"rel_path": rel},
                      json={"text": "改名后的新正文。", "new_name": "新名.md"}, headers=auth)
    assert r2.status_code == 200, r2.text
    assert not (d / "旧名.md").exists()
    assert (d / "新名.md").read_text(encoding="utf-8") == "改名后的新正文。"
    assert _zero_baks(d) == []


# ============ patch_card_fields ============


def test_patch_card_zero_byte_source_no_bak(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    rel = "02_章纲卡/第01章.md"
    d = root / "outlines" / "02_章纲卡"

    r = client.post(f"/api/books/{bid}/outlines", json={"rel_path": rel, "text": ""}, headers=auth)
    assert r.status_code == 200, r.text

    r2 = client.patch(f"/api/books/{bid}/outlines/card", params={"rel_path": rel},
                      json={"fields": {"章节作用": "本章负责立人设。"}, "ensure_missing": True},
                      headers=auth)
    assert r2.status_code == 200, r2.text
    text = (d / "第01章.md").read_text(encoding="utf-8")
    assert "本章负责立人设。" in text
    assert _zero_baks(d) == []


def test_patch_card_nonempty_source_bak_matches_original(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    rel = "02_章纲卡/第02章.md"
    d = root / "outlines" / "02_章纲卡"
    old = "# 第02章\n\n## 一、章节作用\n\n旧作用。\n\n## 二、章节梗概\n\n旧梗概。\n"
    old_bytes = old.encode("utf-8")

    r = client.post(f"/api/books/{bid}/outlines", json={"rel_path": rel, "text": old}, headers=auth)
    assert r.status_code == 200, r.text

    r2 = client.patch(f"/api/books/{bid}/outlines/card", params={"rel_path": rel},
                      json={"fields": {"章节作用": "新作用。"}, "ensure_missing": False},
                      headers=auth)
    assert r2.status_code == 200, r2.text
    text = (d / "第02章.md").read_text(encoding="utf-8")
    assert "新作用。" in text
    assert "旧梗概。" in text
    baks = _baks(d)
    assert len(baks) == 1, [b.name for b in baks]
    assert baks[0].read_bytes() == old_bytes
    assert baks[0].stat().st_size > 0


# ============ roll_detail ============


def _patch_roll_deps(monkeypatch):
    from server.prompting import registry
    from server.services import llm_service
    from server.services import outline_roll as R

    class _Prompt:
        def render(self, **_kwargs):
            return "test prompt"

    monkeypatch.setattr(registry, "get_prompt", lambda _name: _Prompt())
    monkeypatch.setattr(R, "scan_all_volumes", lambda _plan: [{"code": "V1"}])
    monkeypatch.setattr(R, "existing_detail", lambda _plan, _n: None)
    monkeypatch.setattr(
        R,
        "build_context",
        lambda _root, _n: {
            "arc": {"code": "V1"},
            "arc_context": "",
            "volume_context": "",
            "canon_facts": "",
            "cast": "",
            "prev_chapters": "",
        },
    )
    monkeypatch.setattr(
        R,
        "validate_detail",
        lambda text, _n: {"ok": True, "chars": len(text), "problems": [], "warnings": []},
    )
    monkeypatch.setattr(
        llm_service,
        "_chat",
        lambda *_a, **_kw: {"ok": True, "text": "# 细纲\n\n新细纲正文。", "model": "test"},
    )


def test_roll_detail_zero_byte_source_no_bak(client, auth, book, monkeypatch):
    bid = book["id"]
    root = _root(client, auth, bid)
    plan = root / "outlines" / "01_大纲与规划"
    target = plan / "细纲_第01章.md"
    _write(target, "")

    _patch_roll_deps(monkeypatch)
    r = client.post(f"/api/books/{bid}/outlines/roll",
                    json={"start_chapter": 1, "count": 1, "overwrite": True}, headers=auth)
    assert r.status_code == 200, r.text
    assert target.read_text(encoding="utf-8") == "# 细纲\n\n新细纲正文。"
    assert _zero_baks(plan) == []


def test_roll_detail_nonempty_source_bak_matches_original(client, auth, book, monkeypatch):
    bid = book["id"]
    root = _root(client, auth, bid)
    plan = root / "outlines" / "01_大纲与规划"
    target = plan / "细纲_第02章.md"
    old = "旧细纲正文，字节数固定可比对。"
    _write(target, old)

    _patch_roll_deps(monkeypatch)
    r = client.post(f"/api/books/{bid}/outlines/roll",
                    json={"start_chapter": 2, "count": 1, "overwrite": True}, headers=auth)
    assert r.status_code == 200, r.text
    assert target.read_text(encoding="utf-8") == "# 细纲\n\n新细纲正文。"
    baks = _baks(plan)
    assert len(baks) == 1, [b.name for b in baks]
    assert baks[0].read_bytes() == old.encode("utf-8")
    assert baks[0].stat().st_size > 0
