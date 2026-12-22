# -*- coding: utf-8 -*-
"""阶段AU：P2 旁注定位 + 责编终审 4 条勾选留痕（C3 人机协同）。

注意：模块级不 import lib.*/server.*，只在函数/夹具内 import。
"""
from __future__ import annotations

import json
from pathlib import Path


def _root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    return Path((d.get("book") or d)["content_root"])


def _write_draft(root: Path, name: str, *, chapter: int = 1, text: str, check) -> str:
    d = root / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    payload = {"chapter": chapter, "text": text, "created_at": "2026-12-22T00:00:00", "check": check}
    (d / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return name


# ---------------------------------------------------------------- build_annotations 定位


def test_build_annotations_uses_pos_and_para():
    from server.services.manuscript_annotations import build_annotations

    text = "第一段写雨夜。\n第二段写他回到家中，桌上冷粥。\n第三段收束。"
    pos = text.index("他回到家中")
    issues = [{
        "kind": "角色状态", "code": "location_teleport", "detail": "位置瞬移",
        "quotes": ["第二段写他回到家中，桌上冷粥。"], "hint": "补一句转场",
        "pos": pos, "para": 2,
    }]
    out = build_annotations(text, issues)
    assert len(out) == 1
    a = out[0]
    assert a["located"] is True and a["para"] == 2
    assert a["pos_start"] == text.index("第二段写")
    assert a["quote"].startswith("第二段写他回到家中")
    assert a["kind"] == "角色状态" and a["code"] == "location_teleport"
    assert a["hint"] == "补一句转场" and a["issue_index"] == 0


def test_build_annotations_quotes_fallback_strips_ellipsis():
    from server.services.manuscript_annotations import build_annotations

    text = "天刚亮，县衙门口聚了人。\n“这户籍不对。”\n他把册页合上。"
    issues = [{"kind": "数字自洽", "detail": "前后数字打架", "quotes": ["“这户籍不对。”…"], "hint": "统一数"}]
    out = build_annotations(text, issues)
    assert len(out) == 1
    a = out[0]
    assert a["located"] is True
    assert a["para"] == 2
    assert text[a["pos_start"]:a["pos_end"]] == "“这户籍不对。”"
    assert a["quote"] == "“这户籍不对。”"


def test_build_annotations_missing_quote_falls_back_without_crash():
    from server.services.manuscript_annotations import build_annotations

    text = "只有这一段正文。"
    issues = [{
        "kind": "规则无代价", "detail": "章纲卡缺代价", "quotes": ["只出现在章纲卡里的句子"],
        "hint": "补代价",
    }]
    out = build_annotations(text, issues)
    assert len(out) == 1
    a = out[0]
    assert a["located"] is False
    assert a["para"] == 0 and a["pos_start"] == -1 and a["pos_end"] == -1
    assert a["quote"] == "只出现在章纲卡里的句子"
    assert a["kind"] == "规则无代价" and a["hint"] == "补代价"


def test_build_annotations_para_only_fallback():
    from server.services.manuscript_annotations import build_annotations

    text = "第一段。\n第二段有线索但没有引句。\n"
    out = build_annotations(text, [{"kind": "角色状态", "detail": "x", "para": 2, "hint": "y"}])
    assert len(out) == 1
    a = out[0]
    assert a["located"] is True and a["para"] == 2
    assert text[a["pos_start"]:a["pos_end"]].startswith("第二段有线索")


def test_build_annotations_empty_text_returns_empty():
    from server.services.manuscript_annotations import build_annotations

    assert build_annotations("", [{"kind": "x", "quotes": ["y"], "hint": ""}]) == []


# ---------------------------------------------------------------- 合并 AO + 端点


def test_run_annotations_catches_ao_location_teleport_with_position():
    from server.services.manuscript_annotations import run_annotations

    text = "他在县衙大堂站着，说了几句话。\n雨停了一会儿，院里很安静。\n他在家中坐着，桌上放着一碗冷粥。"
    out = run_annotations(text)
    assert out["available"] is True
    tele = [i for i in out["issues"] if i.get("code") == "location_teleport"]
    assert tele and tele[0]["level"] == "P2"
    assert "pos" in tele[0] and "para" in tele[0]
    located = [a for a in out["annotations"] if a["code"] == "location_teleport" and a["located"]]
    assert len(located) >= 1
    assert all(0 <= a["pos_start"] < a["pos_end"] <= len(text) for a in located)
    assert any("家中" in a["quote"] for a in located)


def test_manuscript_annotations_endpoint_uses_editor_text(client, auth, book):
    bid = book["id"]
    r = client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "第1章 旁注"}, headers=auth)
    assert r.status_code == 200, r.text
    clean = "雨夜很静，他把门关好。\n"
    assert client.patch(f"/api/books/{bid}/chapters/1", json={"text": clean}, headers=auth).status_code == 200

    live = "他在县衙大堂站着，说了几句话。\n雨停了一会儿，院里很安静。\n他在家中坐着，桌上放着一碗冷粥。"
    r1 = client.post(f"/api/books/{bid}/chapters/1/manuscript-annotations", json={"text": live}, headers=auth)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["source"] == "editor" and d1["available"] is True
    assert any(i.get("code") == "location_teleport" and i["level"] == "P2" for i in d1["issues"])
    assert any(a["located"] and a["pos_end"] > a["pos_start"] for a in d1["annotations"])
    # 只读：不写盘
    root = _root(client, auth, bid)
    assert "雨夜很静" in (root / "chapters" / "第01章.md").read_text(encoding="utf-8-sig")

    # 磁盘正文干净 → 没有提示
    r0 = client.post(f"/api/books/{bid}/chapters/1/manuscript-annotations", json={}, headers=auth)
    assert r0.status_code == 200, r0.text
    d0 = r0.json()
    assert d0["source"] == "file" and d0["issues"] == [] and d0["annotations"] == []


def test_draft_annotations_endpoint_reads_draft_only(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    text = "他在县衙大堂站着，说了几句话。\n雨停了一会儿，院里很安静。\n他在家中坐着，桌上放着一碗冷粥。"
    name = _write_draft(root, "ch01_au_ann.json", text=text, check={"pass": False})
    before = (root / "drafts" / name).read_bytes()

    r = client.get(f"/api/books/{bid}/drafts/{name}/annotations", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["available"] is True and d["chapter"] == 1 and d["draft"] == name
    assert any(i.get("code") == "location_teleport" for i in d["issues"])
    assert any(a["located"] for a in d["annotations"])
    assert (root / "drafts" / name).read_bytes() == before  # 只读不写


# ---------------------------------------------------------------- 采纳终审 4 条留痕


def test_adopt_persists_final_review_to_draft_meta(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    text = "第1章人工确认稿。周砚把册页合上。"
    name = _write_draft(root, "ch01_au_review.json", text=text,
                        check={"pass": False, "p1_count": 0, "p2_count": 3})
    checks = {
        "character_state": True,
        "causal_logic": False,
        "physical_common_sense": True,
        "villain_exit": False,
    }
    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt",
                    json={"human_ok": True, "final_review": checks}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "review" and body["check_pass"] is False
    rec = body["adoption_review"]
    assert rec["human_ok"] is True
    assert rec["items"] == checks
    assert rec["checked_count"] == 2 and rec["all_checked"] is False
    assert set(rec["provided"]) == set(checks)

    saved = json.loads((root / "drafts" / name).read_text(encoding="utf-8"))
    assert saved["adoption_review"] == rec
    assert saved["text"] == text


def test_adopt_review_unchecked_does_not_block(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    name = _write_draft(root, "ch01_au_review_empty.json", text="第1章正文。", check={"pass": False})
    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt",
                    json={"human_ok": True, "final_review": {}}, headers=auth)
    assert r.status_code == 200, r.text
    rec = r.json()["adoption_review"]
    assert rec["items"] == {
        "character_state": False,
        "causal_logic": False,
        "physical_common_sense": False,
        "villain_exit": False,
    }
    assert rec["checked_count"] == 0 and rec["all_checked"] is False and rec["provided"] == []
    saved = json.loads((root / "drafts" / name).read_text(encoding="utf-8"))
    assert saved["adoption_review"] == rec


def test_adopt_final_review_does_not_bypass_human_ok_gate(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    name = _write_draft(root, "ch01_au_review_gate.json", text="第1章正文。", check={"pass": False})
    all_true = {
        "character_state": True, "causal_logic": True,
        "physical_common_sense": True, "villain_exit": True,
    }
    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt",
                    json={"human_ok": False, "final_review": all_true}, headers=auth)
    assert r.status_code == 409, r.text
    assert "未过审" in r.json().get("detail", "")
    # 拒绝时不写草稿 meta、不写正式章
    saved = json.loads((root / "drafts" / name).read_text(encoding="utf-8"))
    assert "adoption_review" not in saved
    assert not (root / "chapters" / "第01章.md").exists()


def test_adopt_passed_with_all_checked_marks_sealed_and_records(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    name = _write_draft(root, "ch01_au_review_all.json", text="过审正文。", check={"pass": True})
    all_true = {
        "character_state": True, "causal_logic": True,
        "physical_common_sense": True, "villain_exit": True,
    }
    r = client.post(f"/api/books/{bid}/drafts/{name}/adopt",
                    json={"final_review": all_true}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "sealed" and body["check_pass"] is True
    assert body["adoption_review"]["checked_count"] == 4
    assert body["adoption_review"]["all_checked"] is True
    assert body["adoption_review"]["human_ok"] is False
    saved = json.loads((root / "drafts" / name).read_text(encoding="utf-8"))
    assert saved["adoption_review"] == body["adoption_review"]