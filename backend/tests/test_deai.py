"""阶段B 去AI味「检测→改写→复检」闭环（P1）。

覆盖：
- `POST /api/deai/detect`：本地确定性评分 + 四档 + 红线段落（段落号/命中词/次数/fix）+ 历史
- `POST /api/deai/rewrite`：复用已有 AI text-task（mock LLM）→ 同一个 detect 复检 → before_after
- 阈值/词表单一来源 style_library（QUANT / AI_TONE_WORDS / 死气模板）；不写正文（硬约束）

规矩：LLM 一律 mock；lib.*/server.* 只在函数/fixture 内 import（conftest 隔离约束）。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

# 满载 AI 腔 + 死气指纹的文本（用于确认高分档：词表密度高、段落平、零感叹、模板复读、无钩子）
AI_TEXT = (
    "空气仿佛凝固了。他微微一愣，似乎瞬间明白了什么，一抹苦涩不由得涌上心头。\n"
    "然而他并没有说话，只是缓缓抬起手，指尖微微发颤，仿佛在回忆着什么。\n"
    "与此同时，窗外的雨轻轻落下，气氛凝重，众人震惊，时间仿佛静止了一般。\n"
    "他嘴角勾起一抹淡淡的笑，眼中闪过一抹复杂的神色，心中涌起一阵说不清的滋味。\n"
    "她嘴角微微上扬，轻轻点头，似乎早已料到这一切，然而她却什么也没有说。\n"
    "他下意识地后退半步，缓缓抬头，眼里闪过一丝不易察觉的慌乱，心头一紧。\n"
    "与此同时，门外传来脚步声，似乎有人在低声交谈，然而没有人推门进来。\n"
    "他深深地吸了一口气，瞬间平静下来，缓缓坐下，心中的念头似乎渐渐清晰起来。\n"
    "先当是寻常的雨声，再一想，又觉得那声音里仿佛藏着什么不可言说的东西。\n"
    "先当是自己多心，再一想，似乎每一个细节都指向同一个答案。\n"
    "先当是巧合，再一想，不由得苦笑了一声，眼中闪过一抹无奈。\n"
    "夜渐渐深了，窗外雨声未歇，屋内灯火微微，一切都似乎沉入了安静的梦乡，而他的身影依旧停在原地。\n"
)

# 有活人/有脾气/长短落差大的文本（用于确认低分档）
LIVELY_TEXT = (
    "张三一脚踹开门！“掌柜的，你欠我三两银子，今天还不上，砸店！”\n"
    "掌柜吓得往柜台后一缩。\n"
    "“滚！”\n"
    "掌柜嘴还硬：“你做梦！这店我开了二十年，谁敢动？”\n"
    "“哟呵，你还挺横？”张三把算盘往桌上一拍，珠子哗啦啦散了一地。\n"
    "旁边嗑瓜子的王婆笑出了声：“好家伙，这下有戏看了。”\n"
    "账房先生扶了扶眼镜，扯着嗓子喊：“别砸别砸！账上有数，真有三两！”\n"
    "掌柜转身瞪他：“你哪边的？滚！”\n"
    "“我哪边的？我当然是银子那一边！”账房先生一拍账本，跑得比谁都快。\n"
    "门外看热闹的孩子们起哄：“砸！砸！砸！”\n"
    "张三乐了，抄起柜台上的茶壶，慢慢倒了一碗，一口喝干。\n"
    "“好茶！这碗茶算利息。”\n"
    "掌柜脸都绿了，哆嗦着从抽屉里摸出三两碎银：“给给给……你走！”\n"
    "掌柜看着散了一地的算盘珠子，又看看门口越聚越多的人，心里那点底气一下子泄了大半，"
    "只觉得今天这顿砸是躲不过去了，只好一边赔笑一边往柜台底下摸钥匙，手还抖个不停。\n"
    "张三把银子掂了掂，揣进怀里，忽然回头笑了：“对了，明天还来。”\n"
    "掌柜腿一软，瘫在椅子上：“你还来？”\n"
    "“来喝茶呀，你不是还欠我一壶吗？”\n"
)


def _root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _mk_chapter(client, auth, bid: str, number: int, text: str) -> None:
    r = client.post(
        f"/api/books/{bid}/chapters",
        json={"number": number, "title": f"第{number}章 试读", "text": text},
        headers=auth,
    )
    assert r.status_code == 200, r.text


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _mock_chat(monkeypatch, reply: str, model: str = "mock-v41-flash") -> None:
    from server.services import llm_service

    def _fake(role, messages, **kwargs):  # noqa: ANN001, ANN003
        return {"ok": True, "text": reply, "model": model, "tier_used": "mock", "degraded": False}

    monkeypatch.setattr(llm_service, "_chat", _fake)


# ============ 单一来源 / 纯函数 ============


def test_quant_has_four_bands_and_words_have_fix():
    """四档 band 与阈值只写 style_library.QUANT；词条必须带可执行建议。"""
    from server.prompting.style_library import AI_TONE_WORDS, DEAD_TEMPLATE_PATTERNS, QUANT

    bands = QUANT["deai_bands"]
    assert [b["key"] for b in bands] == ["confirmed_ai", "high_suspect", "suspect", "human"]
    assert [b["min"] for b in bands] == sorted([b["min"] for b in bands], reverse=True)
    assert len({b["min"] for b in bands}) == 4
    assert bands[-1]["min"] == 0
    # 任务书点名的高频词必须在词表里，且每条都有非空修改建议
    for w in ("瞬间", "一抹", "微微", "然而", "与此同时", "不由得", "仿佛", "空气仿佛凝固"):
        assert w in AI_TONE_WORDS, w
    assert all(isinstance(v, str) and v.strip() for v in AI_TONE_WORDS.values())
    assert "再一想" in DEAD_TEMPLATE_PATTERNS


def test_scan_masks_longer_word_no_double_count():
    """「空气仿佛凝固」只记整词一次，不再重复计「仿佛」。"""
    from server.services import deai_service

    rows, total = deai_service.scan_paragraphs("空气仿佛凝固了。")
    assert total == 1
    assert rows[0]["idx"] == 1
    assert rows[0]["words"] == [{"word": "空气仿佛凝固", "count": 1}]
    assert rows[0]["fix"]


def test_analyze_bands_ai_text_is_high_and_lively_text_is_low():
    """纯函数：AI 腔文本落高分档，活人文本落低分档。"""
    from server.prompting.style_library import QUANT
    from server.services import deai_service

    ai = deai_service.analyze(AI_TEXT)
    live = deai_service.analyze(LIVELY_TEXT)
    labels = [b["label"] for b in QUANT["deai_bands"]]
    assert ai["band"] in labels and live["band"] in labels
    assert ai["score"] >= 70 and ai["band"] == "确认AI"
    assert ai["band_key"] == "confirmed_ai"
    assert live["score"] < 30 and live["band"] == "人工创作"
    assert ai["score"] > live["score"]
    # 红线标注：段落号 + 命中词 + 次数 + fix
    assert ai["paragraphs"]
    p0 = ai["paragraphs"][0]
    assert p0["idx"] == 1 and p0["words"] and p0["fix"]
    assert all({"word", "count"} <= set(w) for w in p0["words"])
    # 死气指纹（与生机感三闸共用词表）：阶段Q 已取消感叹号下限，不再产出 zero_exclaim
    keys = {d["key"]: d for d in ai["dead_fingerprint"]}
    assert keys["template_reuse"]["hit"] is True   # 先当是…再一想
    assert keys["low_para_cv"]["hit"] is True      # CV 低
    assert "zero_exclaim" not in keys
    live_keys = {d["key"]: d for d in live["dead_fingerprint"]}
    for k in ("template_reuse", "low_para_cv", "no_ending_hook"):
        assert live_keys[k]["hit"] is False, k


def test_analyze_empty_text_not_available():
    from server.services import deai_service

    r = deai_service.analyze("   \n")
    assert r["ok"] is True and r["available"] is False and "正文" in r["reason"]


# ============ API：/api/deai/detect ============


def test_deai_detect_returns_report_and_writes_history(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    _mk_chapter(client, auth, bid, 1, AI_TEXT)

    r = client.post("/api/deai/detect", json={"book_id": bid, "chapter": 1}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["available"] is True
    assert d["source"] == "file" and d["chars"] > 100
    assert 0 <= d["score"] <= 100 and d["band"] == "确认AI"
    assert d["paragraphs"] and d["paragraphs"][0]["idx"] >= 1
    assert {"word_score", "dead_score", "style_score", "hits", "dead_hits"} <= set(d["components"])
    assert set(d["gates"]) == {"opening_alive", "dialogue_alive", "rhythm_alive"}
    assert len(d["dead_fingerprint"]) >= 3
    assert d["history"] and d["history"][0]["score"] == d["score"]
    assert d["history"][0]["via"] == "detect"
    # 落盘读回（T3）：evidence/deai_第01章_history.jsonl 真实存在且是合法 JSON 行
    hp = root / "evidence" / "deai_第01章_history.jsonl"
    assert hp.is_file()
    lines = [ln for ln in hp.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1
    assert json.loads(lines[0])["score"] == d["score"]


def test_deai_detect_uses_editor_text_and_appends_history(client, auth, book):
    bid = book["id"]
    _mk_chapter(client, auth, bid, 1, "磁盘上的旧正文。")
    r1 = client.post("/api/deai/detect", json={"book_id": bid, "chapter": 1, "text": AI_TEXT}, headers=auth)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["source"] == "editor" and d1["chars"] > 100
    r2 = client.post("/api/deai/detect", json={"book_id": bid, "chapter": 1, "text": LIVELY_TEXT}, headers=auth)
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    # 最新在前，历史保留两次
    assert len(d2["history"]) == 2
    assert d2["history"][0]["score"] == d2["score"] < d1["score"]
    assert d2["history"][1]["score"] == d1["score"]


def test_deai_detect_empty_chapter_available_false(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "第1章"}, headers=auth)
    r = client.post("/api/deai/detect", json={"book_id": bid, "chapter": 1}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["available"] is False and "正文" in d["reason"]
    assert d["history"] == []
    assert not (root / "evidence" / "deai_第01章_history.jsonl").exists()


def test_deai_detect_missing_chapter_404(client, auth, book):
    r = client.post("/api/deai/detect", json={"book_id": book["id"], "chapter": 9}, headers=auth)
    assert r.status_code == 404


def test_deai_history_endpoint_lists_records(client, auth, book):
    bid = book["id"]
    _mk_chapter(client, auth, bid, 1, AI_TEXT)
    client.post("/api/deai/detect", json={"book_id": bid, "chapter": 1}, headers=auth)
    r = client.get(f"/api/deai/history?book_id={bid}&chapter=1", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["count"] == 1
    assert d["records"][0]["band"] == "确认AI"


# ============ API：/api/deai/rewrite（复用 AI text-task → 同 detect 复检） ============


def test_deai_rewrite_rechecks_and_returns_before_after(client, auth, book, monkeypatch):
    bid = book["id"]
    root = _root(client, auth, bid)
    _mk_chapter(client, auth, bid, 1, AI_TEXT)
    ch_file = root / "chapters" / "第01章.md"
    sha_before = _sha(ch_file)

    _mock_chat(monkeypatch, LIVELY_TEXT)
    r = client.post("/api/deai/rewrite", json={"book_id": bid, "chapter": 1}, headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["available"] is True
    assert d["candidate"] == LIVELY_TEXT.strip()
    assert d["rewrite"]["model"] == "mock-v41-flash"
    ba = d["before_after"]
    assert ba["score_before"] == d["before"]["score"] >= 70
    assert ba["score_after"] == d["after"]["score"] < 30
    assert ba["delta"] == ba["score_after"] - ba["score_before"] < 0
    assert ba["improved"] is True
    assert ba["band_before"] == "确认AI" and ba["band_after"] == "人工创作"
    assert ba["hits_after"] < ba["hits_before"]
    assert "仿佛" in ba["words_fixed"]
    # 复检用同一个 detect：after 报告结构与 detect 报告同构
    assert {"score", "band", "paragraphs", "components", "dead_fingerprint", "gates"} <= set(d["after"])
    # 硬约束：不改正文（文件字节哈希不变）
    assert _sha(ch_file) == sha_before
    # 历史里记了改写前/改写后两条
    vias = [h["via"] for h in d["after"]["history"]]
    assert "rewrite_before" in vias and "rewrite_after" in vias


def test_deai_rewrite_does_not_accept_ai_text_task_errors(client, auth, book, monkeypatch):
    """LLM 返回空 → 502，且不改正文、不写候选。"""
    bid = book["id"]
    _mk_chapter(client, auth, bid, 1, AI_TEXT)
    _mock_chat(monkeypatch, "   ")
    r = client.post("/api/deai/rewrite", json={"book_id": bid, "chapter": 1}, headers=auth)
    assert r.status_code == 502