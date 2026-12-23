# -*- coding: utf-8 -*-
"""阶段AY：跨章复读 P2 检测（只提示不阻断）+ 口头禅/口号单独统计。"""
from __future__ import annotations

import json
from pathlib import Path

INPUTS = {
    "title": "建康生死簿",
    "chapter": "2",
    "outline": "题材：历史权谋；主角：沈砚；规则：看到人名翻到死法。",
    "chapter_event": "公堂上东家把罪推给沈砚，沈砚抛出甲字第三帙。",
    "ending_stop": "徐昭临走袍袖带出户籍页。",
    "tone": "冷、实、带一点自嘲的盘算",
    "target_words": "3000",
}


def _fake_ok(text: str, calls: list[dict]):
    def fake(role, messages, **kw):
        calls.append({"role": role, "messages": messages, "kw": dict(kw)})
        return {
            "ok": True, "text": text, "tier_used": "amd", "model": "DeepSeek-V4.1-Flash",
            "temperature": 0.8, "temperature_sent": True, "request_temperature": 0.8,
        }
    return fake


def _root(client, auth, book_id: str) -> Path:
    r = client.get(f"/api/books/{book_id}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    return Path((d.get("book") or d)["content_root"])


# ---------------------------------------------------------------- 跨章检测纯函数


def test_ay_exact_sentence_hits_with_paragraph():
    from server.services.cross_chapter_repeat import check_cross_chapter_repeat

    prev = "天刚亮，周德海把卷帘门拉到一半。\n他把烟盒纸摊在台面上，铅笔头在纸角戳了个小坑。"
    cur = "清晨巷口没人。\n他把烟盒纸摊在台面上，铅笔头在纸角戳了个小坑。\n他转身去烧水。"
    issues = check_cross_chapter_repeat(cur, prev)
    exact = [i for i in issues if i["kind"] == "跨章整句重复"]
    assert len(exact) == 1
    it = exact[0]
    assert it["level"] == "P2" and it["source"] == "cross_chapter_repeat"
    assert it["para"] == 1  # 0 基段落号：第二段
    assert it["quotes"][0] == "他把烟盒纸摊在台面上，铅笔头在纸角戳了个小坑。"
    assert it["quotes"][1] == "他把烟盒纸摊在台面上，铅笔头在纸角戳了个小坑。"


def test_ay_similar_psych_action_sentence_hits():
    from server.services.cross_chapter_repeat import check_cross_chapter_repeat

    prev = "写完，把铅笔头搁下，手按在纸上，纸面被手心焐得发潮。"
    cur = "他把烟盒纸翻到背面，手按在纸上，纸面又被手心焐得发潮。"
    issues = check_cross_chapter_repeat(cur, prev)
    action = [i for i in issues if i["kind"] == "跨章动作描写复读"]
    assert len(action) == 1
    assert action[0]["level"] == "P2" and action[0]["para"] == 0
    assert "手按在纸上" in action[0]["quotes"][0]
    assert "上一章" not in action[0]["quotes"][0]


def test_ay_catchphrase_and_slogan_are_stats_not_p2():
    from server.services.cross_chapter_repeat import check_cross_chapter_repeat, cross_chapter_stats

    prev = "他说：“四十九，一分不让。”又补一句：“四十九起，先讲价，后交底。”"
    cur = (
        "“四十九，一分不让。”他说。\n"
        "“四十九，一分不让。”她又说。\n"
        "“四十九，一分不让。”第三个人也说。\n"
        "他把价目又说了一遍：“四十九起，先讲价，后交底。”\n"
        "“四十九起，先讲价，后交底。”\n"
        "“四十九起，先讲价，后交底。”\n"
    )
    issues = check_cross_chapter_repeat(cur, prev)
    assert not any(i["kind"] in ("跨章整句重复", "跨章动作描写复读") for i in issues)
    stats = cross_chapter_stats(cur, prev)
    assert any(x["phrase"] == "四十九，一分不让" and x["count"] >= 3 and x["in_prev"] is True
               for x in stats["catchphrase_stats"])
    assert any("四十九起，先讲价，后交底" in x["phrase"] and x["count"] >= 3
               for x in stats["slogan_stats"])
    # 口头禅与口号不产生 P2 issue
    assert all(i["kind"] not in ("跨章整句重复", "跨章动作描写复读") for i in issues)


def test_ay_only_compares_previous_chapter_not_whole_book():
    from server.services.cross_chapter_repeat import check_cross_chapter_repeat

    # 本章自己重复同一句，但上一章没有 → 不报跨章复读（同章重复归 AK）
    cur = "沈砚把账本合上，转身吹灭了桌上的油灯。\n沈砚把账本合上，转身吹灭了桌上的油灯。\n沈砚把账本合上，转身吹灭了桌上的油灯。\n手按在纸上，手按在纸上。"
    prev = "另一段完全无关的雨夜。徐昭翻过户籍页。"
    assert check_cross_chapter_repeat(cur, prev) == []
    # 空上一章（第1章）不跑
    assert check_cross_chapter_repeat(cur, "") == []


# ---------------------------------------------------------------- onebrain 接线（第2章跑，第1章不跑）


def test_ay_onebrain_chapter_2_adds_cross_hint_and_chapter_1_skips():
    from server.services.onebrain_service import run_onebrain_chapter

    prev = "天刚亮，周德海把卷帘门拉到一半。\n他把烟盒纸摊在台面上，铅笔头在纸角戳了个小坑。"
    draft = "清晨巷口没人。\n他把烟盒纸摊在台面上，铅笔头在纸角戳了个小坑。\n他转身去烧水。"
    calls2: list[dict] = []
    r2 = run_onebrain_chapter(
        INPUTS, model="DeepSeek-V4.1-Flash", chat_fn=_fake_ok(draft, calls2),
        chapter_number=2, prev_text=prev,
    )
    assert r2["ok"] is True and r2["calls_count"] == 1 and len(calls2) == 1
    assert r2["cross_chapter_issues"] and r2["cross_chapter_issues"][0]["kind"] == "跨章整句重复"
    assert any(h["source"] == "cross_chapter_repeat" and h["kind"] == "跨章整句重复"
               for h in r2["p2_hints"])
    assert "slogan_stats" in (r2.get("cross_chapter_stats") or {})

    calls1: list[dict] = []
    r1 = run_onebrain_chapter(
        {**INPUTS, "chapter": "1"}, model="DeepSeek-V4.1-Flash",
        chat_fn=_fake_ok(draft, calls1), chapter_number=1, prev_text=prev,
    )
    assert r1["ok"] is True and len(calls1) == 1
    assert r1["cross_chapter_issues"] == []
    assert r1["cross_chapter_stats"] == {}
    assert not any(h.get("source") == "cross_chapter_repeat" for h in r1["p2_hints"])


# ---------------------------------------------------------------- 一致性捉虫旁注 + 端点


def test_ay_run_annotations_merges_cross_chapter_issue_with_location():
    from server.services.manuscript_annotations import run_annotations

    prev = "写完，把铅笔头搁下，手按在纸上，纸面被手心焐得发潮。"
    cur = "他把烟盒纸翻到背面，手按在纸上，纸面又被手心焐得发潮。"
    out = run_annotations(cur, chapter_number=2, prev_text=prev)
    assert out["available"] is True and out["ok"] is True
    hit = [i for i in out["issues"] if i.get("source") == "cross_chapter_repeat"]
    assert hit and hit[0]["kind"] == "跨章动作描写复读"
    assert out["counts"]["cross_chapter_repeat"] == len(hit)
    located = [a for a in out["annotations"] if a.get("source") == "cross_chapter_repeat" and a.get("located")]
    assert located and 0 <= located[0]["pos_start"] < located[0]["pos_end"] <= len(cur)
    # 第1章：即使传了 prev_text 也不跑跨章项
    out1 = run_annotations(cur, chapter_number=1, prev_text=prev)
    assert not [i for i in out1["issues"] if i.get("source") == "cross_chapter_repeat"]
    assert out1["counts"]["cross_chapter_repeat"] == 0


def test_ay_manuscript_annotations_endpoint_reads_previous_chapter(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    prev = "写完，把铅笔头搁下，手按在纸上，纸面被手心焐得发潮。"
    cur = "他把烟盒纸翻到背面，手按在纸上，纸面又被手心焐得发潮。"
    for num, text in ((1, prev), (2, cur)):
        r = client.post(f"/api/books/{bid}/chapters", json={"number": num, "title": f"第{num}章 测"}, headers=auth)
        assert r.status_code == 200, r.text
        assert client.patch(f"/api/books/{bid}/chapters/{num}", json={"text": text}, headers=auth).status_code == 200

    r = client.post(f"/api/books/{bid}/chapters/2/manuscript-annotations", json={}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["source"] == "file" and d["available"] is True
    assert d["counts"].get("cross_chapter_repeat", 0) >= 1
    assert any(i.get("source") == "cross_chapter_repeat" and i["level"] == "P2" for i in d["issues"])
    assert any(a.get("source") == "cross_chapter_repeat" and a.get("located") for a in d["annotations"])
    # 只读：不改磁盘正文
    assert "他把烟盒纸翻到背面" in (root / "chapters" / "第02章.md").read_text(encoding="utf-8-sig")

    # 第1章端点不跑跨章项
    r1 = client.post(f"/api/books/{bid}/chapters/1/manuscript-annotations", json={}, headers=auth)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["counts"].get("cross_chapter_repeat") == 0
    assert not [i for i in d1["issues"] if i.get("source") == "cross_chapter_repeat"]