"""数值总账 / 时间线 随章回写（chapter_archive.sync_ledger / sync_timeline）。

覆盖：数值累加（变化→结余）正确、待确认分支（不猜不凑）、幂等（同章重跑不重复累加）、
读回一致（T3）、时间线写明/推算/冲突、人审标记保留、events 兜底取文。

注意：模块级不 import lib.*/server.*，只在函数内 import（AGENTS.md 测试规矩）。
"""
import json


def _write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, str):
        p.write_text(obj, encoding="utf-8")
    else:
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _numbers(root, facts):
    _write(root / "canon" / "numbers.json", {"book": "t", "facts": facts, "forbidden": []})


def _events(root, chapter, lines):
    """造一份最小 scene events：每行一个 line 事件（模拟角色台词/动作原文）。"""
    ev = {"chapter": chapter, "pov": "周砚", "scenes": [
        {"id": "A1-B1", "location": "值房", "present": ["周砚"],
         "events": [{"seq": i + 1, "actor": "周砚", "kind": "speak", "line": s,
                     "action": ""} for i, s in enumerate(lines)]},
    ]}
    return _write(root / "drafts" / f"scene_第{chapter:02d}章_events.json", ev)


def _ledger(root):
    return json.loads((root / "canon" / "数值总账.json").read_text(encoding="utf-8"))


def _timeline(root):
    return json.loads((root / "canon" / "时间线.json").read_text(encoding="utf-8"))


def test_sync_ledger_accumulates_change_to_balance(tmp_path):
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [
        {"key": "房钱", "value": "一钱五分", "aliases": ["房钱", "房钱条子"]},
    ])
    r1 = sync_ledger(tmp_path, 1, text="他把房钱付了二钱一分，转身就走。")
    assert r1["ok"], r1
    assert r1["moves"] == 1, r1
    lg = _ledger(tmp_path)
    item = next(i for i in lg["items"] if i["item"] == "房钱")
    assert item["balance"] == -21.0, item          # 二钱一分 = 21 分，付出为负
    assert item["moves"][0]["chapter"] == 1
    assert item["moves"][0]["quote"].startswith("他把房钱付了")

    r2 = sync_ledger(tmp_path, 2, text="房钱又付了三分。")
    assert r2["ok"], r2
    lg = _ledger(tmp_path)
    item = next(i for i in lg["items"] if i["item"] == "房钱")
    assert [m["chapter"] for m in item["moves"]] == [1, 2], item
    assert item["balance"] == -24.0, item          # 21 + 3
    assert lg["last_chapter"] == 2
    assert r2["saved_to"] == "canon/数值总账.json"


def test_sync_ledger_income_is_positive(tmp_path):
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [{"key": "工食银", "value": "三分", "aliases": ["工食银"]}])
    r = sync_ledger(tmp_path, 1, text="赵包头把工食银领了三分，揣进怀里。")
    assert r["ok"] and r["moves"] == 1, r
    item = next(i for i in _ledger(tmp_path)["items"] if i["item"] == "工食银")
    assert item["balance"] == 3.0, item            # 收为证


def test_sync_ledger_pending_when_item_unknown(tmp_path):
    """看不出科目 → 进 pending，不建账、不凑结余（官方硬规矩 2）。"""
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [{"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]}])
    r = sync_ledger(tmp_path, 1, text="他随手付了四两七钱，没说是哪一笔。")
    assert r["ok"], r
    assert r["moves"] == 0, r
    lg = _ledger(tmp_path)
    assert lg["items"] == [], lg
    assert lg["pending"] and "看不出科目" in lg["pending"][0]["reason"], lg["pending"]
    assert lg["pending"][0]["chapter"] == 1


def test_sync_ledger_pending_when_hedged_or_ambiguous(tmp_path):
    """「该付」是意向、「收了又付」方向不明 → 都进待确认，不进结余。"""
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [{"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]}])
    r = sync_ledger(tmp_path, 1, text="房钱该付二钱。")
    assert r["ok"] and r["moves"] == 0, r
    reasons = [p["reason"] for p in _ledger(tmp_path)["pending"]]
    assert any("推测语气" in x for x in reasons), reasons

    r = sync_ledger(tmp_path, 2, text="房钱收了又付了二钱。")
    assert r["ok"] and r["moves"] == 0, r
    reasons = [p["reason"] for p in _ledger(tmp_path)["pending"] if p["chapter"] == 2]
    assert any("方向不明" in x for x in reasons), reasons


def test_sync_ledger_idempotent_and_readback(tmp_path):
    """同章重跑不重复累加；落盘后读回与返回一致（T3）。"""
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [{"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]}])
    text = "他把房钱付了二钱一分。"
    first = sync_ledger(tmp_path, 1, text=text)
    assert first["ok"], first
    again = sync_ledger(tmp_path, 1, text=text)
    assert again["ok"], again
    item = next(i for i in _ledger(tmp_path)["items"] if i["item"] == "房钱")
    assert len(item["moves"]) == 1, item
    assert item["balance"] == -21.0, item

    # 读回：文件内容与再解析结果一致
    raw = (tmp_path / "canon" / "数值总账.json").read_text(encoding="utf-8")
    doc = json.loads(raw)
    assert doc["items"] == _ledger(tmp_path)["items"]
    assert again["items"] == len(doc["items"])
    assert again["chapter"] == 1


def test_sync_ledger_keeps_human_marks(tmp_path):
    """人审标记不被重跑冲掉：doc 级 + item 级都保留。"""
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [{"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]}])
    _write(tmp_path / "canon" / "数值总账.json", {
        "generated_by": "x", "human_reviewed": True, "human_note": "已核",
        "items": [{"item": "房钱", "unit": "分", "human_reviewed": True,
                   "moves": [], "balance": 0}],
        "pending": [{"chapter": 1, "reason": "旧噪声", "quote": "x", "human_dismissed": True}],
    })
    r = sync_ledger(tmp_path, 1, text="他把房钱付了二钱一分。")
    assert r["ok"], r
    lg = _ledger(tmp_path)
    assert lg.get("human_reviewed") is True and lg.get("human_note") == "已核"
    item = next(i for i in lg["items"] if i["item"] == "房钱")
    assert item.get("human_reviewed") is True, item
    assert any(p.get("human_dismissed") for p in lg["pending"]), lg["pending"]


def test_sync_ledger_from_scene_events(tmp_path):
    """不传 text 时从 drafts/scene_事件 的 line/action 取文（composer 前的兜底）。"""
    from server.services.chapter_archive import sync_ledger

    _numbers(tmp_path, [{"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]}])
    _events(tmp_path, 3, ["房钱我付了三分，你数好。"])
    r = sync_ledger(tmp_path, 3)
    assert r["ok"], r
    assert r["moves"] == 1, r
    item = next(i for i in _ledger(tmp_path)["items"] if i["item"] == "房钱")
    assert item["balance"] == -3.0, item


def test_sync_ledger_no_events_no_text_is_noop(tmp_path):
    from server.services.chapter_archive import sync_ledger

    r = sync_ledger(tmp_path, 5)
    assert r["ok"], r
    assert r["moves"] == 0
    assert _ledger(tmp_path)["items"] == []


def test_sync_timeline_marks_written_vs_inferred(tmp_path):
    from server.services.chapter_archive import sync_timeline

    r1 = sync_timeline(tmp_path, 1, text="九月十五这天，值房的门半开着。")
    assert r1["ok"], r1
    assert r1["mark"].startswith("九月十五"), r1
    assert r1["certainty"] == "high", r1
    assert r1["evidence"] == "正文写明", r1

    r2 = sync_timeline(tmp_path, 2, text="三日后，周砚又来了值房。")
    assert r2["ok"], r2
    assert r2["evidence"] == "由相对表述推算", r2
    assert r2["certainty"] == "medium", r2
    rows = _timeline(tmp_path)["chapters"]
    assert [r["chapter"] for r in rows] == [1, 2], rows
    assert rows[1]["base"] == rows[0]["mark"], rows


def test_sync_timeline_relative_to_next_day_keeps_full_sentence_meaning(tmp_path):
    from server.services.chapter_archive import sync_timeline

    r = sync_timeline(tmp_path, 1, text="次日清晨，鸡叫头遍，他起身出门。")
    assert r["ok"], r
    assert r["mark"] == "次日", r


def test_sync_timeline_idempotent_and_readback(tmp_path):
    from server.services.chapter_archive import sync_timeline

    sync_timeline(tmp_path, 1, text="九月十五，值房。")
    again = sync_timeline(tmp_path, 1, text="九月十五，值房。")
    assert again["ok"], again
    rows = _timeline(tmp_path)["chapters"]
    assert len([r for r in rows if r["chapter"] == 1]) == 1, rows
    assert again["chapters"] == len(rows)
    raw = json.loads((tmp_path / "canon" / "时间线.json").read_text(encoding="utf-8"))
    assert raw["chapters"] == rows


def test_sync_timeline_flags_backwards_date(tmp_path):
    """本章日期早于上一章 → 标 conflict 交人判，不擅自改（官方硬规矩 3）。"""
    from server.services.chapter_archive import sync_timeline

    sync_timeline(tmp_path, 1, text="九月十五，值房点卯。")
    r2 = sync_timeline(tmp_path, 2, text="九月十二那天，他把工票压在册底。")
    assert r2["ok"], r2
    row = next(x for x in _timeline(tmp_path)["chapters"] if x["chapter"] == 2)
    assert "conflict" in row, row
    assert "早于第1章" in row["conflict"], row


def test_sync_timeline_keeps_human_marks(tmp_path):
    from server.services.chapter_archive import sync_timeline

    _write(tmp_path / "canon" / "时间线.json", {
        "generated_by": "x", "human_reviewed": True, "human_note": "已核",
        "chapters": [{"chapter": 1, "mark": "九月十五", "human_reviewed": True,
                      "human_note": "人定为十五"}],
    })
    r = sync_timeline(tmp_path, 1, text="九月十五，值房点卯。")
    assert r["ok"], r
    tl = _timeline(tmp_path)
    assert tl.get("human_reviewed") is True
    row = next(x for x in tl["chapters"] if x["chapter"] == 1)
    assert row.get("human_reviewed") is True and row.get("human_note") == "人定为十五"


def test_sync_timeline_no_date_is_low(tmp_path):
    from server.services.chapter_archive import sync_timeline

    r = sync_timeline(tmp_path, 1, text="值房里灯芯爆了一下，他抬头。")
    assert r["ok"], r
    assert r["certainty"] == "low", r
    assert r["evidence"] == "正文未写时间", r


def test_both_sync_write_under_canon_and_verify(tmp_path):
    """两个 json 都落在 canon/ 下，读回结构与返回一致。"""
    from server.services.chapter_archive import sync_ledger, sync_timeline

    _numbers(tmp_path, [{"key": "房钱", "value": "一钱五分", "aliases": ["房钱"]}])
    lg = sync_ledger(tmp_path, 2, text="九月十五，他把房钱付了二钱一分。")
    tl = sync_timeline(tmp_path, 2, text="九月十五，他把房钱付了二钱一分。")
    assert lg["ok"] and tl["ok"], (lg, tl)
    assert (tmp_path / "canon" / "数值总账.json").is_file()
    assert (tmp_path / "canon" / "时间线.json").is_file()
    assert _ledger(tmp_path)["last_chapter"] == 2
    assert _timeline(tmp_path)["last_chapter"] == 2
