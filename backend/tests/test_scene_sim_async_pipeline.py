"""场景模拟（MiroFish 式）在异步生成链里的回归。

2026-12-13 实测：scene_sim 会回写本章档案，canon 必变；旧代码在
`_canon_changed` 分支里写 `ckpt[...]`，而 ckpt 只存在于同步路由，
于是每次场景模拟都在「合成正文完成 → 准备质检」时 NameError 失败。
本文件钉住两件事：

1. canon 在生成期间被改动（场景模拟的正常行为）时，异步任务要正常完成并落草稿；
2. 叙述者压缩要能多轮压到 2200–2800，且不许拿对白换字数。

注意：模块级不 import lib.*/server.*，只在函数/fixture 内 import。
"""
import json
import time
from pathlib import Path

import pytest

HAN = "账"


@pytest.fixture(autouse=True)
def _fake_model_ready(monkeypatch):
    from server.services import llm_service as L

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    monkeypatch.setattr(L, "generation_readiness", _ready)


def _body(n: int) -> str:
    para = HAN * 50 + "。\n"
    return (para * (n // 51 + 1))[:n]


def _text(n: int) -> str:
    return _body(n)


def test_scene_sim_with_canon_change_finishes(client, auth, book, monkeypatch):
    """场景模拟回写 canon → 仍要成功，不许在 canon_guard 上崩。"""
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import scene_sim_service as S
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "第一章", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    root = Path((info.get("book") or info)["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    seen = {}

    def _fake_scene(ctx, root_dir, chapter, **kwargs):
        seen["chapter"] = chapter
        # 场景模拟的真实副作用：本章档案写回 canon
        (Path(root_dir) / "canon" / "chapter_archive_第02章.md").write_text(
            "档案：第2章\n", encoding="utf-8")
        return {"ok": True, "text": _text(2400), "model": "fake", "tier": "fake",
                "scene_sim": {"scene_count": 2, "turn_count": 6, "pov": "周砚"}}

    monkeypatch.setattr(S, "run_scene_sim", _fake_scene)
    monkeypatch.setattr(L, "check_chapter", lambda *a, **k: {
        "ok": True, "pass": True, "p1_count": 0, "p2_count": 0,
        "issues": [], "summary": "通过"})
    monkeypatch.setattr(G, "run_all", lambda *a, **k: {
        "ok": True, "problems": [], "results": {}, "all_available": True,
        "checks": {}, "passed": [], "failed": []})

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "写第2章", "idem_key": "", "scene_sim": True, "structure": "full",
    }, timeout_s=120)
    assert r.get("ok"), r
    tid = r["task_id"]

    final = None
    for _ in range(80):
        time.sleep(0.3)
        task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break

    assert final is not None, "任务没结束"
    assert final["status"] == "succeeded", (final.get("error"), final.get("result"))
    result = json.loads(final["result"])
    assert result["scene_sim"] == {"scene_count": 2, "turn_count": 6, "pov": "周砚"}
    assert result["draft"] and Path(root, result["draft"]).is_file()
    # canon 的改动要被记录成事件，而不是让任务失败
    events = client.get(f"/api/tasks/{tid}", headers=auth).json()["events"]
    assert any("canon 被改动" in e["message"] for e in events), events


def test_scene_sim_adopt_writes_full_archive(client, auth, book, monkeypatch):
    """MiroFish 路线也要闭环：场景稿采纳后，旧链路该落的档案文件一个不少。

    旧单写手路径靠采纳后的 archive_build 落 canon/*；scene_sim 删除后，
    这条链必须继续把 本章档案 / 汇总档案 / 人物记忆 / 待确认实体 全部写出来。
    """
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import scene_sim_service as S
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "第一章", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    root = Path((info.get("book") or info)["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    def _fake_scene(ctx, root_dir, chapter, **kwargs):
        r = Path(root_dir)
        # scene_sim 的真实副作用：场景计划/事件/运行记忆 + 本章档案
        (r / "drafts").mkdir(parents=True, exist_ok=True)
        for name in ("scene_第02章_plan.json", "scene_第02章_events.json", "scene_第02章_memory.json"):
            (r / "drafts" / name).write_text("{}", encoding="utf-8")
        (r / "canon" / "本章档案").mkdir(parents=True, exist_ok=True)
        (r / "canon" / "本章档案" / "第02章.json").write_text(
            json.dumps({"ok": True, "chapter": 2, "pov": "周砚"}, ensure_ascii=False),
            encoding="utf-8")
        return {"ok": True, "text": _text(2400), "model": "fake", "tier": "fake",
                "scene_sim": {"scene_count": 2, "turn_count": 6, "pov": "周砚"}}

    monkeypatch.setattr(S, "run_scene_sim", _fake_scene)
    monkeypatch.setattr(L, "check_chapter", lambda *a, **k: {
        "ok": True, "pass": True, "p1_count": 0, "p2_count": 0,
        "issues": [], "summary": "通过"})
    monkeypatch.setattr(G, "run_all", lambda *a, **k: {
        "ok": True, "problems": [], "results": {}, "all_available": True,
        "checks": {}, "passed": [], "failed": []})

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "", "idem_key": "", "scene_sim": True, "structure": "full",
    }, timeout_s=120)
    assert r.get("ok"), r
    tid = r["task_id"]
    final = None
    for _ in range(80):
        time.sleep(0.3)
        task = client.get(f"/api/tasks/{tid}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final and final["status"] == "succeeded", (final or {}).get("error")
    result = json.loads(final["result"])
    draft = result["draft"]
    assert (root / "drafts" / "scene_第02章_events.json").is_file()
    assert (root / "canon" / "本章档案" / "第02章.json").is_file()

    # 采纳场景稿 → 走与旧链路相同的 archive_build / 人物记忆 / 待确认实体
    r2 = client.post(f"/api/books/{bid}/drafts/{Path(draft).name}/adopt", headers=auth)
    assert r2.status_code == 200, r2.text
    ad = r2.json()
    assert ad["ok"] is True and ad["adopted_to"]
    assert (root / "chapters" / "第02章.md").is_file()

    need = [
        "canon/memory.json", "canon/character_state.json", "canon/chapter_continuity.json",
        "canon/foreshadow.json", "canon/数值总账.json", "canon/时间线.json",
        "canon/chapter_cast_第02章.md",
    ]
    for rel in need:
        assert (root / rel).is_file(), f"场景稿采纳后缺 {rel}"
        assert rel in (ad.get("archive", {}).get("files") or []), (rel, ad.get("archive"))
    assert "character_memory" in ad, ad
    assert (root / "canon" / "待确认实体.json").is_file()


def test_compress_if_over_multi_pass_keeps_dialogue(monkeypatch):
    """4357 字 → 一次压到 3200 → 再压到 2600；两轮都要保住对白量。"""
    from server.services import scene_sim_service as S

    # 这个用例只验压缩轮次逻辑；对白守卫用固定值替身（真实文本另有判据）
    monkeypatch.setattr(S, "_dialogue_hanzi", lambda _t: 1000)

    long_text = _text(4357)
    shrunk = _text(3200)
    final = _text(2600)
    calls = []

    def _chat(role, msgs, **kw):
        calls.append(1)
        return {"ok": True, "text": final if len(calls) >= 2 else shrunk,
                "model": "fake", "tier_used": "fake"}

    out = S._compress_if_over(long_text, 1, "fake", _chat, None)
    assert S._hanzi_count(out) <= 2800, S._hanzi_count(out)
    assert len(calls) == 2, calls
