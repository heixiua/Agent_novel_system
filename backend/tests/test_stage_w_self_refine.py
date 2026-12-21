# -*- coding: utf-8 -*-
"""阶段W 单测：无状态 API 上的会话级 self-refine（多轮 messages 含真实上一稿）。"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _ctx() -> dict:
    return {"parts": [
        {"label": "章纲卡（写手指令）", "text": "## 一、本章必发生的 3 件事\n1. 钟守仁当面报价目拖三天。\n"},
        {"label": "卷纲（第1卷目标与弧表）", "text": "能力规则：每夜整点只敲「一账」，被敲中者「次日必忘」。"},
        {"label": "出场人物声纹", "text": "- 钟守仁：口头禅「这个嘛」；生计口气「靠修表吃口薄利」。"},
        {"label": "文风指纹", "text": "短句，算盘响。"},
        {"label": "口径表（硬约束）", "text": "正文 2200–2800 汉字。"},
    ]}


def _chat_factory(outputs: list, calls: list):
    seq = list(outputs)

    def chat_fn(role, messages, **kw):
        calls.append({"role": role, "messages": [dict(m) for m in messages], "kw": kw})
        out = seq.pop(0)
        if isinstance(out, dict):
            return out
        return {"ok": True, "text": out, "model": "fake-model", "tier_used": "fake"}

    return chat_fn


DRAFT1 = "钟守仁把抹布往柜上一搭。\n\n“老板您先坐稳。”\n\n周魁把借条摊在玻璃上。"
REVIEW1 = (
    "【自审清单】\n1. 复述：「把抹布往柜上一搭」与下文动作重复。\n2. 章末没钩子：停在「摊在玻璃上」。\n"
    "3. 规则写糊：没出现「一账」。\n\n【正文】\n"
    "钟守仁把抹布按下。\n\n“老板，价目先报：三针表十五。”\n\n“我周魁只认纸。”\n\n"
    "当夜座钟敲了一下——一账只敲一夜。他听见下一遍，是自己的名字。"
)
REVIEW2 = (
    "【自审清单】\n1. 节拍没落地：voice 没落。\n\n【正文】\n"
    "钟守仁把抹布按下。\n\n“老板，三针表十五，您记着。”\n\n“我周魁只认纸。”\n\n"
    "当夜座钟敲了一下——一账只敲一夜。他攥紧了字条，听见下一遍是自己的名字。"
)


# ---------------------------------------------------------------- W1 prompt 注册制

def test_w1_prompts_registered_and_vars():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    rev = get_prompt("chapter_self_review")
    assert rev.role == "writer"
    assert rev.version == "2"  # 阶段Y2：v1→v2 加通用口语贴片（AI_CLICHE_PHRASES）自审条
    assert set(rev.vars) == {"draft", "issues", "must_not_say", "numbers", "chapter_card", "word_target"}
    for s in ("先读", "列问题", "整章重写", "不许逐句 patch", "【正文】", "不许新增",
              "通用口语贴片", "AI_CLICHE_PHRASES", "好家伙"):  # 阶段Y2
        assert s in rev.body, s
    dr = get_prompt("chapter_self_draft")
    assert dr.role == "writer"
    assert {"chapter_card", "context", "voices", "style_name", "tone", "numbers", "target_words"} <= set(dr.vars)


def test_w1_prompt_render_requires_all_vars():
    from server.prompting.registry import get_prompt

    rev = get_prompt("chapter_self_review")
    txt = rev.render(draft="稿子", issues="（无）", must_not_say="谁在钟上", numbers="- 全章汉字：10",
                     chapter_card="卡", word_target="2200–2800 个汉字")
    assert "稿子" in txt and "谁在钟上" in txt and "2200–2800 个汉字" in txt
    with pytest.raises(KeyError):
        rev.render(draft="稿子")


# ---------------------------------------------------------------- W1 多轮 messages

def test_w1_round2_messages_contain_real_assistant_draft(tmp_path):
    from server.services.self_refine_service import refine_chapter

    calls: list = []
    chat_fn = _chat_factory([DRAFT1, REVIEW1], calls)
    res = refine_chapter("", _ctx(), None, model="m", rounds=1, chapter=1, chat_fn=chat_fn,
                         book_dir=None, style_name="fanqie_dialian")
    assert res["ok"] is True
    assert res["written_to_disk"] is False
    assert len(calls) == 2 and res["refine_rounds"] == 1
    # 第 1 轮：单条 user 初写 prompt（章纲+context+口气+字数）
    m1 = calls[0]["messages"]
    assert [x["role"] for x in m1] == ["user"]
    for s in ("章纲卡", "钟守仁当面报价目拖三天", "能力规则", "生计口气", "2200–2800"):
        assert s in m1[0]["content"], s
    assert "文风指纹" not in m1[0]["content"].split("## 二、")[1].split("## 三、")[0]  # 文风指纹不进 context 摘要
    # 第 2 轮：user 初写 → assistant 上一轮真实输出 → user 自审指令
    m2 = calls[1]["messages"]
    assert [x["role"] for x in m2] == ["user", "assistant", "user"]
    assert m2[0]["content"] == m1[0]["content"]
    assert m2[1] == {"role": "assistant", "content": DRAFT1}
    assert "【自审清单】" in m2[2]["content"] and "整章重写" in m2[2]["content"]
    assert DRAFT1 in m2[2]["content"]  # {draft} 全文
    c2 = res["calls"][1]
    assert c2["assistant_echo_equals_prev"] is True
    assert c2["assistant_sha256"] == res["drafts"][0]["sha256"]
    assert c2["split_ok"] is True and "复述" in c2["review_notes"]
    # 第 2 轮产物是【正文】之后的部分（不含自审清单）
    assert res["final_text"].startswith("钟守仁把抹布按下。")
    assert "自审" not in res["final_text"]
    assert res["drafts"][1]["sha256"] == c2["sha256"] != res["drafts"][0]["sha256"]
    # 没写任何文件（不自动写盘）
    assert list(tmp_path.iterdir()) == []


def test_w1_issues_injected_round3(tmp_path):
    from server.services.self_refine_service import refine_chapter

    calls: list = []
    chat_fn = _chat_factory([DRAFT1, REVIEW1, REVIEW2], calls)
    issues = [{"level": "P1", "kind": "节拍未落地·voice（活气槽，必写）",
               "detail": "第2场第5条 voice 未落进正文", "hint": "把关键短语写进正文"}]
    res = refine_chapter("", _ctx(), issues, model="m", rounds=2, chapter=1, chat_fn=chat_fn)
    assert res["ok"] is True and len(calls) == 3 and res["refine_rounds"] == 2
    m2 = calls[1]["messages"]
    assert "（无）" in m2[2]["content"].split("## 五、")[1].split("## 六、")[0]  # 第 2 轮 issues=（无）
    m3 = calls[2]["messages"]
    assert [x["role"] for x in m3] == ["user", "assistant", "user", "assistant", "user"]
    # 第 3 轮的 assistant 是第 2 轮的**真实输出**（raw，含【自审清单】锚点），不是拼的
    assert m3[3] == {"role": "assistant", "content": REVIEW1}
    assert res["calls"][2]["assistant_echo_equals_prev"] is True
    assert res["calls"][2]["stage"] == "issues_fix"
    u3 = m3[4]["content"]
    assert "节拍未落地·voice" in u3 and "第2场第5条" in u3 and "把关键短语写进正文" in u3
    assert "钟守仁把抹布按下。" in u3  # 第 3 轮 draft = 第 2 轮正文
    assert res["final_text"].startswith("钟守仁把抹布按下。")
    assert "听见下一遍是自己的名字" in res["final_text"]
    assert len(res["drafts"]) == 3
    ranks = [c["round"] for c in res["calls"] if c.get("stage") in ("self_review", "issues_fix")]
    assert ranks == [2, 3]


def test_w1_gate_fn_computes_issues_on_current_draft():
    from server.services.self_refine_service import refine_chapter

    seen: list = []

    def gate_fn(text: str):
        seen.append(text)
        return [{"level": "P2", "kind": "声纹·自称超配额", "detail": f"自称超限（字数 {len(text)}）"}]

    calls: list = []
    chat_fn = _chat_factory([DRAFT1, REVIEW1, REVIEW2], calls)
    res = refine_chapter("", _ctx(), None, rounds=2, chat_fn=chat_fn, gate_fn=gate_fn)
    assert res["ok"] is True and len(seen) == 1
    assert seen[0].startswith("钟守仁把抹布按下。")  # 对第 2 轮重写稿现算，不是对初稿
    assert "声纹·自称超配额" in calls[2]["messages"][-1]["content"]
    assert "自称超限" in calls[2]["messages"][-1]["content"]


def test_w1_no_issues_skips_round3():
    from server.services.self_refine_service import refine_chapter

    calls: list = []
    chat_fn = _chat_factory([DRAFT1, REVIEW1], calls)
    res = refine_chapter("", _ctx(), None, rounds=2, chat_fn=chat_fn, gate_fn=lambda t: [])
    assert res["ok"] is True and len(calls) == 2
    assert res["refine_rounds"] == 1
    assert any(c.get("skipped") for c in res["calls"])


def test_w1_provided_draft_skips_initial_call():
    from server.services.self_refine_service import refine_chapter

    calls: list = []
    chat_fn = _chat_factory([REVIEW1], calls)
    res = refine_chapter(DRAFT1, _ctx(), None, rounds=1, chat_fn=chat_fn)
    assert res["ok"] is True and len(calls) == 1
    m = calls[0]["messages"]
    assert [x["role"] for x in m] == ["user", "assistant", "user"]
    assert m[1] == {"role": "assistant", "content": DRAFT1}
    assert res["calls"][1]["assistant_echo_equals_prev"] is True
    assert res["drafts"][0]["skipped_llm"] is True and res["drafts"][0]["stage"] == "provided_draft"


def test_w1_failure_empty_and_cancel():
    from server.services.self_refine_service import refine_chapter

    # 初写失败
    r = refine_chapter("", _ctx(), None, rounds=1, chat_fn=_chat_factory([{"ok": False, "error": "boom"}], []))
    assert r["ok"] is False and "boom" in r["error"] and r["drafts"] == []
    # 初写空文本
    r = refine_chapter("", _ctx(), None, rounds=1, chat_fn=_chat_factory(["   "], []))
    assert r["ok"] is False and "空文本" in r["error"]
    # 第 2 轮失败：保留上一稿，partial_error
    r = refine_chapter("", _ctx(), None, rounds=1,
                       chat_fn=_chat_factory([DRAFT1, {"ok": False, "error": "net down"}], []))
    assert r["ok"] is True and r["final_text"] == DRAFT1 and "net down" in r.get("partial_error", "")
    # 取消
    r = refine_chapter("", _ctx(), None, rounds=1, chat_fn=_chat_factory([], []),
                       cancel_check=lambda: True)
    assert r["ok"] is False and r["cancelled"] is True


def test_w1_split_review_output_and_format_helpers():
    from server.services.self_refine_service import _numbers_text, format_issues, split_review_output

    notes, body, ok = split_review_output("【自审清单】\n1. x\n\n【正文】\n=====\n正文第一段。\n\n第二段。")
    assert ok is True and "1. x" in notes and body.startswith("正文第一段")
    notes, body, ok = split_review_output("没有标记的整段文字。")
    assert ok is False and body == "没有标记的整段文字。" and notes == ""
    assert split_review_output("") == ("", "", False)
    s = format_issues([{"level": "P1", "kind": "K", "detail": "D", "hint": "H"}, "纯字符串"])
    assert "[P1] K：D（改法：H）" in s and "1." in s and "2. 纯字符串" in s and format_issues([]) == "（无）"
    n = _numbers_text("钟守仁说：“老板，十五。”他笑了。")
    assert "全章汉字" in n and "对白汉字" in n and "口癖贴片" in n


def test_w1_not_wired_into_default_chain():
    """双轨并存：默认一键开书 / 下一章 / scene_sim 不得引用 self_refine。

    阶段Y1 起 self_refine 作为**可选端点**接进 routers/self_refine.py（app.py 只挂路由）；
    阶段AJ 起默认链 production_generation_core.py 在统稿开关下引用 refine_chapter（review_prompt 仅 chapter_unify）；
    允许清单：服务本体 / 可选端点 / app 路由挂载 / 默认链统稿接入四处，其余 server 代码一律不得出现。
    """
    server_dir = ROOT / "backend" / "server"
    hits = []
    for p in server_dir.rglob("*.py"):
        if p.name in ("self_refine_service.py", "self_refine.py", "app.py", "production_generation_core.py"):
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "self_refine" in txt or "refine_chapter" in txt and "def refine_chapter" not in txt:
            hits.append(str(p.relative_to(ROOT)))
    assert hits == [], hits
    for rel in ("backend/server/services/book_bootstrap_service.py",
                "backend/server/services/scene_sim_service.py",
                "backend/server/routers/production.py",
                "backend/server/routers/chapters.py"):
        src = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        assert "self_refine" not in src and "chapter_self_review" not in src and "self-refine" not in src, rel
    # 阶段AJ：默认链只许接 chapter_unify 统稿（不接自审/精修端点，不带 chapter_self_review）
    core = (ROOT / "backend/server/routers/production_generation_core.py").read_text(encoding="utf-8", errors="ignore")
    assert "chapter_self_review" not in core and "self-refine" not in core
    assert "self_refine_service.refine_chapter(" in core
    assert "review_prompt_id=self_refine_service.UNIFY_PROMPT_ID" in core
    assert "chapter_unify_enabled" in core
    assert re.search(r"def refine_chapter\(", (server_dir / "services" / "self_refine_service.py").read_text(encoding="utf-8"))
    # 可选端点确实接上了 refine_chapter（阶段Y1）
    ep = (server_dir / "routers" / "self_refine.py").read_text(encoding="utf-8")
    assert "refine_chapter(" in ep and "/self-refine" in ep