# -*- coding: utf-8 -*-
"""阶段AG 单测：对白落地机检（check_dialogue_landing P1）+ gate_service.run_all 接入。

模块级不 import lib.* / server.*，只在测试函数内 import。全部离线。
"""
from __future__ import annotations

import json


def _events(lines_by_scene: dict) -> dict:
    """构造 events.json 结构（与 scene_sim_service 落盘一致：scenes[].events[].line）。"""
    scenes = []
    for si, lines in lines_by_scene.items():
        evs = []
        for i, ln in enumerate(lines, 1):
            if isinstance(ln, tuple):
                actor, text = ln
            else:
                actor, text = "甲", ln
            evs.append({"seq": i, "actor": actor, "line": text, "action": "说"})
        scenes.append({"id": f"s{si}", "title": "场", "events": evs})
    return {"chapter": 1, "pov": "甲", "scene_count": len(scenes), "scenes": scenes}


def _long_quote(n_han: int = 100) -> str:
    """生成 n_han 个汉字（无重复 4-gram，避免误判落地）。"""
    base = "春江潮水连海平海上明月共潮生滟滟随波千万里何处春江无月明江流宛转绕芳甸月照花林皆似霰空里流霜不觉飞汀上白沙看不见"
    return (base * ((n_han // len(base)) + 1))[:n_han]


def test_dialogue_enough_and_landed_no_p1():
    """对白足（≥900 汉字）+ events.line 全部落地 → checked、P1=0。"""
    from server.services.narrative_quality_service import check_dialogue_landing

    l1 = "这日子是印好的，不是我拿笔改的，要提前那得加钱，按价算。"
    l2 = "查账可以，误工费你结，多耽误一天这店就多开一天灯。"
    text = f"“{l1}”陈九斤先笑了一声。“{l2}”\n"
    for i in range(10):
        text += f"“{_long_quote(100)[i:i + 96]}”\n"
    r = check_dialogue_landing(text, _events({1: [("陈九斤", l1), ("钱有进", l2)]}))
    assert r["ok"] is True and r["status"] == "checked"
    assert r["dialogue_han"] >= 900 and r["floor"] == 900
    assert r["line_total"] == 2 and r["line_landed"] == 2 and r["landing_rate"] == 1.0
    assert r["result"] == [] and r["p1"] == 0 and r["p2"] == 0


def test_dialogue_short_triggers_p1_with_floor_detail():
    """对白不足（<900）→ P1「对白未落地」，detail 列实际对白字数/下限/差/落地条数/总数。"""
    from server.services.narrative_quality_service import check_dialogue_landing

    l1 = "这日子是印好的，不是我拿笔改的。"
    l2 = "查账可以，误工费你结。"
    text = f"“{l1}”他说。“{l2}”她答。"
    r = check_dialogue_landing(text, _events({1: [("甲", l1), ("乙", l2)]}))
    assert r["status"] == "checked"
    assert r["dialogue_han"] < 900 and r["dialogue_shortfall"] == 900 - r["dialogue_han"]
    assert r["line_landed"] == 2 and r["line_total"] == 2 and r["landing_rate"] == 1.0
    assert r["p1"] == 1 and len(r["result"]) == 1
    it = r["result"][0]
    assert it["level"] == "P1" and it["kind"] == "对白未落地"
    assert f"对白汉字 {r['dialogue_han']} < 下限 900（差 {900 - r['dialogue_han']} 字" in it["detail"]
    assert "落地 2/2 条" in it["detail"] and "未落地 0 条" in it["detail"]
    assert "events.line" not in it["detail"]  # 落地率够，只报字数
    # floor 参数可覆盖（单一来源默认 900，传小值即不报）
    r2 = check_dialogue_landing(text, _events({1: [l1, l2]}), floor=10)
    assert r2["floor"] == 10 and r2["p1"] == 0


def test_dialogue_enough_but_lines_unlanded_lists_top3_originals():
    """对白足但 events.line 落地率低 → P1，detail 列落地条数/总数 + 未落地前 3 条 line 原文。"""
    from server.services.narrative_quality_service import check_dialogue_landing

    lines = [
        "第一句台词完全没写进正文里面去。",
        "第二句台词也被写稿的人整条省略了。",
        "第三句台词不知道跑到哪里去了呢。",
        "第四句台词同样没有出现在正文里面。",
    ]
    text = "\n".join(f"“{_long_quote(100)}”" for _ in range(10))  # 1000 汉字对白，与 lines 无关
    r = check_dialogue_landing(text, _events({1: lines[:2], 2: lines[2:]}))
    assert r["dialogue_han"] >= 900 and r["floor"] == 900
    assert r["line_total"] == 4 and r["line_landed"] == 0 and r["landing_rate"] == 0.0
    assert len(r["unlanded"]) == 4
    assert r["p1"] == 1
    it = r["result"][0]
    assert it["level"] == "P1" and it["kind"] == "对白未落地"
    assert "events.line 落地率 0/4=0.00 < 0.7" in it["detail"]
    assert "落地 0/4 条" in it["detail"]
    assert "未落地前 3 条 line 原文" in it["detail"]
    for ln in lines[:3]:
        assert ln in it["detail"]
    assert lines[3] not in it["detail"], "只列前 3 条"


def test_events_without_line_skips_unavailable():
    """events 没有 line（无 scenes / events 无 line / 非对象）→ unavailable，不误报。"""
    from server.services.narrative_quality_service import check_dialogue_landing

    text = "他走到门口。没有一句对白。"
    # 1) 只有 action 没有 line
    ev = {"scenes": [{"id": "s1", "events": [{"actor": "甲", "action": "推门"}, {"actor": "乙", "line": "  "}]}]}
    r = check_dialogue_landing(text, ev)
    assert r["ok"] is True and r["status"] == "unavailable" and r["p1"] == 0 and r["result"] == []
    assert "没有 line" in r["note"]
    # 2) 空 scenes
    r2 = check_dialogue_landing(text, {"scenes": []})
    assert r2["status"] == "unavailable" and r2["p1"] == 0
    # 3) 非 dict/list
    r3 = check_dialogue_landing(text, None)
    assert r3["status"] == "unavailable" and r3["p1"] == 0


def test_no_quotes_in_text_triggers_p1():
    """正文无任何引号对白 → 对白汉字 0 → P1（即使 events 有 line）。"""
    from server.services.narrative_quality_service import check_dialogue_landing

    l1 = "这日子是印好的，不是我拿笔改的。"
    text = "他把合同复印件推回柜台，低头数了数袖口里的硬币，没吭声。" * 20
    r = check_dialogue_landing(text, _events({1: [l1]}))
    assert r["dialogue_han"] == 0 and r["dialogue_ratio"] == 0.0
    assert r["p1"] == 1
    it = r["result"][0]
    assert it["level"] == "P1" and it["kind"] == "对白未落地"
    assert "对白汉字 0 < 下限 900" in it["detail"] and "落地 0/1 条" in it["detail"]
    assert l1 in it["detail"]


def test_thresholds_reuse_v1_and_dialogue_floor_single_source():
    """阈值同源：落地率 0.7；floor 取 QUANT['dialogue_han_lo']=900；落地判定复用 V1 0.55 / 8 字（短行子串 / LCS 路径）。"""
    from server.prompting.style_library import QUANT
    from server.services import narrative_quality_service as nq

    assert nq.DIALOGUE_LANDING_RATE_MIN == 0.7
    assert nq._dialogue_floor_default() == int(QUANT["dialogue_han_lo"]) == 900
    assert nq.BEAT_LANDING_COVERAGE_MIN == 0.55 and nq.BEAT_LANDING_LCS_MIN == 8

    # 短行（<4 字）原样出现算落地 / 不出现不算；长行仅 8 字公共子串（覆盖率低）也按 LCS≥8 算落地
    short_ok = "别动"
    long_line = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉"
    body = f"他说：“{short_ok}。”然后念道：“甲乙丙丁戊己庚辛”停了下来。" + "“" + _long_quote(100) + "”" * 10
    r = nq.check_dialogue_landing(body, _events({1: [short_ok, "别走", long_line]}))
    by_line = {x["line"]: x for x in r["lines"]}
    assert by_line[short_ok]["landed"] is True and by_line["别走"]["landed"] is False
    assert by_line[long_line]["landed"] is True and by_line[long_line]["lcs"] >= 8


def test_gate_run_all_wires_dialogue_landing_p1(tmp_path):
    """gate_service.run_all：有 events.json → results['dialogue_landing_check'] 进 collect_issues/level_summary（P1）；无 events → unavailable 不报。"""
    from server.services import gate_service as G

    def _book(name: str):
        bd = tmp_path / name
        (bd / "canon").mkdir(parents=True)
        (bd / "chapters").mkdir()
        (bd / "drafts").mkdir()
        (bd / "canon" / "characters.json").write_text(json.dumps({
            "characters": [
                {"id": "甲", "name": "甲", "voice": "短句。口头禅“依据何在？”。"},
                {"id": "乙", "name": "乙", "voice": "粗哑。口头禅“老子不信”。"},
            ]
        }, ensure_ascii=False), encoding="utf-8")
        return bd

    text = "甲把账册推过去。\n\n“这日子是印好的，不是我拿笔改的。”甲说。\n\n“查账可以，误工费你结。”乙说。\n"
    ev = _events({1: [("甲", "这日子是印好的，不是我拿笔改的。"), ("乙", "查账可以，误工费你结。")]})

    # 无 events.json → unavailable，不产生 dialogue_landing_check 的 issue
    bd0 = _book("book0")
    r0 = G.run_all(text, "", bd0, "书", baseline="", chapter=1)
    d0 = r0["results"]["dialogue_landing_check"]
    assert d0["ok"] is True and d0["status"] == "unavailable" and d0["p1"] == 0
    assert r0["checks"]["dialogue_landing_check"] == "unavailable"
    assert not any(i["from"] == "dialogue_landing_check" for i in G.collect_issues(r0))

    # 有 events.json（对白不足 900）→ P1 进 collect_issues 与 level_summary
    bd1 = _book("book1")
    (bd1 / "drafts" / "scene_第01章_events.json").write_text(json.dumps(ev, ensure_ascii=False), encoding="utf-8")
    r1 = G.run_all(text, "", bd1, "书", baseline="", chapter=1)
    d1 = r1["results"]["dialogue_landing_check"]
    assert d1["ok"] is True and d1["status"] == "checked" and d1["p1"] == 1
    assert d1["line_total"] == 2 and d1["line_landed"] == 2 and d1["dialogue_han"] < 900
    issues = [i for i in G.collect_issues(r1) if i["from"] == "dialogue_landing_check"]
    assert len(issues) == 1 and issues[0]["level"] == "P1" and issues[0]["kind"] == "对白未落地"
    assert r1["level_summary"]["p1"] == sum(1 for i in G.collect_issues(r1) if i["level"] == "P1")
    assert r1["level_summary"]["blocking"] is True and G.count_gate_levels(r1)[0] >= 1
    # 与无 events 的同一稿相比，P1 恰好多 1 条（AG 这条）
    assert r1["level_summary"]["p1"] == r0["level_summary"]["p1"] + 1

    # events.json 损坏 → failed，不静默通过
    bd2 = _book("book2")
    (bd2 / "drafts" / "scene_第01章_events.json").write_text("{bad json", encoding="utf-8")
    r2 = G.run_all(text, "", bd2, "书", baseline="", chapter=1)
    d2 = r2["results"]["dialogue_landing_check"]
    assert d2["ok"] is False and "events.json 读取失败" in d2["error"]
    assert r2["checks"]["dialogue_landing_check"] == "failed"