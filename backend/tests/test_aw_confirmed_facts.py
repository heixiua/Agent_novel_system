# -*- coding: utf-8 -*-
"""阶段AW 单测：上一章状态吃章末 ending + 硬事实卡 confirmed_facts + onebrain 强注入。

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


def _write_json(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_role_cards(root: Path) -> None:
    (root / "canon").mkdir(parents=True, exist_ok=True)
    (root / "canon" / "角色.md").write_text(
        "# 角色\n\n## 周德海\n\n- 别名：海老板\n巷口洗衣店夜班老板，欠贺九万三万八。\n\n"
        "## 麻六\n\n- 别名：麻六\n巷口闲汉，替人传话抽三成。\n",
        encoding="utf-8",
    )


def test_aw_chapter_ending_and_previous_state_uses_ending(tmp_path: Path):
    from server.services.archive_build_service import build_archive
    from server.services.chapter_card_service import _previous_state
    from server.routers.production_context import _lean_prev_state

    root = tmp_path
    (root / "chapters").mkdir()
    text = (
        "开头洗工衣：周德海把两件工衣挂上绳。\n\n"
        + "中间街坊来问价，麻六在旁边听着。" * 60 + "\n\n"
        "麻六走到巷子当中，扯着嗓子喊了一声：“四十九起——先讲价——后交底——”\n\n"
        "周德海拿起铅笔头，余光扫到纸角上多了一行小字，不是他的字。\n\n"
        "五零四，价还能再抬。\n"
    )
    (root / "chapters" / "第02章.md").write_text(text, encoding="utf-8")
    _write_role_cards(root)

    out = build_archive(root)
    assert out["ok"] is True
    cont = json.loads((root / "canon" / "chapter_continuity.json").read_text(encoding="utf-8"))
    ch2 = cont["chapters"]["2"]
    assert "ending" in ch2  # 旧字段保留 + 新字段
    assert "summary" in ch2 and ch2["summary"].startswith("开头洗工衣")
    assert "五零四，价还能再抬。" in ch2["ending"]
    assert "开头洗工衣" not in ch2["ending"]
    assert 0 < len(ch2["ending"]) <= 300

    prev = _previous_state(root, 3)
    assert "章末：" in prev and "五零四，价还能再抬。" in prev
    assert "摘要：" not in prev and "开头洗工衣" not in prev

    src, lean = _lean_prev_state(root, 3)
    assert src == "canon/chapter_continuity.json"
    assert "章末：" in lean and "五零四，价还能再抬。" in lean
    assert "摘要：" not in lean and "正文开头" not in lean

    # 旧档案缺 ending 时：从上一章正文现算章末，不会退回开头摘录
    ch2.pop("ending", None)
    _write_json(root / "canon" / "chapter_continuity.json", cont)
    prev_old = _previous_state(root, 3)
    assert "章末：" in prev_old and "五零四" in prev_old and "摘要：" not in prev_old
    _, lean_old = _lean_prev_state(root, 3)
    assert "章末：" in lean_old and "五零四" in lean_old and "正文开头" not in lean_old


def test_aw_confirmed_facts_proposal_and_save_roundtrip(tmp_path: Path):
    from server.services.confirmed_facts_service import (
        build_proposal, format_confirmed_facts, load_confirmed_facts, save_confirmed_facts,
    )

    root = tmp_path
    _write_role_cards(root)
    text = (
        "周德海把四枚硬币推给麻六，说这四块算我请你的。\n\n"
        "麻六把硬币拢进手心，喊了一声：“行，周老板，四十九起。”\n\n"
        "五零四，价还能再抬。\n"
    )
    (root / "chapters").mkdir()
    (root / "chapters" / "第02章.md").write_text(text, encoding="utf-8")
    _write_json(root / "canon" / "chapter_continuity.json", {
        "chapters": {
            "2": {
                "start": "第一天", "end": "夜里", "main_place": "", "places": [],
                "cast": ["周德海", "麻六"],
                "summary": "开头洗工衣：周德海把两件工衣挂上绳。",
                "ending": "周德海把四枚硬币推给麻六。五零四，价还能再抬。",
            },
        },
    })
    _write_json(root / "canon" / "character_state.json", {
        "characters": {
            "周德海": [{
                "chapter": 2,
                "state": {
                    "condition": "把四枚硬币推给麻六，纸上写清四块已清。",
                    "changes": ["周德海把四枚硬币推给麻六，写清四块已清。"],
                },
            }],
            "麻六": [{"chapter": 2, "state": {"condition": "本章仅出场，未提取到明确处境变化", "changes": []}}],
        },
    })
    _write_json(root / "canon" / "数值总账.json", {
        "items": [{"chapter": 2, "text": "麻六四块已清"}],
    })

    prop = build_proposal(root, 2)
    assert prop["ok"] is True and prop["available"] is True
    items = prop["items"]
    assert 5 <= len(items) <= 10, items
    assert all(it["key"] in ("time", "cast", "place", "prop", "number", "event", "hook") for it in items)
    assert all(it["text"] and it["source"] for it in items)
    assert not any("开头洗工衣" in it["text"] for it in items)
    assert any(it["key"] == "time" and "第一天" in it["text"] for it in items)
    assert any(it["key"] == "cast" and "周德海" in it["text"] and "洗衣店" in it["text"] for it in items)
    assert any(it["key"] == "cast" and "周德海" in it["text"] and "本章称呼：周老板" in it["text"] for it in items)
    assert any(it["key"] == "number" and "四块" in it["text"] for it in items)
    assert any(it["key"] == "hook" and "五零四" in it["text"] for it in items)
    # 地点空就留空，不造
    assert not any(it["key"] == "place" for it in items)

    # 人工勾选其中 4 条 → 落盘 + 读回
    chosen = items[:4]
    saved = save_confirmed_facts(root, 2, chosen)
    assert saved["ok"] is True and saved["count"] == 4
    raw = json.loads((root / "canon" / "confirmed_facts.json").read_text(encoding="utf-8"))
    assert raw["chapters"]["2"]["items"] == saved["items"]
    assert raw["chapters"]["2"]["confirmed_at"]
    loaded = load_confirmed_facts(root, 2)
    assert loaded == saved["items"]
    fmt = format_confirmed_facts(loaded)
    assert fmt.startswith("1. ") and "\n4. " in fmt and "\n5. " not in fmt

    # append by chapter：写第3章不覆盖第2章
    save_confirmed_facts(root, 3, [{"key": "time", "text": "第3章时间锚点", "source": "chapters/第03章.md#ending"}])
    raw2 = json.loads((root / "canon" / "confirmed_facts.json").read_text(encoding="utf-8"))
    assert raw2["chapters"]["2"]["items"] == saved["items"]
    assert raw2["chapters"]["3"]["items"][0]["text"] == "第3章时间锚点"
    assert load_confirmed_facts(root, 1) == []

    # 没有正文：不出候选、不编造
    empty = build_proposal(root, 9)
    assert empty["available"] is False and empty["items"] == [] and empty["count"] == 0


def test_aw_onebrain_injects_prev_facts_and_ch1_empty_safe(tmp_path: Path):
    from server.services.confirmed_facts_service import save_confirmed_facts
    from server.services.onebrain_service import (
        ONEBRAIN_PROMPT_VERSION, _INPUT_KEYS, inputs_from_context,
        prepare_onebrain_inputs, render_onebrain_prompt,
    )
    from server.prompting.registry import get_prompt, reload_prompts

    assert ONEBRAIN_PROMPT_VERSION == "4"
    reload_prompts()
    p = get_prompt("chapter_onebrain")
    assert p.version == "4" and "prev_facts" in p.vars and "{{prev_block}}" in p.body

    root = tmp_path
    (root / "chapters").mkdir()
    prev_text = "开头洗工衣。\n\n" + ("中间街坊问价。" * 20) + "\n\n周德海写清：麻六，四块，已清。\n\n五零四，价还能再抬。"
    (root / "chapters" / "第02章.md").write_text(prev_text, encoding="utf-8")
    save_confirmed_facts(root, 2, [
        {"key": "cast", "text": "周德海：巷口洗衣店夜班老板（别名：海老板）", "source": "canon/角色.md#周德海"},
        {"key": "time", "text": "时间锚点：第一天 → 夜里", "source": "canon/chapter_continuity.json#chapters.2"},
        {"key": "hook", "text": "章末停点：五零四，价还能再抬。", "source": "chapters/第02章.md#ending"},
    ])

    card = (
        "# 章纲卡 · 第03章《试》\n\n"
        "## 一、本章必发生的 3 件事\n1. 周德海守住门牌价。\n\n"
        "## 三、章末钩子\n麻六在门口喊有人出六十。\n\n"
        "## 五、给写手的口气与拍感\n松，短句。\n"
    )
    ctx = {"parts": [
        {"label": "章纲卡（写手指令）", "text": card},
        {"label": "总纲（书级卖点/冲突引擎/主角弧）", "text": "总纲内容" * 80},
        {"label": "上一章状态（衔接）", "text": "时间：第一天 → 夜里\n出场：周德海、麻六\n章末：周德海写清：麻六，四块，已清。五零四，价还能再抬。"},
    ]}
    inp = inputs_from_context(book_name="书", chapter=3, ctx=ctx, card_text=card, book_root=root)
    assert list(inp.keys()) == list(_INPUT_KEYS)
    assert "prev_facts" in _INPUT_KEYS
    assert inp["prev_facts"].startswith("1. ")
    assert "3. 章末停点：五零四，价还能再抬。" in inp["prev_facts"]
    assert "【上一章已确认硬事实】" in inp["prev_block"]
    assert inp["prev_facts"] in inp["prev_block"]
    assert "【上一章末尾（原文）】" in inp["prev_block"]
    assert inp["prev_tail"].endswith("五零四，价还能再抬。")
    prompt = render_onebrain_prompt(inp)
    assert "【上一章已确认硬事实】" in prompt and "周德海：巷口洗衣店夜班老板" in prompt
    assert "【上一章状态（衔接）】" in prompt and "【上一章末尾（原文）】" in prompt
    assert "{{" not in prompt
    assert "上一章已确认硬事实" in inp["prev_block"] and "严格遵守" in inp["prev_block"]

    # 第 1 章：即使磁盘有上一章硬事实，也强制清空且 prompt 不出现上一章内容
    first = inputs_from_context(book_name="书", chapter=1, ctx=ctx, card_text=card, book_root=root)
    assert first["prev_facts"] == "" and first["prev_state"] == "" and first["prev_tail"] == ""
    assert first["prev_block"] == ""
    p1 = render_onebrain_prompt(first)
    assert "上一章" not in p1 and "五零四，价还能再抬" not in p1 and "周德海：巷口" not in p1

    # prepare_onebrain_inputs 兼容旧调用（不传 prev_facts）与显式传入
    old = prepare_onebrain_inputs(
        title="书", genre="历史", seed="种子", protagonist="主角", rule="规则",
        chapter_event="有一件事", ending_stop="停点", tone="", chapter=2,
    )
    assert old["prev_facts"] == "" and old["prev_block"] == ""
    nxt = prepare_onebrain_inputs(
        title="书", genre="历史", seed="种子", protagonist="主角", rule="规则",
        chapter_event="下一件事", ending_stop="停点", tone="冷", chapter=2,
        prev_state="章末：上一章结束。", prev_tail="最后一句。", prev_facts="1. 周德海：夜班老板",
    )
    assert "【上一章已确认硬事实】" in nxt["prev_block"] and "1. 周德海：夜班老板" in nxt["prev_block"]
    # 显式传 prev_facts 但状态/末尾全空：也应渲染出硬事实块
    only_facts = prepare_onebrain_inputs(
        title="书", genre="历史", seed="种子", protagonist="主角", rule="规则",
        chapter_event="下一件事", ending_stop="停点", tone="冷", chapter=2,
        prev_facts="1. 周德海：夜班老板",
    )
    assert "【上一章已确认硬事实】" in only_facts["prev_block"]
    assert "【上一章状态（衔接）】" not in only_facts["prev_block"]


def test_aw_adopt_endpoint_proposal_and_confirmed_facts_roundtrip(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    _write_role_cards(root)
    text = "周德海把四枚硬币推给麻六，说这四块算我请你的。\n\n麻六喊了一声：“四十九起。”\n\n五零四，价还能再抬。"
    drafts = root / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    name = "ch02_aw.json"
    _write_json(drafts / name, {
        "chapter": 2, "text": text, "created_at": "2026-12-22T00:00:00",
        "check": {"pass": False, "p1_count": 1, "p2_count": 0},
    })

    # 候选接口：按草稿正文抽，只读
    r = client.get(f"/api/books/{bid}/chapters/2/confirmed-facts/proposal?name={name}", headers=auth)
    assert r.status_code == 200, r.text
    prop = r.json()
    assert prop["ok"] is True and prop["available"] is True and prop["chapter"] == 2
    assert prop["count"] >= 2 and len(prop["items"]) == prop["count"]
    for it in prop["items"]:
        assert it["key"] and it["text"] and it["source"]
    assert not (root / "canon" / "confirmed_facts.json").exists()  # 只读不写盘

    chosen = prop["items"][:2]
    r2 = client.post(
        f"/api/books/{bid}/drafts/{name}/adopt",
        json={
            "human_ok": True,
            "final_review": {"character_state": True, "causal_logic": True,
                             "physical_common_sense": True, "villain_exit": True},
            "confirmed_facts": chosen,
        },
        headers=auth,
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["status"] == "review" and body["check_pass"] is False
    assert body["confirmed_facts"]["ok"] is True and body["confirmed_facts"]["count"] == 2
    raw = json.loads((root / "canon" / "confirmed_facts.json").read_text(encoding="utf-8"))
    assert raw["chapters"]["2"]["items"] == body["confirmed_facts"]["items"]
    assert raw["chapters"]["2"]["confirmed_at"]

    # 采纳后不带 name 的候选接口读正式章
    r3 = client.get(f"/api/books/{bid}/chapters/2/confirmed-facts/proposal", headers=auth)
    assert r3.status_code == 200, r3.text
    assert r3.json()["available"] is True and r3.json()["count"] >= 2

    # 不传 confirmed_facts 的采纳不会改写已落盘文件（另建一本书做干净验证）
    r4 = client.post(
        f"/api/books/{bid}/drafts/{name}/adopt",
        json={"human_ok": True, "final_review": {}},
        headers=auth,
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["confirmed_facts"]["skipped"] is True
    raw_after = json.loads((root / "canon" / "confirmed_facts.json").read_text(encoding="utf-8"))
    assert raw_after == raw