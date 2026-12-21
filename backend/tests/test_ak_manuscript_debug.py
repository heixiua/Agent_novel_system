"""阶段AK · C3：编辑器一致性捉虫（四类 P2 提示，不阻断）。

四类各 2 例（触发 / 不触发）：
- check_number_self_consistency
- check_transaction_roles
- check_proper_noun_ownership
- check_duplicate_sentences
外加：全部 P2 + source=editor_debug；collect_issues 带 source；端点可用编辑区正文。
"""
from __future__ import annotations

from pathlib import Path

# 注意（AGENTS.md）：测试模块只许在函数/fixture 内 import server/lib，避免收集阶段固化 settings。


def _M():
    from server.services import manuscript_debug_service

    return manuscript_debug_service


# ---------------------------------------------------------------- 1. 数字自洽


def test_number_self_consistency_triggers_on_price_flip():
    M = _M()
    text = (
        "“号我听了，四十九块，出口不退。”\n"
        "价先咬了，四十块不抹零。敢还价，这号就烂在机器里。\n"
    )
    issues = M.check_number_self_consistency(text)
    assert len(issues) == 1
    it = issues[0]
    assert it["kind"] == M.KIND_NUMBER
    assert "四十九块" in it["detail"] and "四十块" in it["detail"]
    assert len(it["quotes"]) == 2


def test_number_self_consistency_no_false_positive_on_normal_prices():
    M = _M()
    # 一炉四块 / 店租三百块：数值差一个量级（合法），不是同一个价
    text = "一炉四块，电费我先垫着。\n隔壁店租一个月三百块，那是另一码账。\n"
    assert M.check_number_self_consistency(text) == []
    # 同一个数重复说两遍，不算矛盾
    assert M.check_number_self_consistency("四十九块，就四十九块，一枚不少。\n") == []


# ---------------------------------------------------------------- 2. 钱流 / 权责


def test_transaction_roles_triggers_when_payer_and_receiver_flip():
    M = _M()
    text = (
        "敲准了，四十九，一枚一块，你数给我看。\n"
        "“敲错双倍退，我退你九十八。\n"
        "敲对，你收四十九。\n"
    )
    issues = M.check_transaction_roles(text)
    details = " ".join(i["detail"] for i in issues)
    assert any(i["kind"] == M.KIND_ROLES for i in issues)
    assert "四十九" in details
    assert all(i["quotes"] for i in issues)


def test_transaction_roles_no_false_positive_single_direction():
    M = _M()
    # 同一方向反复说（都是对方收钱）不算倒挂
    text = "敲对，你收四十九。再敲对，还是你收四十九，一枚不少。\n"
    assert M.check_transaction_roles(text) == []


def test_transaction_roles_catches_renqing_flip():
    M = _M()
    text = "你听了号，就得替这户担一份人情。\n“拿店担，人情我担着。”\n"
    issues = M.check_transaction_roles(text)
    assert any("担人情" in i["detail"] for i in issues)


# ---------------------------------------------------------------- 3. 专名归属


def test_proper_noun_ownership_triggers_across_two_carriers():
    M = _M()
    text = (
        "他指间夹着催缴单，单子上“贺九万”三个字露得扎眼。\n"
        "裤兜里翻出半截封皮，“贺九万”三个字朝外。\n"
    )
    issues = M.check_proper_noun_ownership(text)
    assert len(issues) == 1
    it = issues[0]
    assert it["kind"] == M.KIND_PROP
    assert "贺九万" in it["detail"]
    assert "催缴单" in it["detail"] and "封皮" in it["detail"]


def test_proper_noun_ownership_no_false_positive_same_carrier():
    M = _M()
    text = (
        "催缴单上写着“贺九万”三个字。\n"
        "另一张催缴单也写着“贺九万”三个字，同一个名字。\n"
    )
    assert M.check_proper_noun_ownership(text) == []


# ---------------------------------------------------------------- 4. 整句重复


def test_duplicate_sentences_triggers_on_verbatim_long_clause():
    M = _M()
    text = (
        "周德海把膝盖从盖上撤下来，手掌撑住冰凉的水泥地。\n"
        "他喘了口气，又站起来。\n"
        "周德海把膝盖从盖上撤下来，手掌撑住冰凉的水泥地。\n"
    )
    issues = M.check_duplicate_sentences(text)
    assert len(issues) == 1
    it = issues[0]
    assert it["kind"] == M.KIND_DUP
    assert len(it["quotes"]) == 2
    assert "膝盖从盖上撤下来" in it["quotes"][0]


def test_duplicate_sentences_no_false_positive_short_or_rewritten():
    M = _M()
    # 短口号 <12 字不报；改写过的相似句也不报
    text = (
        "“先讲价后交底，出口不退。”他说。\n"
        "“先讲价后交底，出口不退。”他又说。\n"
        "周德海把膝盖从盖上撤下来，手掌撑住冰凉的水泥地。\n"
        "周德海把膝盖从盖上慢慢撤下来，手掌撑住水泥地。\n"
    )
    assert M.check_duplicate_sentences(text) == []


# ---------------------------------------------------------------- 5. 结构 / 接线


def test_all_issues_are_p2_editor_debug_and_collect_issues_keeps_source():
    from server.services import gate_service

    M = _M()
    text = (
        "“号我听了，四十九块，出口不退。”\n"
        "价先咬了，四十块不抹零。\n"
        "催缴单上“贺九万”三个字。封皮上“贺九万”三个字。\n"
        "周德海把膝盖从盖上撤下来。\n他站起来。\n周德海把膝盖从盖上撤下来。\n"
    )
    r = M.run_manuscript_debug(text)
    assert r["ok"] is True
    assert r["p0"] == 0 and r["p1"] == 0 and r["p2"] == len(r["result"]) >= 3
    assert set(r["counts"]) == {
        "number_self_consistency", "transaction_roles",
        "proper_noun_ownership", "duplicate_sentences",
        "mental_template_repeat", "amount_motif_repeat",
    }
    for it in r["result"]:
        assert it["level"] == "P2"
        assert it["source"] == "editor_debug"
        assert isinstance(it["quotes"], list) and it["hint"]

    issues = gate_service.collect_issues({"results": {"manuscript_debug": r}})
    assert issues
    assert all(i["level"] == "P2" and i["from"] == "manuscript_debug" for i in issues)
    assert all(i.get("source") == "editor_debug" for i in issues)


def test_run_all_wires_manuscript_debug_as_p2_non_blocking(tmp_path):
    from server.services import gate_service

    text = "一炉四块。他把封皮收好。“号我听了，四十九块。”\n价先咬了，四十块不抹零。\n"
    r = gate_service.run_all(text=text, task="", book_dir=tmp_path, book_slug="ak-test")
    md = r["results"].get("manuscript_debug")
    assert md and md.get("ok") is True
    assert r["checks"].get("manuscript_debug") == "ok"
    assert any(
        i.get("source") == "editor_debug" and i.get("level") == "P2"
        for i in gate_service.collect_issues(r)
    )
    # 捉虫只报 P2：level_summary 的 p0/p1/blocking 不被它推高
    assert md.get("p0") == 0 and md.get("p1") == 0


# ---------------------------------------------------------------- 6. 端点


def test_manuscript_debug_endpoint_uses_editor_text(client, auth, book):
    bid = book["id"]
    r = client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "第1章 捉虫"}, headers=auth)
    assert r.status_code == 200, r.text
    clean = "雨夜很静，他把门关好。\n"
    r = client.patch(f"/api/books/{bid}/chapters/1", json={"text": clean}, headers=auth)
    assert r.status_code == 200, r.text

    # 磁盘正文干净 → 没有提示
    r0 = client.post(f"/api/books/{bid}/chapters/1/manuscript-debug", json={}, headers=auth)
    assert r0.status_code == 200, r0.text
    d0 = r0.json()
    assert d0["ok"] is True and d0["available"] is True and d0["source"] == "file"
    assert d0["issues"] == []

    # 传编辑区未保存正文（带 49/40 矛盾）→ 立刻抓到，且全 P2 + editor_debug
    live = "“号我听了，四十九块，出口不退。”\n价先咬了，四十块不抹零。\n"
    r1 = client.post(
        f"/api/books/{bid}/chapters/1/manuscript-debug", json={"text": live}, headers=auth
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["source"] == "editor"
    assert d1["counts"]["number_self_consistency"] == 1
    assert d1["issues"] and all(i["level"] == "P2" and i["source"] == "editor_debug" for i in d1["issues"])
    # 不写盘：文件里还是干净的那句
    root = Path(client.get(f"/api/books/{bid}", headers=auth).json()["book"]["content_root"])
    assert "雨夜很静" in (root / "chapters" / "第01章.md").read_text(encoding="utf-8-sig")