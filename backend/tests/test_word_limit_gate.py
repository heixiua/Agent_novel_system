"""字数上限硬门禁（bug2：越修越长仍被采纳）。

实测：一键下一章 2359→2899→4007 连续越修越长，第 3/4 章最终 3078/3609 汉字都超了
2800 上限，机检只记 P2，自动采纳照写。本文件钉住修复后的口径：

- 字数上限只从 style_library.QUANT 读（QUANT 数值本身不改）
- 超上限在机检里标 P1，并把 p1 计数写进 summary（否则下游读到的是旧数）
- 修复稿超上限：拒收、保留上一稿、停止修复
- 扩写稿超上限：拒收、保留原稿
- 最终仍超上限：不自动写入正文（草稿保留，等人删改）

注意：模块级不 import lib.*/server.*，只在函数/fixture 内 import。
"""
import json
import time
from pathlib import Path

import pytest

HAN = "账"


@pytest.fixture(autouse=True)
def _fake_model_ready(monkeypatch):
    """注入 fake LLM 的用例不应被"本机没选模型"挡在 worker 外。"""
    from server.services import llm_service as L

    async def _ready(_uid, _role="writer"):
        return {"ready": True, "hint": ""}

    monkeypatch.setattr(L, "generation_readiness", _ready)


def _text(n: int) -> str:
    """造 n 个汉字的正文（分段，避免引擎判据把长段当异常）。"""
    body = (HAN * 40 + "。\n")
    return (body * (n // 41 + 1))[:n]


def test_run_chapter_words_thresholds():
    from server.prompting.style_library import QUANT
    from server.services import gate_service as G

    lo, hi = QUANT["chapter_words_lo"], QUANT["chapter_words_hi"]

    over = G.run_chapter_words(_text(hi + 200))
    assert over["ok"] and over["over"] is True and over["p1"] == 1, over
    assert over["range"] == {"lo": lo, "hi": hi}, over

    ok = G.run_chapter_words(_text((lo + hi) // 2))
    assert ok["over"] is False and ok["p1"] == 0, ok

    short = G.run_chapter_words(_text(lo - 500))
    assert short["under"] is True and short["p1"] == 0 and short["p2"] == 1, short


def test_word_count_is_hanzi_not_punctuation():
    """字数口径只数汉字：标点不能把 2700 汉字的稿子顶成"超 2800"。

    2026-12-13 实测：第 1 章 2749 汉字被旧口径报成 3226，
    压到 2650 仍判超限，修复轮越修越长（2359→2899→4007）。
    """
    from server.prompting.style_library import hanzi_count
    from server.services import gate_service as G
    from server.services import llm_service as L

    # 2700 个汉字 + 299 个逗号：去空白字符数 2999 > 2800，但汉字数 2700 在区间内
    rich = "，".join(["账" * 9] * 300)
    han = hanzi_count(rich)
    assert 2600 <= han <= 2800, han
    cw = G.run_chapter_words(rich)
    assert cw["over"] is False and cw["han"] == han, cw
    assert L.word_count(rich) == han, (L.word_count(rich), han)

    # 2850 个纯汉字：即使标点很少也必须判超
    over = "账" * 2850
    assert G.run_chapter_words(over)["over"] is True
    assert L.word_count(over) == 2850


def test_apply_word_window_bumps_summary():
    """只往 results 塞不算数：summary/level_summary 的 p1 必须同步加。"""
    from server.services import gate_service as G

    gates = {"ok": True, "results": {}, "summary": {"p1": 0, "p2": 0, "verdict": "可放行"}}
    out = G.apply_word_window(gates, _text(3600))
    assert out["results"]["chapter_words"]["over"] is True
    assert out["summary"]["p1"] == 1, out["summary"]
    assert out["summary"]["verdict"] == "不可放行"
    assert G.count_gate_levels(out)[0] == 1

    gates2 = {"ok": True, "results": {}, "level_summary": {"p1": 0, "p2": 2}}
    out2 = G.apply_word_window(gates2, _text(3600))
    assert out2["level_summary"]["p1"] == 1 and out2["level_summary"]["p2"] == 2


def _run(client, auth, book, monkeypatch, *, text, repair_text=None, expand_text=None,
         repair_rounds=0, expand_short=False, p1_first=False):
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import scene_sim_service as S
    from server.services import task_worker as W

    P._register_runners_once()
    W.start_worker()

    calls = {"check": 0}

    # 2026-12-13：单写手 generate_chapter 已删除，章节正文只走 scene_sim。
    monkeypatch.setattr(S, "run_scene_sim", lambda ctx, root, number, instruction="", model="", hooks=None, **k: {
        "ok": True, "text": text, "model": "fake", "tier": "fake", "degraded": False,
        "scene_sim": {"scene_count": 1, "turn_count": 1, "pov": "周砚"}})

    def _check(*a, **k):
        calls["check"] += 1
        if p1_first and calls["check"] == 1:
            return {"ok": True, "pass": False, "p1_count": 1, "p2_count": 0,
                    "issues": [{"level": "P1", "why": "漏一拍"}], "summary": "有硬伤"}
        return {"ok": True, "pass": True, "p1_count": 0, "p2_count": 0,
                "issues": [], "summary": "通过"}

    monkeypatch.setattr(L, "check_chapter", _check)
    if repair_text is not None:
        monkeypatch.setattr(L, "repair_chapter", lambda *a, **k: {
            "ok": True, "text": repair_text, "model": "fake", "tier": "fake"})
    if expand_text is not None:
        monkeypatch.setattr(L, "expand_chapter", lambda *a, **k: {
            "ok": True, "text": expand_text, "model": "fake", "tier": "fake"})
    monkeypatch.setattr(G, "run_all", lambda *a, **k: {
        "ok": True, "problems": [], "results": {}, "all_available": True,
        "checks": {}, "passed": [], "failed": []})

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "第一章", "text": "第1章正文。"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    root = Path((info.get("book") or info)["content_root"])
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]

    r = W.submit("generate_chapter", bid, {
        "user_id": uid, "chapter": 2, "book_id": bid,
        "instruction": "写第2章", "idem_key": "",
        "auto_apply": True, "repair_rounds": repair_rounds,
        "expand_short": expand_short, "structure": "full",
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
    assert final is not None and final["status"] == "succeeded", (final.get("error"), final.get("result"))
    return json.loads(final["result"]), root


def test_over_limit_text_is_not_auto_adopted(client, auth, book, monkeypatch):
    """正文 3200 汉字、两条质检都通过：仍不得自动写正文。"""
    result, root = _run(client, auth, book, monkeypatch, text=_text(3200))

    assert result["length_over"] is True, result
    assert result["word_limit"] == {"lo": 2200, "hi": 2800}, result["word_limit"]
    assert result["auto_adopted"] is False, result
    assert result["auto_apply_blocked"] is True, result
    assert result["needs_attention"] is True, result
    assert "上限" in result["auto_apply_note"], result["auto_apply_note"]
    assert result["machine_p1"] >= 1, result          # 字数超限已算机检 P1
    assert not (root / "chapters" / "第02章.md").is_file(), "超长稿被静默采纳了"


def test_repair_round_over_limit_is_rejected(client, auth, book, monkeypatch):
    """修复轮越修越长：超上限的修复稿拒收，保留上一稿，不写入正文。"""
    result, root = _run(client, auth, book, monkeypatch,
                        text=_text(2400), repair_text=_text(4007), repair_rounds=2,
                        p1_first=True)

    hist = result["repair_history"]
    assert hist and hist[0]["rejected"] == "over_limit", hist
    assert hist[0]["before_words"] > 2000 and hist[0]["after_words"] > 2800, hist
    assert len(hist) == 1, "拒收后必须停止修复，不能继续越修越长"
    assert result["words"] < 2600, result          # 保留上一稿（未被 4007 稿替换）
    assert result["auto_adopted"] is False, result
    assert not (root / "chapters" / "第02章.md").is_file()


def test_expand_over_limit_is_rejected(client, auth, book, monkeypatch):
    """短稿扩写把稿子顶穿上限：拒收扩写，保留原稿。"""
    result, root = _run(client, auth, book, monkeypatch,
                        text=_text(1200), expand_text=_text(3000), expand_short=True)

    hist = result["expand_history"]
    assert hist and hist[0].get("rejected") == "over_limit", hist
    assert result["words"] < 1500, result           # 保留原稿（未被 3000 稿替换）
    assert result["auto_adopted"] is False, result
    assert not (root / "chapters" / "第02章.md").is_file()


def test_in_range_text_still_auto_adopted(client, auth, book, monkeypatch):
    """回归：正常 2400 字、质检通过 → 仍然自动采纳（没把正常路堵死）。"""
    result, root = _run(client, auth, book, monkeypatch, text=_text(2400))
    assert result["length_over"] is False, result
    assert result["auto_adopted"] is True, result
    assert (root / "chapters" / "第02章.md").is_file()
