# -*- coding: utf-8 -*-
"""阶段T（2026-12-20）：判据反转 —— 口癖告警 + 口语样本库（生计/身份/处境/关系）+ 角色卡生计口气。

覆盖：
- 口语样本库 md：48 条、四类各 12、每条原句能在对应真人语料里找到（读回核验）
- style_library.VOICE_SAMPLES：不存原句、正则自命中、装配只给句式模式+出处
- gate_service.run_alive_check：T0 五句话触发口癖 P2；马良口气「抄手算笔墨钱」不触发
- ATTITUDE_WORDS 降级：不再报「态度词不足」「情绪对白不足」
- prompt 版本：book_cast v9 / chapter_sketch v2 / scene_composer v14 带生计口气
- chapter_sketch_service._tone_from_voices 优先生计口气；_voice_guide 附生计口气；_lean_voices 附句式参考
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "corpus" / "研究资料" / "蒸馏语料"
MD = ROOT / "corpus" / "风格范式" / "口语样本库.md"


def _md_samples() -> dict[str, dict[str, str]]:
    text = MD.read_text(encoding="utf-8")
    out: dict[str, dict[str, str]] = {}
    for block in re.split(r"^### ", text, flags=re.M)[1:]:
        head = block.splitlines()[0]
        m = re.match(r"(S\d+)\s+(\S+)\s+·\s+(第[^·]+)\s+·\s+(.+)$", head)
        if not m:
            continue
        sid, book, chap, who = m.group(1), m.group(2), m.group(3).strip(), m.group(4).strip()
        ql = next((ln for ln in block.splitlines() if ln.startswith("- 原句：")), "")
        why = next((ln for ln in block.splitlines() if ln.startswith("- 为什么是这个人的话：")), "")
        pat = next((ln for ln in block.splitlines() if ln.startswith("- 句式模式：")), "")
        out[sid] = {
            "book": book, "chapter": chap, "who": who,
            "quote_list": re.findall(r"「([^」]+)」", ql),
            "quotes": "".join(re.findall(r"「([^」]+)」", ql)),
            "why": why, "pattern": pat,
        }
    return out


def test_t2_voice_sample_md_48_entries_and_quotes_exist_in_corpus():
    assert MD.is_file()
    rows = _md_samples()
    assert len(rows) == 48, len(rows)
    norm = lambda s: s.replace("......", "…").replace(".....", "…").replace("……", "…").replace(" ", "")
    cache: dict[str, str] = {}
    for sid, row in rows.items():
        assert row["quotes"], f"{sid} 缺原句"
        assert "为什么是这个人的话" in row["why"], f"{sid} 缺原因"
        assert "句式模式" in row["pattern"], f"{sid} 缺句式模式"
        book = row["book"]
        if book not in cache:
            cache[book] = norm((CORPUS / f"{book}.txt").read_text(encoding="utf-8-sig", errors="replace"))
        for q in row["quote_list"]:
            assert norm(q) in cache[book], f"{sid} 原句在《{book}》里找不到：{q}"


def test_t2_style_library_voice_samples_shape_and_no_quote_in_prompt():
    from server.prompting import style_library as SL

    assert len(SL.VOICE_SAMPLES) == 48
    cats = {c: sum(1 for s in SL.VOICE_SAMPLES if s["category"] == c) for c in SL.VOICE_SAMPLE_CATEGORIES}
    assert cats == {"生计": 12, "身份": 12, "处境": 12, "关系": 12}, cats
    md_rows = _md_samples()
    for s in SL.VOICE_SAMPLES:
        assert set(("id", "category", "pattern", "source", "regex")) <= set(s)
        assert "quote" not in s and "原句" not in s["pattern"], f"{s['id']} 不应存原句"
        mdrow = md_rows[s["id"]]
        chap_no = re.match(r"(第\S+?章)", mdrow["chapter"]).group(1)
        assert s["source"] == f"{mdrow['book']}·{chap_no}·{mdrow['who']}", (s["id"], s["source"])
        rx = re.compile(s["regex"])
        assert rx.search(md_rows[s["id"]]["quotes"]), f"{s['id']} 正则不命中自己的样本"

    block = SL.render_voice_sample_block(seed=1, limit=5)
    lines = block.splitlines()
    assert len(lines) == 6  # 标题 + 5 条
    for c in SL.VOICE_SAMPLE_CATEGORIES:
        assert f"[{c}]" in block
    assert block.count("出自") == 5
    # 不摘原句：样本库里的长原句不应出现在渲染块
    for sid in ("S01", "S25", "S37"):
        assert md_rows[sid]["quotes"][:12] not in block
    # seed 轮换：不同 seed 取到的样本不同
    assert SL.render_voice_sample_block(seed=2, limit=5) != block


def test_t3_t0_five_cliche_sentences_trigger_p2_and_maliang_not():
    from server.services import gate_service as G
    from server.prompting.style_library import AI_CLICHE_PHRASES

    for w in ("你认不认", "算谁的", "跑不了", "两清", "明明白白", "好家伙", "活像"):
        assert w in AI_CLICHE_PHRASES

    t0 = ("“你认不认？”他把账本一合，“这事算谁的，跑不了。咱俩两清，明明白白。”"
          "门口那人嘿嘿一笑：“好家伙，活像真的。”")
    r = G.run_alive_check(t0)
    assert r["ok"] is True and r["p1"] == 0
    kinds = [i["kind"] for i in r["result"]]
    assert any("口癖贴片过密" in k for k in kinds), kinds
    assert r["metrics"]["cliche_per_k"] > 0.3
    assert r["metrics"]["cliche_counts"]["你认不认"] == 1
    assert r["metrics"]["cliche_counts"]["跑不了"] == 1
    hit_issue = next(i for i in r["result"] if "口癖" in i["kind"])
    assert "每千字" in hit_issue["detail"] and "你认不认" in hit_issue["detail"]

    # 马良口气：从生计里长出来的一句，不触发口癖
    m = G.run_alive_check("冷、实、带一点自嘲的盘算（抄手算笔墨钱）。他先数纸，再数墨。")
    assert m["metrics"]["cliche_count"] == 0 and m["metrics"]["cliche_per_k"] == 0.0
    assert not any("口癖" in i["kind"] for i in m["result"])


def test_t3_attitude_words_demoted_no_more_quality_alert():
    from server.services import gate_service as G

    # 没有态度词、没有情绪对白的干叙述：不再报「态度词不足」「情绪对白不足」
    plain = "他推开门，走到桌边坐下。桌上放着一只旧碗。碗沿有个缺口，他拿起来看了看，又放下。"
    r = G.run_alive_check(plain)
    kinds = [i["kind"] for i in r["result"]]
    assert not any("态度词不足" in k for k in kinds), kinds
    assert not any("情绪对白不足" in k for k in kinds), kinds
    assert "attitude_per_k" in r["metrics"] and "emo_dialogue_ratio" in r["metrics"]
    assert "voice_sample_hits" in r["metrics"]


def test_t3_deai_uses_cliche_fingerprint_and_voice_metrics():
    from server.services import deai_service as D

    t0 = "“你认不认？”他问。“算谁的，跑不了。两清，明明白白。好家伙，活像真的。”"
    rep = D.analyze(t0)
    assert rep["ok"] and rep["available"]
    keys = [d["key"] for d in rep["dead_fingerprint"]]
    assert "cliche_overuse" in keys and "low_attitude" not in keys
    hit = next(d for d in rep["dead_fingerprint"] if d["key"] == "cliche_overuse")
    assert hit["hit"] is True and "每千字" in hit["detail"]
    assert rep["metrics"]["cliche_per_k"] > 0.3
    assert "voice_sample_hits" in rep["metrics"]
    # dialogue_alive 闸以口癖密度替代情绪对白占比
    ck = [c["key"] for c in rep["gates"]["dialogue_alive"]["checks"]]
    assert "cliche_per_k" in ck and "emo_dialogue_ratio" not in ck


def test_t4_prompts_and_tone_and_assembly():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    cast, sketch, comp = get_prompt("book_cast"), get_prompt("chapter_sketch"), get_prompt("scene_composer")
    assert cast.version == "10" and sketch.version == "2" and comp.version == "15"
    assert "生计口气" in cast.body and "禁止用抽象形容代替生计口气" in cast.body
    assert "照角色卡的生计口气写" in sketch.body
    assert "照角色卡的生计口气写对白" in comp.body

    # 写法约束边界：不新增数字阈值 / 不恢复感叹号下限 / 口语样本原句不进写手 prompt 全文
    for p in (cast, sketch, comp):
        assert "感叹号 ≥" not in p.body and "感叹号下限" not in p.body
    assert "deai_cliche_per_k_hi" not in comp.body
    for row in _md_samples().values():
        for q in row["quote_list"]:
            if len(q) >= 12:
                assert q[:12] not in cast.body and q[:12] not in sketch.body and q[:12] not in comp.body, q


def test_t4_tone_from_voices_prefers_livelihood_and_voice_guide(tmp_path: Path):
    from server.services import chapter_sketch_service as S
    from server.services import scene_sim_service as SIM

    voices = (
        "陈渡：句长4–9字；脾气钩子「越急越嘴硬」；生计口气「跑腿一单三块五，超时扣两块：先算脚程再算脾气」；态度样本「行。」\n"
        "老钱：句长10–16字；脾气钩子「油滑」；生计口气「修车靠回头客：补胎两块，熟人收一块五，账要记在墙上」；态度样本「来了？」\n"
        "胡师爷：句长18–28字；脾气钩子「装糊涂」；生计口气「吃衙门饭：茶钱能拖就拖，笔墨钱得先落袋」；态度样本「哦？」\n"
        "路人：脾气钩子「木讷」；态度样本「嗯。」\n"
    )
    tone = S._tone_from_voices(voices)
    assert "生计口气" not in tone  # 只取引号里的内容
    assert "跑腿一单三块五" in tone and "修车靠回头客" in tone and "吃衙门饭" in tone
    assert "路人" not in tone  # 最多 3 人
    # 旧角色卡没有生计口气 → 回退脾气钩子
    old = "陈渡：句长4–9字；脾气钩子「越急越嘴硬，手上先把电驴支稳」；态度样本「行，那我自己来。」"
    assert "越急越嘴硬" in S._tone_from_voices(old)

    guide = SIM._voice_guide({
        "voice": "句长中位4–9字；脾气钩子「嘴硬心软」；生计口气「跑腿一单三块五，超时扣两块」。",
        "voice_samples": ["账是账。", "你当这是打发叫花子呢？"],
    })
    assert "生计口气" in guide and "跑腿一单三块五" in guide
    assert "态度样本" in guide and "打发叫花子" in guide

    # 装配（lean 路径）声纹块末尾附 3–5 条口语句式参考（只给句式模式+出处）
    from server.routers.production_context import _lean_voices

    root = tmp_path / "book"
    (root / "canon").mkdir(parents=True)
    (root / "canon" / "characters.json").write_text(
        '{"characters":[{"id":"周砚","voice":"短句，带刺"}]}', encoding="utf-8")
    (root / "canon" / "chapter_cast_第01章.md").write_text("| 周砚 | A | 主角 |\n", encoding="utf-8")
    _src, txt = _lean_voices(root, 1)
    assert "周砚" in txt and "口语句式参考" in txt
    assert txt.count("出自") == 5