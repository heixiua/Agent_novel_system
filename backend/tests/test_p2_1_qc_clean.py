"""P2-1 补修：质检 why/fix/summary 结论化清洗（动词表补齐 + 300 字硬上限）。

- T-A：真实 raw fixture（第九轮 agnes-3.0-flash 返回，不依赖网络）。
- 单元：新增动词组合、正文主语不误伤、纯元话语兜底、300/301 边界。
- T-B：真实模型回归（无 Key skip；本轮带 Key 实跑，证据落 logs/p2_1_real_model.json）。

测试模块只在函数内 import lib.*/server.*（见 conftest 隔离约束，防固化到真实库）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "p2_1_qc_real_r9.json"
ROOT = Path(__file__).resolve().parent.parent.parent

# 验收口径里必须为 0 的元话语标记
META_MARKERS = (
    "让我们", "让我", "重读", "复读", "回看", "回溯", "对照", "等等",
    "实际上", "事实上", "说白了", "老实说",
)


def _markers(text: str) -> list[str]:
    return [m for m in META_MARKERS if m in (text or "")]


# ---------- T-A：真实 raw fixture（确定性，不打网络） ----------

def test_p2_1_fixture_real_r9_why_is_conclusion_only(monkeypatch):
    from server.services import llm_service as L

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    raw = fixture["raw_text"]
    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": raw, "model": fixture["model"], "degraded": False,
    })

    r = L.check_chapter({}, "R8 第1章草稿（fixture 回归）")
    assert r["ok"] is True, r.get("error")
    assert r["p1_count"] == fixture["expected"]["p1_count"] == 1

    raw_obj = json.loads(raw)
    why0 = r["issues"][0]["why"]
    # 1888 字推理 → 结论化，≤300、0 标记、不是兜底、结论仍可读
    assert len(why0) <= 300, len(why0)
    assert _markers(why0) == [], why0
    assert why0 != L._QC_FALLBACK
    assert ("名字" in why0 or "姓名" in why0) and "备注" in why0, why0

    # level / quote 不被清洗改动
    assert r["issues"][0]["level"] == raw_obj["issues"][0]["level"] == "P1"
    assert r["issues"][0]["quote"] == raw_obj["issues"][0]["quote"]

    for issue in r["issues"]:
        for field in ("why", "fix"):
            assert len(issue[field]) <= 300, (field, issue[field])
            assert _markers(issue[field]) == [], (field, issue[field])
    assert len(r["summary"]) <= 300
    assert _markers(r["summary"]) == [], r["summary"]


# ---------- 单元：动词组合 / 主语保护 / 兜底 / 边界 ----------

def test_p2_1_new_meta_verb_combinations_stripped():
    from server.services import llm_service as L

    cases = {
        "让我们重读章纲：名册上被改的是备注栏，不是姓名。": ["备注栏", "姓名"],
        "让我再看一遍原文，状态备注被同色墨水改过。": ["状态备注"],
        "我再仔细回看原文，结尾没有收束。": ["结尾没有收束"],
        "我们应该重新核对一下时间节点后再落笔。": ["时间节点"],
        "我们对照原稿，沈砚川的状态栏被篡改。": ["状态栏", "篡改"],
    }
    for src, must in cases.items():
        out = L._clean_qc_text(src)
        assert _markers(out) == [], (src, out)
        for m in must:
            assert m in out, (src, out)


def test_p2_1_body_subject_we_is_not_deleted():
    from server.services import llm_service as L

    out = L._clean_qc_text("我们走进档案馆，查阅了1998年的船员名册。")
    assert out.startswith("我们走进档案馆"), out


def test_p2_1_bare_kan_does_not_eat_body():
    """独立复核补丁：裸「看」不得吃掉正文组合（看到/看见/看清…）。"""
    from server.services import llm_service as L

    body_cases = {
        "我们看到了涂改痕迹，备注栏被篡改。": ("我们看到了", "备注栏被篡改"),
        "我们看到名册上的备注被改成了弃船逃生未归。": ("我们看到名册上", "备注被改成了弃船逃生未归"),
    }
    for src, (prefix, must) in body_cases.items():
        out = L._clean_qc_text(src)
        assert out.startswith(prefix), (src, out)
        assert must in out, (src, out)
        assert _markers(out) == [], (src, out)

    # 裸「看」的元话语形态仍要清洗：看一遍/看章纲：…
    meta_cases = {
        "让我再看一遍原文，状态备注被同色墨水改过。": ["状态备注"],
        "让我们看章纲：姓名保留，备注被改。": ["姓名保留", "备注被改"],
    }
    for src, must in meta_cases.items():
        out = L._clean_qc_text(src)
        assert _markers(out) == [], (src, out)
        for m in must:
            assert m in out, (src, out)


def test_p2_1_short_conclusion_with_quotes_is_not_cut_to_closer():
    """夜抄17 实测：短 why 被“取最后一句”截成 `”`，P1 原因不可读。"""
    from server.services import llm_service as L

    why = "裴照的硬规则是每句必带称谓，此句无称谓；类似还有“第三份，宋问花那份。”"
    fix = "给裴照这几句补上称谓，如“今夜三份，沈书吏。誊完了吗。”"
    assert L._clean_qc_text(why) == why
    assert L._clean_qc_text(fix) == fix


def test_p2_1_pure_meta_falls_back_without_original():
    from server.services import llm_service as L

    for src in ("让我想想。", "让我们重读章纲。", "实际上。"):
        out = L._clean_qc_text(src)
        assert out == L._QC_FALLBACK, (src, out)
        assert src not in out


def test_p2_1_length_boundary_300_and_301():
    from server.services import llm_service as L

    s300 = "章" * 299 + "。"
    assert len(s300) == 300
    out300 = L._clean_qc_text(s300)
    assert len(out300) == 300, out300
    assert out300.endswith("。"), out300

    s301 = "章" * 301
    out301 = L._clean_qc_text(s301)
    assert len(out301) <= 300
    assert not out301.rstrip().endswith(("，", "、", "；", "：", ":", ","))

    # 带逗号边界：301 字应在逗号处截断，不切半句
    parts = ["短句内容。"] * 30
    joined = "，".join(parts)
    if len(joined) > 300:
        out = L._clean_qc_text(joined)
        assert len(out) <= 300
        assert not out.rstrip().endswith(("，", "、", "；", "：", ":", ","))


# ---------- T-B：真实模型回归（无 Key skip） ----------

def test_p2_1_real_model_qc_why_is_conclusion_only():
    from server.services import llm_service as L

    # 真实模型集成测试不能绑死默认 CI：Agnes 域名在部分网络被按域名 reset，
    # 会把“上游不可达”误报成产品失败。默认只跑确定性用例；
    # 手动验收时设 RUN_REAL_MODEL_TESTS=1 再跑。
    if os.environ.get("RUN_REAL_MODEL_TESTS") != "1":
        pytest.skip("真实模型集成测试默认跳过；设 RUN_REAL_MODEL_TESTS=1 启用")

    env = L._load_env()
    if not env.get("AGNES_API_KEY"):
        pytest.skip("未配置 AGNES_API_KEY，真实模型回归跳过")

    # 素材：R8 第1章正文 + 第01章纲卡（归档真源，只读）
    base = ROOT / "_archive/e2e_20261206/_e2e_demo_round8_20261206/data/E7_0到1_夜航档案"
    chapter = base / "chapters" / "第01章.md"
    outline = base / "outlines" / "第01章.md"
    if not (chapter.is_file() and outline.is_file()):
        pytest.skip("R8 素材归档缺失")

    ctx = {"parts": [
        {"label": "章纲卡", "text": outline.read_text(encoding="utf-8")},
        {"label": "声纹", "text": "（无）"},
        {"label": "口径表", "text": "（无）"},
    ]}
    r = L.check_chapter(
        ctx, chapter.read_text(encoding="utf-8"), model="agnes-3.0-flash",
    )
    assert r["ok"] is True, r.get("error")

    p1 = [i for i in r["issues"] if str(i.get("level", "")).upper() == "P1"]
    assert r["p1_count"] == len(p1), (r["p1_count"], len(p1))

    for issue in r["issues"]:
        for field in ("why", "fix"):
            assert len(issue[field]) <= 300, (field, issue[field])
            assert _markers(issue[field]) == [], (field, issue[field])
    assert len(r["summary"]) <= 300
    assert _markers(r["summary"]) == [], r["summary"]

    report = {
        "model": r.get("model"),
        "why_len": [len(i["why"]) for i in r["issues"]],
        "fix_len": [len(i["fix"]) for i in r["issues"]],
        "summary_len": len(r["summary"]),
        "markers": {i["why"]: _markers(i["why"]) for i in r["issues"]},
        "why_preview": [i["why"][:80] for i in r["issues"]],
        "p1_count": r["p1_count"],
        "issue_count": len(r["issues"]),
    }
    report_path = Path(os.environ.get(
        "MOAN_P2_1_REPORT",
        ROOT / "_archive/e2e_20261206/_e2e_fix_p2_1_20261206/logs/p2_1_real_model.json",
    ))
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n",
    )
