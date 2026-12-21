# -*- coding: utf-8 -*-
"""阶段Y 单测：Y1 精修端点接线 / Y2 口癖告警优先喂给 / Y3 三类跨段语义机检。"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DRAFT = "钟守仁把抹布往柜上一搭。\n\n“老板您先坐稳。”\n\n周魁把借条摊在玻璃上。"
REVIEW1_RAW = (
    "【自审清单】\n1. 复述：「把抹布往柜上一搭」与下文动作重复。\n\n【正文】\n"
    "钟守仁把抹布按下。\n\n“老板，价目先报：三针表十五。”\n\n当夜座钟敲了一下——一账只敲一夜。"
)
REVIEW2_RAW = (
    "【自审清单】\n1. 通用口语贴片：「好家伙」删掉。\n\n【正文】\n"
    "钟守仁把抹布按下。\n\n“老板，三针表十五，您记着。”\n\n当夜座钟敲了一下——一账只敲一夜。他攥紧字条。"
)


def _make_book(client, auth, name: str):
    r = client.post("/api/books", json={"name": name, "genre": "悬疑"}, headers=auth)
    assert r.status_code == 200, r.text
    b = r.json()
    book = b.get("book") or b
    return book["id"], Path(book["content_root"])


def _add_chapter(client, auth, bid: str, number: int, text: str):
    r = client.post(f"/api/books/{bid}/chapters", json={"number": number, "title": f"第{number}章", "text": text},
                    headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================ Y1

def test_y1_router_mounted_without_touching_default_chain():
    from server.routers import self_refine

    paths = [getattr(r, "path", "") for r in self_refine.router.routes]
    assert "/{book_id}/chapters/{number}/self-refine" in paths
    # 默认生成链路文件不出现精修端点/关键字（阶段AJ：production_generation_core 仅许接 chapter_unify 统稿）
    for rel in ("backend/server/routers/production.py", "backend/server/routers/chapters.py",
                "backend/server/services/book_bootstrap_service.py",
                "backend/server/services/scene_sim_service.py"):
        src = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        assert "self-refine" not in src and "self_refine" not in src, rel
    core = (ROOT / "backend/server/routers/production_generation_core.py").read_text(encoding="utf-8", errors="ignore")
    assert "self-refine" not in core and "chapter_self_review" not in core
    assert "self_refine_service.refine_chapter(" in core and "UNIFY_PROMPT_ID" in core


def test_y1_endpoint_refines_in_memory_never_writes(client, auth, monkeypatch):
    from server.services import gate_service, llm_service

    bid, root = _make_book(client, auth, "Y1精修端点")
    _add_chapter(client, auth, bid, 1, DRAFT)
    disk = root / "chapters" / "第01章.md"
    before_bytes = disk.read_bytes()

    # 机检打桩：只返回一条可预测的 P2，避免依赖真实 gate
    monkeypatch.setattr(
        gate_service, "run_all",
        lambda **kw: {"ok": True, "results": {"stub": {"ok": True, "result": [
            {"level": "P2", "kind": "测试·占位告警", "detail": f"字符数={len(kw.get('text') or '')}"}]}}},
    )
    monkeypatch.setattr(gate_service, "apply_word_window", lambda r, text: r)

    calls = []
    outs = [REVIEW1_RAW, REVIEW2_RAW]

    def fake_chat(role, messages, **kw):
        calls.append({"role": role, "messages": [dict(m) for m in messages], "kw": kw})
        return {"ok": True, "text": outs.pop(0), "model": "fake-model", "tier_used": "fake"}

    monkeypatch.setattr(llm_service, "_chat", fake_chat)

    r = client.post(f"/api/books/{bid}/chapters/1/self-refine", json={"rounds": 2}, headers=auth)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["ok"] is True and res["written_to_disk"] is False
    assert res["final_text"].startswith("钟守仁把抹布按下。")
    assert "他攥紧字条" in res["final_text"]
    # 已有草稿 → provided_draft + 自审重写 + issues 修 = 3 稿；2 次模型调用
    assert [d["stage"] for d in res["drafts"]] == ["provided_draft", "self_review", "issues_fix"]
    assert len(calls) == 2
    # 第 1 次调用（自审重写）：user 初写 → assistant = 磁盘草稿 → user 自审指令（v2 含口语贴片条）
    m1 = calls[0]["messages"]
    assert [x["role"] for x in m1] == ["user", "assistant", "user"]
    assert m1[1] == {"role": "assistant", "content": DRAFT}
    assert "【自审清单】" in m1[2]["content"] and "整章重写" in m1[2]["content"]
    assert "通用口语贴片" in m1[2]["content"]
    # 第 2 次调用（issues 修）：上一轮 assistant = 自审重写的**真实原始输出**（含【自审清单】），
    # 最后一条 user 是喂进去的机检 issues（对第 1 轮重写稿现算）
    m2 = calls[1]["messages"]
    assert [x["role"] for x in m2] == ["user", "assistant", "user", "assistant", "user"]
    assert m2[3] == {"role": "assistant", "content": REVIEW1_RAW}
    assert "测试·占位告警" in m2[4]["content"]
    assert "钟守仁把抹布按下。" in m2[4]["content"]  # issues 修的 draft = 第 1 轮重写后的正文
    assert res["messages_trace"] and res["messages_trace"][0]["messages"][1]["content"] == DRAFT
    c_self = next(c for c in res["calls"] if c.get("stage") == "self_review")
    c_fix = next(c for c in res["calls"] if c.get("stage") == "issues_fix")
    assert c_self["assistant_echo_equals_prev"] is True and c_fix["assistant_echo_equals_prev"] is True
    assert c_self["assistant_sha256"] != c_fix["assistant_sha256"]
    # 机检前后对比：before 是原文，after 是终稿
    assert res["gate_compare"]["before"]["available"] is True
    assert res["gate_compare"]["after"]["available"] is True
    assert res["gate_compare"]["after"]["chars"] > 0
    # 不写盘：磁盘章节文件字节不变，正文仍是原稿
    assert disk.read_bytes() == before_bytes
    got = client.get(f"/api/books/{bid}/chapters/1", headers=auth).json()
    assert got.get("text") == DRAFT


def test_y1_endpoint_request_text_override_and_sealed_409(client, auth, monkeypatch):
    from server.services import gate_service, llm_service

    bid, root = _make_book(client, auth, "Y1状态码")
    # 章节不存在 → 404
    r = client.post(f"/api/books/{bid}/chapters/9/self-refine", json={"rounds": 1}, headers=auth)
    assert r.status_code == 404, r.text

    _add_chapter(client, auth, bid, 1, DRAFT)
    monkeypatch.setattr(gate_service, "run_all", lambda **kw: {"ok": True, "results": {}})
    monkeypatch.setattr(gate_service, "apply_word_window", lambda r, text: r)
    monkeypatch.setattr(llm_service, "_chat",
                        lambda role, messages, **kw: {"ok": True, "text": REVIEW1_RAW, "model": "m"})

    # 用请求体 text 覆盖磁盘草稿（编辑区未保存内容）
    r = client.post(f"/api/books/{bid}/chapters/1/self-refine",
                    json={"rounds": 1, "text": "编辑区里的新稿子。"}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "request"
    assert [d["stage"] for d in body["drafts"]] == ["provided_draft", "self_review"]
    assert body["drafts"][0]["chars"] == len("编辑区里的新稿子。")

    # 模型在自审轮失败 → 200 + partial_error，保留上一稿（人决定，不丢稿）
    monkeypatch.setattr(llm_service, "_chat", lambda role, messages, **kw: {"ok": False, "error": "boom"})
    r = client.post(f"/api/books/{bid}/chapters/1/self-refine", json={"rounds": 1}, headers=auth)
    assert r.status_code == 200, r.text
    bad = r.json()
    assert "boom" in bad["partial_error"] and bad["final_text"] == DRAFT
    assert bad["written_to_disk"] is False
    # 已封版 → 409
    from sqlalchemy import update

    from lib.db import get_session_factory
    from lib.models import Chapter

    async def _seal():
        factory = get_session_factory()
        async with factory() as s:
            await s.execute(update(Chapter).where(Chapter.book_id == bid, Chapter.number == 1).values(status="sealed"))
            await s.commit()

    asyncio.run(_seal())
    r = client.post(f"/api/books/{bid}/chapters/1/self-refine", json={"rounds": 1}, headers=auth)
    assert r.status_code == 409, r.text


def test_y1_sealed_chapter_rejected(client, auth):
    from sqlalchemy import select, update

    from lib.db import get_session_factory
    from lib.models import Chapter

    bid, _ = _make_book(client, auth, "Y1封版")
    _add_chapter(client, auth, bid, 1, DRAFT)

    async def _seal():
        factory = get_session_factory()
        async with factory() as s:
            await s.execute(update(Chapter).where(Chapter.book_id == bid, Chapter.number == 1).values(status="sealed"))
            await s.commit()
            row = (await s.execute(select(Chapter).where(Chapter.book_id == bid, Chapter.number == 1))).scalar_one()
            return row.status

    assert asyncio.run(_seal()) == "sealed"
    r = client.post(f"/api/books/{bid}/chapters/1/self-refine", json={"rounds": 2}, headers=auth)
    assert r.status_code == 409, r.text


# ================================================================ Y2

def test_y2_format_issues_keeps_cliche_alert_in_top24():
    from server.services.self_refine_service import format_issues

    # 30 条 P2 在前，口癖告警排最后（W 实测 35 条 issues → 截 24 条把口癖丢了）
    issues = [{"level": "P2", "kind": f"其它·P2-{i}", "detail": "x" * 5} for i in range(30)]
    issues.append({"level": "P2", "kind": "生机感·口癖贴片过密",
                   "detail": "口癖贴片 1 处 / 0.4 每千字，超过上限 0.3（命中：好家伙×1）"})
    issues.insert(0, {"level": "P1", "kind": "节拍未落地·voice（活气槽，必写）", "detail": "第2场第5条"})
    txt = format_issues(issues)
    lines = [ln for ln in txt.splitlines() if ln.strip()]
    assert len(lines) == 24
    assert lines[0].startswith("1. [P1]")
    assert "生机感·口癖贴片过密" in txt and "好家伙×1" in txt
    idx = next(i for i, ln in enumerate(lines) if "口癖贴片过密" in ln)
    assert idx <= 2  # 排在 P1 之后、其余 P2 之前


# ================================================================ Y3

def test_y3_prop_state_flags_hidden_then_held():
    from server.services.semantic_consistency import check_prop_state

    text = (
        "钟守仁把字条对折又对折，掀起柜底那块松动的木板。灰布底下塞进纸条，压平。\n\n"
        "他直起腰，没去掀那块木板。\n\n"
        "柜台上的守账人还没走，一只手仍按着字条，反手把纸角往外抽了半寸。"
    )
    out = check_prop_state(text)
    assert len(out) == 1
    assert out[0]["level"] == "P2" and out[0]["kind"] == "语义·道具跨段状态矛盾"
    assert "纸条" in out[0]["detail"] and "仍按着字条" in out[0]["detail"]

    # 中间有取回动作 → 不算矛盾
    text2 = (
        "灰布底下塞进纸条，压平。\n\n"
        "他从木板底下取出字条，抖了抖灰。\n\n"
        "一只手仍按着字条。"
    )
    assert check_prop_state(text2) == []

    # 超出窗口段数 → 不报（保守）
    text3 = "灰布底下塞进纸条，压平。\n\n" + "\n\n".join(["无事的段落。"] * 8) + "\n\n一只手仍按着字条。"
    assert check_prop_state(text3, window=6) == []


def test_y3_character_identity_flags_unearned_kin():
    from server.services.semantic_consistency import check_character_identity

    text = "守账人问得慢：“钟敲姐名，这买卖算你的，还是算我的？”\n\n钟守仁笑了一声：“算规矩的。”"
    out = check_character_identity(text)
    assert len(out) == 1 and out[0]["kind"] == "语义·人物身份凭空获知"
    assert "姐名" in out[0]["detail"]

    # 全文有获知动词 → 不告警
    text2 = "周魁早打听过钟守仁的底细。\n\n" + text
    assert check_character_identity(text2) == []

    # "你妈的" 骂人口头语不算
    assert check_character_identity("他骂道：“你妈的，滚。”") == []
    # 你姐 这类第二人称亲属称呼：无获知动词时告警，有则放行
    assert len(check_character_identity("那人笑：“你姐欠的钱，你来还。”")) == 1
    assert check_character_identity("街坊都知道他姐的事。他听人说：“你姐欠的钱，你来还。”") == []


def test_y3_era_consistency_anchor_and_mixing(tmp_path):
    from server.services.semantic_consistency import (
        _era_detail, check_era_consistency, era_anchor_eras,
    )

    book_dir = tmp_path / "book"
    (book_dir / "canon").mkdir(parents=True)
    (book_dir / "canon" / "口径表.md").write_text(
        "| 时间锚 | 书内纪年是宁和十一年九月初九，不写现代纪年 |\n", encoding="utf-8")
    assert era_anchor_eras(book_dir) == {"宁和"}

    mixed = "宁和十一年九月初九。\n\n柜台尽头那口停摆的民国座钟还蒙着薄灰。"
    out = check_era_consistency(mixed, book_dir)
    assert len(out) == 1 and out[0]["kind"] == "语义·纪年混用"
    assert "宁和" in out[0]["detail"] and "民国" in out[0]["detail"]
    # 只有真实纪年、没有书内架空纪年 → 不报
    assert check_era_consistency("那口停摆的民国座钟。", book_dir) == []
    # 取不到书内纪年锚 → unavailable（返回空，不猜）
    empty = tmp_path / "empty"
    empty.mkdir()
    assert check_era_consistency(mixed, empty) == []
    assert _era_detail(mixed, empty)["available"] is False
    assert _era_detail(mixed, None)["available"] is False
    assert _era_detail(mixed, book_dir)["fictional_in_text"] == ["宁和"]


def test_y3_gate_run_all_wires_semantic_checks_as_p2(tmp_path):
    from server.services import gate_service

    book_dir = tmp_path / "book"
    (book_dir / "canon").mkdir(parents=True)
    (book_dir / "canon" / "口径表.md").write_text(
        "| 时间锚 | 书内纪年是宁和十一年九月初九，不写现代纪年 |\n", encoding="utf-8")
    text = (
        "宁和十一年九月初九，巳时。\n\n"
        "灰布底下塞进纸条，压平，上头摞几块坏表芯。\n\n"
        "柜台尽头那口停摆的民国座钟还蒙着薄灰。\n\n"
        "他直起腰。\n\n"
        "守账人一只手仍按着字条，问得慢：“钟敲姐名，这买卖算你的，还是算我的？”"
    )
    r = gate_service.run_all(text=text, task="", book_dir=book_dir, book_slug="sem-test", chapter=1)
    sc = r["results"].get("semantic_consistency")
    assert sc and sc.get("ok") is True
    assert r["checks"].get("semantic_consistency") == "ok"
    assert sc["counts"] == {"prop_state": 1, "character_identity": 1, "era_consistency": 1}
    kinds = [i["kind"] for i in gate_service.collect_issues(r)]
    for k in ("语义·道具跨段状态矛盾", "语义·人物身份凭空获知", "语义·纪年混用"):
        assert k in kinds, (k, kinds)
    # 一律 P2（不阻断）：语义项里没有 P0/P1
    assert sc["p0"] == 0 and sc["p1"] == 0 and sc["p2"] == 3