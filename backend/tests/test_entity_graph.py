"""阶段D：知识图谱增量闭环测试（增量 upsert / gate 未入库与冲突 / promote API 备份 / 五态）。

注意：模块级不 import lib.* / server.*，只在函数内 import（AGENTS.md 测试规矩）。
"""
import json
from pathlib import Path
from urllib.parse import quote


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _seed_book(root: Path, *, characters=("甲", "乙"), locations=("县前街",)) -> None:
    _w(root / "canon" / "characters.json", json.dumps({
        "characters": [{"id": n, "name": n, "role": "", "description": "", "voice": ""}
                       for n in characters],
    }, ensure_ascii=False, indent=2))
    _w(root / "canon" / "locations.json", json.dumps({
        "locations": [{"name": n, "type": "", "description": "", "region": ""}
                      for n in locations],
    }, ensure_ascii=False, indent=2))


def test_ingest_two_chapters_merges_nodes_edges_and_keeps_first_source(tmp_path):
    from server.services import entity_graph_service as EGS

    root = tmp_path / "book"
    _seed_book(root)
    ev1 = {
        "chapter": 1,
        "scenes": [{
            "title": "堂上问账", "location": "县衙大堂，午后",
            "present": ["甲", "乙"], "props": ["粮册"],
            "events": [
                {"actor": "甲", "target": "乙", "kind": "speak",
                 "line": "甲把粮册推到乙面前。", "action": "推册"},
            ],
        }],
    }
    r1 = EGS.ingest_chapter(root, 1, text="甲在县衙大堂问乙粮册的事。", events=ev1)
    assert r1["ok"] is True, r1
    assert r1["verified"] is True
    assert r1["saved_to"] == "canon/实体图谱.json"
    p = root / "canon" / "实体图谱.json"
    assert p.is_file()

    g1 = json.loads(p.read_text(encoding="utf-8"))
    by1 = {n["name"]: n for n in g1["nodes"]}
    assert "甲" in by1 and "乙" in by1 and "粮册" in by1 and "县衙大堂" in by1, by1
    for n in g1["nodes"]:
        assert n["source_chapter"] == 1
        assert n["created_at"] and n["updated_at"]
    assert all(e.get("source_chapter") == 1 and e.get("created_at") for e in g1["edges"])
    labels1 = {e["label"] for e in g1["edges"]}
    assert {"互动", "同场", "位于"} <= labels1, labels1
    old_jia = by1["甲"]
    created_jia = old_jia["created_at"]
    edge_count1 = len(g1["edges"])

    ev2 = {
        "chapter": 2,
        "scenes": [{
            "title": "廊下再问", "location": "县衙大堂，廊下",
            "present": ["甲", "乙"], "props": [],
            "events": [{"actor": "甲", "target": "乙", "kind": "speak",
                        "line": "甲又问乙。", "action": "问"}],
        }],
    }
    r2 = EGS.ingest_chapter(root, 2, text="甲又见乙。吴贴书道：门外有人。吴贴书没进来。", events=ev2)
    assert r2["ok"] is True, r2
    g2 = json.loads(p.read_text(encoding="utf-8"))
    by2 = {n["name"]: n for n in g2["nodes"]}
    # 旧节点不覆盖：最早 source_chapter / created_at 保留，只追加章号
    assert by2["甲"]["source_chapter"] == 1
    assert by2["甲"]["created_at"] == created_jia
    assert by2["甲"]["source_chapters"] == [1, 2]
    # 同场/互动/位于 不重复新增边（同 key 只合并章号）
    assert len(g2["edges"]) == edge_count1, (len(g2["edges"]), edge_count1)
    assert all(2 in e["source_chapters"] for e in g2["edges"])
    assert all(e["created_at"] and e["source_chapter"] in (1, 2) for e in g2["edges"])
    # 新章新增实体 source_chapter=2
    assert "吴贴书" in by2 and by2["吴贴书"]["source_chapter"] == 2
    assert g2["meta"]["status"] in ("就绪", "部分")
    assert g2["meta"]["ingested_chapters"] == [1, 2]
    assert set(g2["meta"]["allowed_states"]) == {"未初始化", "构建中", "部分", "就绪", "失败"}


def test_upsert_extraction_accepts_relation_extract_shape(tmp_path):
    from server.services import entity_graph_service as EGS

    root = tmp_path / "book"
    _seed_book(root)
    res = EGS.upsert_extraction(root, 1, relations=[{
        "from": "甲", "to": "乙", "label": "同僚", "symmetric": True,
        "evidence": "甲与乙同屋当差。", "chapter": 1,
    }])
    assert res["ok"] is True, res
    g = json.loads((root / "canon" / "实体图谱.json").read_text(encoding="utf-8"))
    assert {n["name"] for n in g["nodes"]} == {"甲", "乙"}
    assert len(g["edges"]) == 1
    e = g["edges"][0]
    assert e["source"] == "甲" and e["target"] == "乙"
    assert e["label"] == "同僚" and e["source_chapter"] == 1 and e["created_at"]
    # 幂等再写一次：边不翻倍
    EGS.upsert_extraction(root, 1, relations=[{
        "from": "甲", "to": "乙", "label": "同僚", "symmetric": True,
        "evidence": "甲与乙同屋当差。", "chapter": 1,
    }])
    g2 = json.loads((root / "canon" / "实体图谱.json").read_text(encoding="utf-8"))
    assert len(g2["edges"]) == 1
    assert g2["edges"][0]["source_chapters"] == [1]


def test_gate_flags_unregistered_new_entity(tmp_path):
    from server.services import entity_promotion, entity_graph_service as EGS
    from server.services import gate_service as gs

    root = tmp_path / "book"
    _seed_book(root, characters=("甲",))
    text = (
        "甲把册子推过去。\n"
        "吴贴书道：「这名字写得不对。」\n"
        "吴贴书又说：「照这样交上去要出事。」\n"
        "吴贴书把袖口往上撸了撸。\n"
    )
    scan = entity_promotion.unknown_text_candidates(root, 2, text)
    assert [c["name"] for c in scan["candidates"]] == ["吴贴书"], scan

    res = gs.run_entity_graph_check(text, root, 2)
    assert res["ok"] is True, res
    assert res["p1"] >= 1, res
    issue = next(i for i in res["result"] if i["kind"] == "实体未入库")
    assert issue["entity"] == "吴贴书" and "未入库" in issue["detail"]
    assert issue["level"] == "P1"

    # run_all 接线 + collect_issues 能分发（不依赖 AI 自觉）
    gates = gs.run_all(text, "", root, "书", baseline="", chapter=2)
    assert "entity_graph_check" in gates["results"]
    assert gates["results"]["entity_graph_check"]["p1"] >= 1
    issues = gs.collect_issues(gates)
    assert any(i["from"] == "entity_graph_check" and i["kind"] == "实体未入库"
               for i in issues), issues


def test_gate_flags_identity_and_location_conflicts(tmp_path):
    from server.services import entity_graph_service as EGS
    from server.services import gate_service as gs

    root = tmp_path / "book"
    _seed_book(root, characters=("甲",), locations=("县衙",))
    ev1 = {
        "chapter": 1,
        "scenes": [{
            "title": "东仓", "location": "东仓",
            "present": ["甲"], "props": ["糙米口袋"],
            "events": [{"actor": "甲", "target": "", "kind": "action",
                        "line": "甲看向糙米口袋。", "action": "看"}],
        }],
    }
    r1 = EGS.ingest_chapter(root, 1, text="甲在东仓看糙米口袋。", events=ev1)
    assert r1["ok"] is True, r1

    # 第2章：同一物品出现在不同地点（位置矛盾）；地点名「县衙」被当成角色（身份矛盾）
    ev2 = {
        "chapter": 2,
        "scenes": [{
            "title": "西仓", "location": "西仓",
            "present": ["县衙"], "props": ["糙米口袋"],
            "events": [{"actor": "县衙", "target": "", "kind": "action",
                        "line": "县衙门口堆着口袋。", "action": "站"}],
        }],
    }
    # 写成 scene events 文件，gate 按章读到同一份现场
    _w(root / "drafts" / "scene_第02章_events.json",
       json.dumps(ev2, ensure_ascii=False, indent=2))
    r2 = EGS.ingest_chapter(root, 2, text="县衙门口堆着糙米口袋。", events=ev2)
    assert r2["ok"] is True, r2
    g = json.loads((root / "canon" / "实体图谱.json").read_text(encoding="utf-8"))
    ctypes = {c["type"] for c in g["conflicts"] if c.get("source_chapter") == 2}
    assert {"身份矛盾", "位置矛盾"} <= ctypes, g["conflicts"]
    # 旧节点不被覆盖
    nodes = {n["name"]: n for n in g["nodes"]}
    assert nodes["县衙"]["kind"] == "地点"
    assert nodes["糙米口袋"]["location"] == "东仓"

    res = gs.run_entity_graph_check("县衙门口堆着糙米口袋。", root, 2)
    assert res["ok"] is True, res
    kinds = [i["kind"] for i in res["result"]]
    assert kinds.count("图谱关系冲突") >= 2, res["result"]
    details = " ".join(i["detail"] for i in res["result"])
    assert "身份矛盾" in details and "位置矛盾" in details, details
    assert all(i["level"] == "P1" for i in res["result"] if i["kind"] == "图谱关系冲突")


def test_graph_meta_five_state_transitions(tmp_path):
    from server.services import entity_graph_service as EGS

    root = tmp_path / "book"
    init = EGS.init_graph(root)
    assert init["ok"] is True and init["meta"]["status"] == "未初始化"
    assert list(EGS.GRAPH_STATE_LABELS) == ["未初始化", "构建中", "部分", "就绪", "失败"]
    for st in ("构建中", "部分", "就绪", "失败"):
        r = EGS.set_graph_status(root, st, error="boom" if st == "失败" else "")
        assert r["ok"] is True, r
        g = json.loads((root / "canon" / "实体图谱.json").read_text(encoding="utf-8"))
        assert g["meta"]["status"] == st
        assert g["meta"]["state"] == EGS.STATE_CODES[st]
        assert g["meta"]["allowed_states"] == list(EGS.GRAPH_STATE_LABELS)
        if st == "失败":
            assert g["meta"]["last_error"] == "boom"
    bad = EGS.set_graph_status(root, "乱写状态")
    assert bad["ok"] is False and "状态" in bad["error"]


def _book_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    return Path((d.get("book") or d)["content_root"])


def _seed_pending(root: Path, items: list[dict]) -> None:
    _w(root / "canon" / "待确认实体.json", json.dumps({
        "version": 1, "updated_at": "", "items": items,
    }, ensure_ascii=False, indent=2))


def test_promote_api_global_id_writes_card_with_backup_and_readback(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    old_locs = {"locations": [{"name": "县前街", "type": "街", "description": "旧卡"}]}
    _w(root / "canon" / "locations.json", json.dumps(old_locs, ensure_ascii=False, indent=2))
    _seed_pending(root, [{
        "kind": "地点", "name": "县前街中段陈七茶摊",
        "seen_in": [2, 3], "evidence_quotes": ["陈七把茶摊挪到县前街中段。"],
        "possible_match": "县前街", "status": "待确认", "confidence": "medium",
    }])

    listed = client.get(f"/api/books/{bid}/entities/pending", headers=auth)
    assert listed.status_code == 200, listed.text
    item = listed.json()["items"][0]
    assert item["id"] == "地点:县前街中段陈七茶摊"

    eid = quote(item["id"], safe="")
    r = client.post(f"/api/entities/{eid}/promote", json={"as_name": ""}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["saved_to"] == "canon/locations.json", d
    assert d["name"] == "县前街中段陈七茶摊" and d["kind"] == "地点"
    assert len(d["backups"]) == 2, d["backups"]
    for b in d["backups"]:
        bp = root / b["path"]
        assert bp.is_file(), b
        assert bp.stat().st_size == b["bytes"]

    # T3：正式卡读回含新旧两条；待确认条目标已提升；备份保留旧内容
    locs = json.loads((root / "canon" / "locations.json").read_text(encoding="utf-8"))["locations"]
    assert [x["name"] for x in locs] == ["县前街", "县前街中段陈七茶摊"], locs
    card = locs[1]
    assert card["source"]["promoted_from"] == "canon/待确认实体.json"
    assert card["source"]["seen_in"] == [2, 3]
    pend = json.loads((root / "canon" / "待确认实体.json").read_text(encoding="utf-8"))
    row = pend["items"][0]
    assert row["status"] == "已提升" and row["promoted_to"].endswith("::县前街中段陈七茶摊")
    loc_backup = next(b for b in d["backups"] if b["target"] == "canon/locations.json")
    assert json.loads((root / loc_backup["path"]).read_text(encoding="utf-8")) == old_locs

    # 重复提升拒绝
    again = client.post(f"/api/entities/{eid}/promote", json={}, headers=auth)
    assert again.status_code == 400, again.text

    # 未登录 401；只读图谱端点可用
    anon = client.post(f"/api/entities/{eid}/promote", json={})
    assert anon.status_code in (401, 403), anon.text
    g = client.get(f"/api/books/{bid}/entity-graph", headers=auth)
    assert g.status_code == 200, g.text
    assert g.json()["ok"] is True and g.json()["meta"]["status"] == "未初始化"


def test_promote_api_book_scoped_route_and_ownership(client, auth, book):
    import os

    bid = book["id"]
    root = _book_root(client, auth, bid)
    _seed_pending(root, [{
        "kind": "角色", "name": "吴贴书", "seen_in": [2],
        "evidence_quotes": ["吴贴书道：「压名下。」"],
        "possible_match": "", "status": "待确认", "confidence": "low",
    }])
    r = client.post(f"/api/books/{bid}/entities/{quote('角色:吴贴书', safe='')}/promote",
                    json={"as_name": "吴贴书"}, headers=auth)
    assert r.status_code == 200, r.text
    chars = json.loads((root / "canon" / "characters.json").read_text(encoding="utf-8"))["characters"]
    assert [c["name"] for c in chars] == ["吴贴书"]
    # 待确认文件是既有文件，必有备份；新角色文件原本不存在，无卡备份
    assert any(b["target"] == "canon/待确认实体.json" for b in r.json()["backups"])

    # 别人用户调全局 promote 找不到（404），不能越权
    uname = "eg" + os.urandom(3).hex()
    reg = client.post("/api/auth/register",
                      json={"username": uname, "password": "Ent#2026xxx", "display_name": "e"})
    assert reg.status_code == 200, reg.text
    other = {"Authorization": "Bearer " + reg.json()["access_token"]}
    denied = client.post(f"/api/entities/{quote('角色:吴贴书', safe='')}/promote",
                         json={}, headers=other)
    assert denied.status_code == 404, denied.text


def test_adopt_triggers_entity_graph_ingest(client, auth, book):
    bid = book["id"]
    root = _book_root(client, auth, bid)
    _w(root / "chapters" / "第01章.md", "第1章正文。周砚推开门。")
    _w(root / "canon" / "characters.json", json.dumps({
        "characters": [{"id": "周砚", "name": "周砚", "role": "", "description": "", "voice": ""}],
    }, ensure_ascii=False, indent=2))
    text = (
        "第2章正文。周砚把纸推过去。\n"
        "吴贴书道：「这名字写得不对，贴书两个字要压在名下。」\n"
        "周砚没抬头，笔尖在纸上顿了半拍。\n"
        "吴贴书又说：「照这样交上去要出事。」\n"
        "吴贴书把袖口往上撸了撸，露出半截发青的手腕。\n"
    )
    draft = root / "drafts" / "ch02_graph_20261220.json"
    _w(draft, json.dumps({
        "chapter": 2, "text": text, "created_at": "2026-12-20T00:00:00",
        "check": {"pass": True, "p1_count": 0, "p2_count": 0},
    }, ensure_ascii=False))
    r = client.post(f"/api/books/{bid}/drafts/ch02_graph_20261220.json/adopt", headers=auth)
    assert r.status_code == 200, r.text

    gp = root / "canon" / "实体图谱.json"
    assert gp.is_file(), "采纳定稿后必须增量落实体图谱"
    g = json.loads(gp.read_text(encoding="utf-8"))
    by = {n["name"]: n for n in g["nodes"]}
    assert "周砚" in by and "吴贴书" in by, by
    assert by["周砚"]["source_chapter"] == 2
    assert by["吴贴书"]["source_chapter"] == 2
    assert by["吴贴书"]["status"] == "pending", "新角色只进 pending 节点，不自动建正式卡"
    assert g["meta"]["ingested_chapters"] == [2]
    assert g["meta"]["status"] in ("部分", "就绪")