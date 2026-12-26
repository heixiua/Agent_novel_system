# -*- coding: utf-8 -*-
"""阶段O：活气改造单测（alive_check 生机感门禁 + prompt quant + voice beat）。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _stage_n_sample() -> str:
    p = ROOT / "backend" / "tests" / "fixtures" / "stage_n_sample.txt"
    assert p.is_file(), f"缺少阶段N死区样张：{p}"
    return p.read_text(encoding="utf-8")


def _maoxing_ch1() -> str:
    p = ROOT / "corpus" / "冒姓琅琊[最新版].txt"
    assert p.is_file(), f"缺少对标语料：{p}"
    t = p.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"第1章\s*魂瓶", t)
    m2 = re.search(r"第2章\s*浮浪人", t)
    assert m and m2 and m2.start() > m.end(), "冒姓琅琊第1章标记未找到"
    return t[m.end():m2.start()]


LIVE_SAMPLE = """“就这点？”他把算盘一推，眼皮都没抬，“三文？你当这是打发叫花子呢！”
“三文。”掌柜伸出三根指头。
“三文？”
他把那张纸拎起来，对着灯照了照，纸角焦黄，偏偏墨迹还新得发亮。
“你牙缝里省下的吧！”
掌柜脸一沉，手却往袖子里缩了缩。
“爱写不写。”
“写，怎么不写？”他把纸铺平，指腹在毛边上蹭了一下，咧嘴笑了，“十文，少一个子儿，我让你这状纸比你的脸还难看。”
掌柜瞪他。
他不躲，反倒把砚台往自己这边拖了半寸，慢条斯理地磨起墨来。墨条在砚心转了两圈，发出细细的沙沙声，像谁在背后咬牙。
“你就不怕我换人？”
“换啊。”他头也没抬，“满汴京城会写这种缺德状子的，除了我，你找得出第二个？”
掌柜不吭声了。
窗外的风把灯笼吹得一晃。
他把毛笔在砚沿上舔了舔，忽然停住：“不过话说回来，这纸背面的暗印，你早就看见了吧？”
掌柜的手一顿。
“别装。”他嗤了一声，“你拿我当瞎子呢？”
"""


def test_alive_check_flags_stage_n_dead_zone():
    """阶段T：死区样张按新判据报出（口癖贴片 + 前300字太闷）；态度/情绪对白只入 metrics 不再告警。"""
    from server.services import gate_service as G

    r = G.run_alive_check(_stage_n_sample())
    assert r["ok"] is True and r["status"] == "checked"
    assert r["p0"] == 0 and r["p1"] == 0 and r["p2"] >= 2, r
    kinds = [i["kind"] for i in r["result"]]
    assert any("口癖贴片过密" in k for k in kinds), kinds
    assert any("前300字太闷" in k for k in kinds), kinds
    assert not any("态度词不足" in k for k in kinds), kinds
    assert not any("情绪对白不足" in k for k in kinds), kinds
    assert all(i["level"] == "P2" for i in r["result"])
    assert "exclaim_lo" not in r["metrics"]["thresholds"]
    assert r["metrics"]["thresholds"]["cliche_per_k_hi"] == 0.3
    # 诊断字段仍写进 metrics（中性参考，不再触发告警）
    assert r["metrics"]["attitude_per_k"] < 18
    assert r["metrics"]["emo_dialogue_ratio"] < 0.55
    assert r["metrics"]["voice_sample_hits"]["total"] == 0


def test_alive_check_passes_maoxing_chapter1_no_false_positive():
    from server.services import gate_service as G

    r = G.run_alive_check(_maoxing_ch1())
    assert r["ok"] is True and r["status"] == "checked"
    assert r["p1"] == 0 and r["result"] == [], r["result"]
    assert r["metrics"]["attitude_per_k"] >= 18
    assert r["metrics"]["emo_dialogue_ratio"] >= 0.55


def test_alive_check_passes_lively_sample():
    from server.services import gate_service as G

    r = G.run_alive_check(LIVE_SAMPLE)
    assert r["ok"] is True and r["status"] == "checked"
    assert r["p1"] == 0 and r["result"] == [], (r["result"], r["metrics"])


def test_alive_check_wired_into_run_all_as_p2_alert(tmp_path: Path):
    from server.services import gate_service as G

    bd = tmp_path / "书"
    (bd / "canon").mkdir(parents=True)
    (bd / "chapters").mkdir()
    (bd / "canon" / "characters.json").write_text('{"characters":[]}', encoding="utf-8")
    text = _stage_n_sample()
    r = G.run_all(text, "", bd, "书", baseline="", chapter=1)
    ac = r["results"]["alive_check"]
    assert ac["ok"] is True and ac["status"] == "checked"
    assert ac["p2"] >= 2 and ac["p1"] == 0 and ac["p0"] == 0
    assert r["checks"]["alive_check"] == "ok"
    issues = [i for i in G.collect_issues(r) if i["from"] == "alive_check"]
    assert len(issues) >= 2 and all(i["level"] == "P2" for i in issues)
    p1_from_issues = sum(1 for i in G.collect_issues(r) if i["level"] == "P1")
    assert r["level_summary"]["p1"] == p1_from_issues
    # alive_check 自身不再构成 P1 阻断；其他旧门禁若有 P1 仍照常阻断
    assert all(i.get("from") != "alive_check" or i["level"] == "P2"
               for i in G.collect_issues(r))


def test_quant_single_source_and_prompts_have_alive_rules():
    from server.prompting.registry import get_prompt, reload_prompts
    from server.prompting.style_library import QUANT, WRITER_LIMITS, render_style_contract

    reload_prompts()
    # 阶段R：叙述地板松绑（flip≥1/cost≥1/voice≥2/idle≥2；voice 不再每场必有）
    assert QUANT["reasoning_flips_lo"] == 1
    assert QUANT["cost_paras_lo"] == 1
    assert QUANT["voice_beats_lo"] == 2 and QUANT["voice_beats_hi"] == 5
    assert QUANT["voice_beats_per_scene"] == 0
    assert QUANT["idle_beats_lo"] == 2
    assert QUANT["deai_attitude_per_k_lo"] == 18.0  # DEPRECATED 字段保留兼容，不再参与告警
    assert QUANT["deai_emo_dialogue_ratio_lo"] == 0.55  # DEPRECATED 字段保留兼容
    assert QUANT["deai_cliche_per_k_hi"] == 0.3  # 阶段T 新判据：口癖贴片密度告警线
    # 阶段Q（方案3）：写手 prompt 只保留 4 条交付硬线；deai_* 只留 gate/deai_service 告警
    assert WRITER_LIMITS == {
        "chapter_words": (2200, 2800),
        "dialogue_han_min": 900,
        "para_longest": 120,
        "exclamation_max": 2,
    }
    contract = render_style_contract("冷峻")
    assert "活气契约" not in contract
    assert "态度词/千字 ≥ 18" not in contract
    assert "情绪对白占比 ≥ 55%" not in contract
    assert "全章 2 个" not in contract
    assert "voice" not in contract and "3–5 条" not in contract
    assert "旁白每 100 字至少落 1 处" not in contract
    assert "交付硬线（写手只记这 4 条）" in contract
    assert "2200–2800 个汉字" in contract and "≥900 个" in contract
    assert "≤120 个汉字" in contract and "≤2 个" in contract
    # 冷峻风格不得再把人物写成不直说情绪的木头（阶段O首跑发现的实际冲突）
    assert "人物不直说情绪" not in contract
    assert "带态度的反问" in contract

    cast = get_prompt("book_cast")
    assert int(cast.version) >= 9
    assert "活人要求" in cast.body and "脾气钩子" in cast.body
    assert "生计口气" in cast.body  # 阶段T：角色卡必须写一句生计口气
    assert "冷硬克制，像在算账，报价先于抱怨" in cast.body  # 作为禁用模板被写进 prompt
    assert "像寒夜清点货单" in cast.body  # 同义冷硬模板也不许换皮
    # 阶段R：活气量化不再进角色卡/prompt；改为脾气钩子+自称不得撞车
    assert "≥55%" not in cast.body
    assert "自称与口头禅不得撞车" in cast.body
    assert "至少 1 句带态度" in cast.body

    narration = get_prompt("scene_narration")
    assert narration.version == "4"
    assert "全章地板（不是每场配额）" in narration.body
    assert "`flip ≥1`、`cost ≥1`、`voice ≥2`、`idle ≥2`" in narration.body
    assert "voice 不再硬性每场 1 条" in narration.body and "idle" in narration.body
    composer = get_prompt("scene_composer")
    assert composer.version == "16"
    assert "`[voice]` 必须落进正文" in composer.body
    assert "照角色卡的生计口气写对白" in composer.body  # 阶段T
    assert "活气量化" not in composer.body
    assert "态度词/千字" not in composer.body
    assert "情绪对白" not in composer.body
    assert "旁白每 100 字至少 1 处" not in composer.body
    assert "感叹号全章 **2 个**" not in composer.body
    assert "交付硬线（只保留这 4 条，改稿时也只按这 4 条自查）" in composer.body


def test_parse_voice_beat_and_voice_guide_has_attitude_sample():
    from server.services import scene_sim_service as S

    beats = S._parse_narration_beats(
        '[{"type":"voice","text":"好家伙，这砚台比他的脸还干净。"},'
        '{"type":"idle","text":"窗外有人咳了一声。"},'
        '{"type":"reasoning","text":"先当是翻错页；再一想锁没动。","flip":true}]'
    )
    assert beats and beats[0]["type"] == "voice"
    assert beats[1]["type"] == "idle"
    assert beats[2]["type"] == "reasoning" and beats[2]["flip"] is True
    rendered = S._narration_text([{"scene_index": 1, "title": "对账", "beats": beats}])
    assert "[voice]" in rendered and "必须落进正文" in rendered
    assert "[idle]" in rendered and "闲笔" in rendered

    guide = S._voice_guide({
        "voice": "句长中位4–9字；口头禅「按规矩来」；脾气钩子「嘴硬心软」。",
        "voice_samples": ["账是账。", "你当这是打发叫花子呢？", "先把数摆平。"],
    })
    assert "态度样本" in guide and "打发叫花子" in guide

    # 4 条上限的旧测试结构仍只保留白名单类型；voice 现已纳入白名单
    assert S._parse_narration_beats('[{"type":"bogus","text":"x"}]') == []
