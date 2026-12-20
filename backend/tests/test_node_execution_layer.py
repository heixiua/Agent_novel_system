"""阶段H：节点执行层数据层测试（模板 / node_run 6态 / 下游复核 / 动作API / agent步骤API）。

注意：模块级不 import lib.* / server.*，只在测试函数内 import（AGENTS.md 测试规矩）。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def _mk_task(client, auth, book_id: str, kind: str = "book_bootstrap") -> str:
    r = client.post("/api/tasks", json={"kind": kind, "book_id": book_id, "payload": {}},
                    headers=auth)
    assert r.status_code == 200, r.text
    return r.json()["task"]["id"]


def test_workflow_template_is_data_and_matches_node_contract():
    from server.services import node_contract as nc

    p = ROOT / "engine" / "workflows" / "book_bootstrap.json"
    assert p.is_file()
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw["id"] == "book_bootstrap" and raw["version"] == 1
    ids = [n["id"] for n in raw["nodes"]]
    assert ids == ["core", "world", "storyline", "storyline:review", "suspense",
                   "foreshadow", "card", "card:review", "draft", "commit"]
    for item in raw["nodes"]:
        for key in ("id", "kind", "agent", "requires", "produces", "can_write",
                    "exits", "task", "pause"):
            assert key in item, f"模板节点缺字段 {key}: {item.get('id')}"
        assert isinstance(item["exits"], list) and item["exits"]

    wf = nc.load_workflow("book_bootstrap")
    assert wf.id == "book_bootstrap" and wf.entry == "core" and wf.end == "commit"
    assert [n.name for n in nc.BOOTSTRAP_NODES] == [
        "core", "world", "storyline", "suspense", "foreshadow", "card", "draft", "commit"]
    assert wf.node("core").agent == "设定师"
    assert wf.node("storyline:review").is_review is True
    assert wf.exit_target("storyline:review", "修改") == "storyline"
    assert wf.exit_target("storyline:review", "通过") == "suspense"
    assert wf.exit_target("card:review", "修改") == "draft"
    assert wf.next_node("core") == "world"
    assert wf.node("commit").pause is False
    # WRITE_SCOPES 从模板数据派生（不是第二份手写常量）
    assert nc.WRITE_SCOPES["core"] == tuple(wf.node("core").can_write)
    assert nc.WRITE_SCOPES["draft"] == ("drafts/",)
    assert "core" in nc.WRITE_SCOPES


def test_downstream_review_is_deterministic_by_dependencies():
    from server.services import node_contract as nc

    rep = nc.review_after_change("core")
    assert rep["changed"] == "core"
    assert rep["affected"] == [
        "world", "storyline", "storyline:review", "suspense",
        "foreshadow", "card", "card:review", "draft", "commit"]
    assert rep["affected_main"] == [
        "world", "storyline", "suspense", "foreshadow", "card", "draft", "commit"]
    assert rep["review_nodes"] == ["storyline:review", "card:review"]
    assert "world" in rep["reasons"] and "core" in rep["reasons"]["world"]

    # 改支线节点只影响其后续，不影响上游
    rep2 = nc.review_after_change("storyline")
    assert rep2["affected"][:1] == ["storyline:review"]
    assert "world" not in rep2["affected"] and "core" not in rep2["affected"]
    assert nc.downstream_nodes("commit") == []
    assert nc.downstream_nodes("不存在") == []
    # 纯静态依赖（不靠出口连边）：world produces 口径表 -> 无节点 requires 他；用 core->world requires 验证
    adj = nc.build_dependency_graph()
    assert "world" in adj["core"]  # core produces book.json，world requires book.json


def test_node_run_six_states_and_transition_table():
    from server.services import node_contract as nc

    assert nc.NODE_STATUSES == ("todo", "before", "running", "waiting", "done", "skipped")
    assert nc.NODE_STATUS_LABELS["todo"] == "待开始"
    assert nc.NODE_STATUS_LABELS["before"] == "本次不执行"
    assert nc.NODE_STATUS_LABELS["running"] == "进行中"
    assert nc.NODE_STATUS_LABELS["waiting"] == "等待你处理"
    assert nc.NODE_STATUS_LABELS["done"] == "已完成"
    assert nc.NODE_STATUS_LABELS["skipped"] == "已结束"
    assert nc.can_transition_status("todo", "before") is True
    assert nc.can_transition_status("done", "running") is False
    assert nc.can_transition_status("todo", "乱写") is False

    # 真建一条 node_run，从 todo 依次走完 6 态并落盘（独立临时内存库，不碰 app 引擎）
    async def _walk():
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from lib.db import Base
        from lib import models  # noqa: F401 注册 NodeRun/Task
        from lib.models import NodeRun, Task
        from server.services import node_runner as nr

        eng = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(eng, expire_on_commit=False)
        async with factory() as s:
            t = Task(id="task-six", kind="book_bootstrap", book_id="b1", payload="{}")
            s.add(t)
            await s.commit()
            latest = await nr.ensure_task_nodes(s, t.id, book_id=t.book_id)
            row = latest["core"]
            assert row.status == "todo"
            seen = ["todo"]
            for st in ("before", "running", "waiting", "done", "skipped"):
                row = await nr.transition_node_status(
                    s, t.id, "core", st, reason=st, summary=f"s-{st}")
                assert row.status == st
                seen.append(st)
            await s.commit()
            rows = (await s.execute(
                __import__("sqlalchemy").select(NodeRun).where(NodeRun.task_id == t.id)
            )).scalars().all()
            core = next(r for r in rows if r.node_id == "core")
            fields = {c.name for c in NodeRun.__table__.columns}
            return seen, core, fields, len(rows)

        await eng.dispose()

    seen, core, fields, total = asyncio.run(_walk())
    assert seen == ["todo", "before", "running", "waiting", "done", "skipped"]
    assert core.status == "skipped" and core.attempt == 1
    assert core.session_id  # 独立 session_id 落库
    assert {"node_id", "kind", "agent", "status", "attempt", "reason", "exit",
            "session_id", "summary", "produces", "task_id"} <= fields
    assert total == 10  # 模板 10 个节点都有运行态行


def test_agent_step_api_returns_task_contract_handoff_and_independent_session(client, auth, book):
    bid = book["id"]
    tid = _mk_task(client, auth, bid)

    core_step = client.get(f"/api/tasks/{tid}/nodes/core/step", headers=auth)
    assert core_step.status_code == 200, core_step.text
    c0 = core_step.json()
    assert c0["ok"] is True
    assert c0["task"]["id"] == tid
    assert c0["node_id"] == "core" and c0["workflow"]["id"] == "book_bootstrap"
    assert c0["task_text"] and "核心卡" in c0["task_text"]
    assert c0["contract"]["can_write"] and "canon/characters.json" in c0["contract"]["can_write"]
    assert c0["contract"]["produces"] and c0["session"]["independent"] is True
    core_sid = c0["session"]["id"]
    assert core_sid

    # 完成 core 带交接摘要 -> world 的步骤应拿到本节点 task + 契约 + 交接摘要 + 不同 session
    fin = client.post(f"/api/tasks/{tid}/nodes/core/finish", headers=auth, json={
        "summary": "核心卡完成：书名《三斗恤粮》，主角周砚",
        "produces": ["outlines/00_元数据/book.json", "canon/characters.json"],
    })
    assert fin.status_code == 200, fin.text
    fd = fin.json()
    assert fd["action"] == "finish" and fd["exit"] == "完成"
    assert fd["next_node"] == "world" and fd["node_run"]["status"] == "done"
    assert fd["node_run"]["produces"] == ["canon/characters.json", "outlines/00_元数据/book.json"]

    w = client.get(f"/api/tasks/{tid}/nodes/world/step", headers=auth)
    assert w.status_code == 200, w.text
    d = w.json()
    assert d["node_id"] == "world"
    assert d["task_text"] and "世界观" in d["task_text"]
    assert d["node"]["agent"] == "设定师"
    assert "outlines/00_元数据/book.json" in d["contract"]["requires"]
    assert "outlines/01_大纲与规划/世界观图谱.json" not in d["contract"]["can_write"]
    assert "canon/世界观图谱.json" in d["contract"]["can_write"]
    assert d["handoff"]["from_node"] == "core"
    assert d["handoff"]["from_agent"] == "设定师"
    assert d["handoff"]["exit"] == "完成"
    assert "核心卡完成" in d["handoff"]["summary"]
    assert d["handoff_summary"] == "核心卡完成：书名《三斗恤粮》，主角周砚"
    assert d["session"]["independent"] is True and d["session"]["id"] != core_sid
    assert d["session"]["node_id"] == "world" and d["session"]["task_id"] == tid
    # 再次 GET 同一节点：session 稳定（一个节点一个独立 session）
    d2 = client.get(f"/api/tasks/{tid}/nodes/world/step", headers=auth).json()
    assert d2["session"]["id"] == d["session"]["id"]

    # 节点不存在 404；未登录 401
    assert client.get(f"/api/tasks/{tid}/nodes/nope/step", headers=auth).status_code == 404
    assert client.get(f"/api/tasks/{tid}/nodes/core/step").status_code in (401, 403)


def test_node_actions_revise_restart_switch_finish(client, auth, book):
    bid = book["id"]
    tid = _mk_task(client, auth, bid)

    # 先让几个节点处于已完成状态，便于看下游作废
    for nid in ("core", "world", "draft"):
        r = client.post(f"/api/tasks/{tid}/nodes/{nid}/finish", headers=auth,
                        json={"summary": f"{nid} done"})
        assert r.status_code == 200, r.text
    assert client.get(f"/api/tasks/{tid}/nodes/draft/step", headers=auth).json()["node"]["status"] == "done"

    # revise：attempt+1、reason=revise、状态回 todo，并报出受影响下游
    rev = client.post(f"/api/tasks/{tid}/nodes/core/revise", headers=auth,
                      json={"note": "把主角动机改狠一点"})
    assert rev.status_code == 200, rev.text
    rv = rev.json()
    assert rv["action"] == "revise" and rv["reason"] == "revise"
    assert rv["attempt"] == 2 and rv["node_run"]["status"] == "todo"
    assert rv["node_run"]["exit"] == ""
    assert "world" in rv["affected_downstream"] and "commit" in rv["affected_downstream"]
    assert rv["note"] == "把主角动机改狠一点"

    # restart：从 world 重来——world attempt+1，下游已完成的 draft 作废 skipped
    rst = client.post(f"/api/tasks/{tid}/nodes/world/restart", headers=auth, json={})
    assert rst.status_code == 200, rst.text
    rd = rst.json()
    assert rd["action"] == "restart" and rd["reason"] == "restart"
    assert rd["node_run"]["status"] == "todo" and rd["node_run"]["attempt"] == 2
    assert "draft" in rd["affected_downstream"]
    assert "draft" in rd["reset_nodes"]
    nodes = {n["node_id"]: n for n in client.get(f"/api/tasks/{tid}/nodes", headers=auth).json()["nodes"]}
    assert nodes["draft"]["status"] == "skipped" and nodes["draft"]["reason"] == "restart"

    # switch：切换出口；非法出口 400
    sw = client.post(f"/api/tasks/{tid}/nodes/storyline:review/switch", headers=auth,
                     json={"exit": "修改"})
    assert sw.status_code == 200, sw.text
    sd = sw.json()
    assert sd["action"] == "switch" and sd["exit"] == "修改"
    assert sd["next_node"] == "storyline" and sd["node_run"]["status"] == "done"
    bad = client.post(f"/api/tasks/{tid}/nodes/storyline:review/switch", headers=auth,
                      json={"exit": "不存在的出口"})
    assert bad.status_code == 400, bad.text
    no_exit = client.post(f"/api/tasks/{tid}/nodes/storyline:review/switch", headers=auth, json={})
    assert no_exit.status_code == 400, no_exit.text

    # finish：完成 commit 节点（默认第一个出口 完成，下一节点为空 = 工作流结束）
    fin = client.post(f"/api/tasks/{tid}/nodes/commit/finish", headers=auth, json={
        "summary": "第1章已采纳", "produces": ["chapters/第01章.md"]})
    assert fin.status_code == 200, fin.text
    fd = fin.json()
    assert fd["exit"] == "完成" and fd["workflow_finished"] is True
    assert fd["next_node"] == "" and fd["node_run"]["status"] == "done"

    # 结束工作流：剩余未完成节点标 skipped（不覆盖已完成节点）
    end = client.post(f"/api/tasks/{tid}/finish", headers=auth)
    assert end.status_code == 200, end.text
    ed = end.json()
    assert ed["action"] == "finish_workflow"
    by = {n["node_id"]: n for n in ed["nodes"]}
    assert by["commit"]["status"] == "done"
    assert by["suspense"]["status"] == "skipped" and by["suspense"]["reason"] == "stopped"


def test_node_runner_persist_and_auth_isolation(client, auth, book):
    import os
    from server.services import node_runner as nr
    from server.services import node_contract as nc

    bid = book["id"]
    tid = _mk_task(client, auth, bid)

    # 模拟 run() 产生的节点链结果 -> 落 node_runs（bootstrap 末尾走同一函数）
    runner = nr.NodeRunner(
        book_id=bid, hooks=type("H", (), {"checkpoint": lambda self, d: None, "task_id": tid})(),
        qc_model="m", chat=lambda *a, **k: {"ok": True, "text": "{}"},
        get_prompt=lambda *a, **k: type("P", (), {"render": lambda self, **kw: ""})(),
    )

    async def _go():
        from lib.db import get_session_factory
        async with get_session_factory()() as s:
            runner.record("core", True, ["canon/characters.json"], summary="核心卡好了")
            runner.record("world", True, ["canon/口径表.md"], summary="世界观好了")
            await runner.persist(s)
            await s.commit()

    asyncio.run(_go())
    nodes = {n["node_id"]: n for n in client.get(f"/api/tasks/{tid}/nodes", headers=auth).json()["nodes"]}
    assert nodes["core"]["status"] == "done" and nodes["core"]["attempt"] == 1
    assert nodes["core"]["kind"] == "agent" and nodes["core"]["agent"] == "设定师"
    assert nodes["core"]["summary"] == "核心卡好了"
    assert nodes["core"]["session_id"] and nodes["core"]["session_id"] != nodes["world"]["session_id"]
    assert nodes["world"]["status"] == "done" and nodes["world"]["produces"] == ["canon/口径表.md"]
    assert nodes["suspense"]["status"] == "todo"

    # 跨用户隔离：别人的任务读不到
    uname = "nh" + os.urandom(3).hex()
    reg = client.post("/api/auth/register",
                      json={"username": uname, "password": "Ent#2026xxx", "display_name": "n"})
    assert reg.status_code == 200, reg.text
    other = {"Authorization": "Bearer " + reg.json()["access_token"]}
    assert client.get(f"/api/tasks/{tid}/nodes/core/step", headers=other).status_code == 404
    assert client.post(f"/api/tasks/{tid}/nodes/core/revise", headers=other, json={}).status_code == 404