"""阶段AF 单测：world 后置一致性 4 类前置校验 + 定点 correction + 只重跑 world / 只重跑越界段。

全部离线（fake gen / fake chat），不调任何模型。模块级不 import lib.* / server.*，只在函数内 import。
"""
from __future__ import annotations

import json
import re
from types import SimpleNamespace

CC = 40
ARC_OK = "### 弧1：甲（第1–14章）\n- 弧内节拍：开局\n### 弧2：乙（第15–40章）\n- 弧内节拍：收束"
OUTLINE_OK = "## 一、一句话卖点\n小人物在第40章翻盘。"


def _pkg(arc_md=ARC_OK, outline_md=OUTLINE_OK, volume_md=""):
    return {
        "worldview_md": "## 一、力量体系\n旧街区", "canon_md": "| 类别 | 口径 |\n|---|---|\n| 纪年 | 安平 |",
        "outline_md": outline_md, "arc_md": arc_md, "volume_md": volume_md,
    }


def _run_world(bad_pkg, good_pkg, cc=CC):
    """模拟 world 节点：node_runner.run_node_with_retry + 真校验/真纠偏；另设 core 计数证明不重跑整链。"""
    from server.services.book_bootstrap_service import (
        _validate_world_consistency, _world_consistency_error, _world_retry_correction,
    )
    from server.services.node_runner import run_node_with_retry

    calls: list[dict] = []
    retries: list[dict] = []
    core_runs: list[int] = []

    def gen(attempt, correction):
        calls.append({"attempt": attempt, "correction": correction})
        return bad_pkg if attempt == 1 else good_pkg

    def validate(pkg):
        issues = _validate_world_consistency(pkg, cc)
        if issues:
            raise _world_consistency_error(issues)
        return pkg

    # core 是上游节点：world 重试时它不应再被调用
    core_runs.append(1)
    out, attempts = run_node_with_retry(
        "world", gen, validate,
        correction_fn=lambda e, raw, a: _world_retry_correction(e, "首页预览：<<<世界观设定>>>", cc),
        on_retry=retries.append,
    )
    return {"out": out, "attempts": attempts, "calls": calls, "retries": retries, "core_runs": core_runs}


def test_arc_range_invalid_world_precheck_and_correction():
    """arc_range_invalid：弧2 写到第44章（>40）→ world 节点校验抓到 + correction 带弧号/章界/允许范围；只重跑 world。"""
    from server.services.book_bootstrap_service import _validate_world_consistency, _world_consistency_correction

    bad = _pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第15–44章）")
    issues = _validate_world_consistency(bad, CC)
    assert [i["code"] for i in issues] == ["arc_range_invalid"]
    assert issues[0]["detail"] == {"arc": 2, "start": 15, "end": 44}

    r = _run_world(bad, _pkg())
    assert r["calls"] and [c["attempt"] for c in r["calls"]] == [1, 2], "只重跑 world 节点一次"
    assert r["core_runs"] == [1], "上游 core 不重跑"
    assert r["attempts"] == 2 and r["out"] == _pkg()
    assert r["calls"][0]["correction"] == "" and r["calls"][1]["correction"], "第 2 次带 correction"
    corr = r["calls"][1]["correction"]
    assert "弧2 章界须在 1..40" in corr
    assert "你写的 15–44 越界" in corr
    assert "改成 1..40 内" in corr
    assert "### 弧N：弧名（第X–Y章）" in corr and "卷弧格式示例" in corr
    assert "上次输出前 200 字：首页预览" in corr
    # 直接调构造器一致
    assert _world_consistency_correction(issues, CC, "x").splitlines()[1].startswith("- 弧2 章界须在 1..40")
    # 重试审计：node=world / attempt=1 / 报 P1 arc_range_invalid
    assert len(r["retries"]) == 1
    rec = r["retries"][0]
    assert rec["node"] == "world" and rec["attempt"] == 1
    assert "[P1][arc_range_invalid]" in rec["error"]


def test_arc_chapter_gap_world_precheck_and_correction():
    """arc_chapter_gap：弧间缺 15–17 与末尾缺 39–40 都被 world 校验抓到，correction 给缺章区间与覆盖要求。"""
    from server.services.book_bootstrap_service import _validate_world_consistency, _world_consistency_correction

    # 弧间缺章：弧1 1–14、弧2 从 18 起 → 缺 15–17
    bad = _pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第18–40章）")
    issues = _validate_world_consistency(bad, CC)
    assert [i["code"] for i in issues] == ["arc_chapter_gap"]
    assert issues[0]["detail"] == {"from": 15, "to": 17, "next_arc": 2}
    r = _run_world(bad, _pkg())
    assert [c["attempt"] for c in r["calls"]] == [1, 2] and r["core_runs"] == [1]
    corr = r["calls"][1]["correction"]
    assert "卷弧须从第1章连续覆盖到第40章，缺第 15–17 章（弧2从第18章起）" in corr
    assert "把该弧起点改成第15章" in corr
    assert "卷弧格式示例" in corr and len(r["retries"]) == 1
    assert "[P1][arc_chapter_gap]" in r["retries"][0]["error"]

    # 末尾缺章：只覆盖到 38 → 缺 39–40
    tail = _pkg(arc_md="### 弧1：甲（第1–20章）\n### 弧2：乙（第21–38章）")
    iss2 = _validate_world_consistency(tail, CC)
    assert len(iss2) == 1 and iss2[0]["code"] == "arc_chapter_gap"
    assert iss2[0]["detail"] == {"from": 39, "to": 40}
    c2 = _world_consistency_correction(iss2, CC)
    assert "缺第 39–40 章（只覆盖到第38章）" in c2
    assert "把最后一弧的终点延到第40章" in c2


def test_arc_chapter_overlap_world_precheck_and_correction():
    """arc_chapter_overlap：弧2 从第12章起与弧1(1–14)重叠 → world 校验抓到 + correction 点名弧2/12–14/改首尾相接。"""
    from server.services.book_bootstrap_service import _validate_world_consistency

    bad = _pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第12–40章）")
    issues = _validate_world_consistency(bad, CC)
    assert [i["code"] for i in issues] == ["arc_chapter_overlap"]
    assert issues[0]["detail"] == {"from": 12, "to": 14, "arc": 2}
    r = _run_world(bad, _pkg())
    assert [c["attempt"] for c in r["calls"]] == [1, 2] and r["core_runs"] == [1]
    corr = r["calls"][1]["correction"]
    assert "弧2 与前一弧在第 12–14 章重叠" in corr
    assert "改首尾相接" in corr and "上一弧终点+1" in corr
    assert "卷弧格式示例" in corr
    assert len(r["retries"]) == 1 and "[P1][arc_chapter_overlap]" in r["retries"][0]["error"]


def test_chapter_out_of_range_outline_and_volume_world_precheck():
    """chapter_out_of_range：总纲第41/88章 + 卷纲第41章 → world 校验分别抓到，correction 列来源/章号/1..40；只重跑 world。"""
    # 总纲越界
    bad_o = _pkg(outline_md=OUTLINE_OK + "\n后续卷第41章起，第88章收尾。")
    r = _run_world(bad_o, _pkg())
    assert [c["attempt"] for c in r["calls"]] == [1, 2] and r["core_runs"] == [1]
    corr = r["calls"][1]["correction"]
    assert "总纲出现第41章、第88章超出 1..40，改成范围内章号（1..40）" in corr
    assert "第N章" in corr and "后续卷的章号不要写进总纲/卷纲" in corr
    assert len(r["retries"]) == 1 and "[P1][chapter_out_of_range]" in r["retries"][0]["error"]

    # 卷纲（world_pkg.volume_md，兼容兜底块）越界
    bad_v = _pkg(volume_md="## 卷目标\n本卷到第40章收束，第41章必须收卷。\n## 弧表\n### 弧1：甲（第1–20章）\n### 弧2：乙（第21–40章）\n## 卷末变化\n账清。")
    r2 = _run_world(bad_v, _pkg())
    assert [c["attempt"] for c in r2["calls"]] == [1, 2] and r2["core_runs"] == [1]
    corr2 = r2["calls"][1]["correction"]
    assert "卷纲出现第41章超出 1..40，改成范围内章号（1..40）" in corr2
    assert len(r2["retries"]) == 1


def test_world_retry_correction_routes_issue_errors_and_fallback():
    """_world_retry_correction：带 issues 的走定点一致性纠偏；普通校验错仍走 _world_correction（缺字段/弧界）。"""
    from server.services.book_bootstrap_service import (
        _validate_world_consistency, _world_consistency_error, _world_retry_correction,
    )

    issues = _validate_world_consistency(_pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第15–44章）"), CC)
    c1 = _world_retry_correction(_world_consistency_error(issues), "abc", CC)
    assert "弧2 章界须在 1..40" in c1

    c2 = _world_retry_correction(ValueError("模型输出缺字段：arc_md"), "<<<世界观设定>>>\n…", CC)
    assert "<<<卷弧>>>" in c2 and "卷弧格式示例" in c2 and "上次输出前 200 字" in c2

    # 好材料 0 issues（不误报）
    assert _validate_world_consistency(_pkg(), CC) == []


def test_world_precheck_same_result_as_book_consistency_four_codes():
    """同口径：_validate_world_consistency 的 4 类 code/message 与后置 validate_book_consistency 逐字一致。"""
    from server.services.book_bootstrap_service import _validate_world_consistency
    from server.services.book_consistency import validate_book_consistency

    codes4 = {"arc_missing", "arc_range_invalid", "arc_chapter_gap", "arc_chapter_overlap", "chapter_out_of_range"}
    samples = [
        _pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第15–44章）"),
        _pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第18–40章）"),
        _pkg(arc_md="### 弧1：甲（第1–14章）\n### 弧2：乙（第12–40章）"),
        _pkg(arc_md="### 弧1：甲\n### 弧2：乙"),
        _pkg(outline_md=OUTLINE_OK + "\n第41章…", volume_md="第42章必须完成。"),
    ]
    for p in samples:
        pre = _validate_world_consistency(p, CC)
        post = validate_book_consistency(
            core={"protagonist": {"name": "甲"}, "characters": [{"name": "甲"}]},
            arc_md=p["arc_md"], outline_md=p["outline_md"], volume_md=p["volume_md"],
            chapter_count=CC,
        )
        post4 = [i for i in post["issues"] if i["code"] in codes4]
        assert [(i["code"], i["message"], i["source"]) for i in pre] == \
            [(i["code"], i["message"], i["source"]) for i in post4], p["arc_md"][:40]


def _volume_part_text(part: str, bad: bool = False) -> str:
    filler = "官署钱粮账册与工食银数字必须能当场算清。" * 60
    if part == "skeleton":
        rows = "\n".join(
            f"| {i} | 第{i}章必须完成一件具体事，涉及三斗米与二百一十文。 | 主线/{((i - 1) % 16) + 1:02d}（预告） |"
            for i in range(1, 41)
        )
        return (
            "# 第 1 卷卷纲\n\n## 〇、卷契约与对标回看\n卷契约：本卷末主角必须交出一本账。\n" + filler + "\n\n"
            "## 一、卷级核心问题（八项）\n1. 卷表面目标：谁要什么，谁在拦。\n" + filler + "\n\n"
            "## 二、卷内章位表（逐章一行）\n| 章 | 必须完成的事 | 线/节点 |\n|---|---|---|\n" + rows + "\n" + filler
        )
    headings = {
        "stage_design": "## 三、阶段设计（四阶段）",
        "interface": "## 四、卷纲→章纲接口（四块×九项）",
        "voices": "## 五、群像背景声音",
        "cards": "## 六、本卷严禁提前释放的底牌",
        "rules": "## 七、写手硬口径",
    }
    extra = "第41章必须收卷并把账交清。" if (bad and part == "interface") else ""
    return f"{headings[part]}\n\n本段正文。{extra}" + filler


def test_volume_6part_chapter_oob_repairs_only_offending_part(monkeypatch):
    """6 段卷纲：interface 写成第41章 → 合并机检定位到该段，只重跑 interface 段（带定点 correction），其余 5 段不重跑。"""
    from server.services import book_bootstrap_service as BBS
    from server.services.book_consistency import validate_book_consistency

    calls: list[str] = []
    prompts: list[str] = []
    retries: list[dict] = []
    state = {"interface": 0}

    def fake_chat(role, messages, **kw):
        prompt = messages[0]["content"]
        prompts.append(prompt)
        m = re.search(r"当前 part：`([a-z_]+)`", prompt)
        part = m.group(1) if m else ""
        calls.append(part)
        bad = False
        if part == "interface":
            state["interface"] += 1
            bad = state["interface"] == 1
        return {"ok": True, "text": _volume_part_text(part, bad=bad), "model": "fake-v4.1-flash"}

    monkeypatch.setattr(BBS.llm_service, "_chat", fake_chat)

    class Hooks:
        def cancelled(self):
            return False

        def progress(self, *a):
            pass

    book = SimpleNamespace(name="测试书", genre="都市异能", style="fanqie_dialian", target_words=100000)
    core = {"setting": "旧洗衣店", "protagonist": {"name": "陈守义"},
            "characters": [{"name": "陈守义"}],
            "chapter_seed": {"opening_event": "老滚筒敲出门牌号"}}
    world = {"worldview_md": "## 一、力量体系\n听机", "canon_md": "| 类别 | 口径 |",
             "outline_md": OUTLINE_OK, "arc_md": ARC_OK}

    info = BBS._generate_volume_outline(book, core, world, "契约", "一句话", "m", Hooks(),
                                        on_retry=retries.append)
    assert calls == ["skeleton", "stage_design", "interface", "voices", "cards", "rules", "interface"], \
        "只重跑越界的 interface 段，其余 5 段不重跑"
    assert "第41章" not in info["text"]
    # 第 7 次调用（interface 修复）的 prompt 带定点 correction + 上次输出
    repair_prompt = prompts[-1]
    assert "卷纲出现第41章超出 1..40，改成范围内章号（1..40）" in repair_prompt
    assert "第41章必须收卷" in repair_prompt and "上次输出不合格" in repair_prompt
    # 审计：stage=volume_outline.merged / attempt=3（初始 3 次用尽后触发修复）/ error 带 chapter_out_of_range
    assert len(retries) == 1
    rec = retries[0]
    assert rec["node"] == "world" and rec["stage"] == "volume_outline.merged"
    assert rec["attempt"] == BBS.node_retry_limit() + 1, "初始 1+limit 次尝试用尽后触发修复"
    assert "chapter_out_of_range" in rec["error"] and "卷纲出现第41章超出 1..40" in rec["correction"]
    # 修好后合并稿过同一后置一致性机检
    post = validate_book_consistency(core=core, arc_md="", outline_md=OUTLINE_OK,
                                     volume_md=info["text"], chapter_count=CC, check_arc=False)
    assert post["p1"] == []


def test_volume_6part_oob_exhausted_still_raises(monkeypatch):
    """6 段卷纲：所有修复次数都用完仍是第41章 → 抛原格式「卷纲一致性机检未通过」，不无限循环。"""
    from server.services import book_bootstrap_service as BBS

    calls: list[str] = []
    retries: list[dict] = []

    def fake_chat(role, messages, **kw):
        prompt = messages[0]["content"]
        m = re.search(r"当前 part：`([a-z_]+)`", prompt)
        part = m.group(1) if m else ""
        calls.append(part)
        return {"ok": True, "text": _volume_part_text(part, bad=(part == "interface")), "model": "fake"}

    monkeypatch.setattr(BBS.llm_service, "_chat", fake_chat)

    class Hooks:
        def cancelled(self):
            return False

        def progress(self, *a):
            pass

    book = SimpleNamespace(name="测试书", genre="都市异能", style="fanqie_dialian", target_words=100000)
    core = {"setting": "旧洗衣店", "protagonist": {"name": "陈守义"},
            "characters": [{"name": "陈守义"}], "chapter_seed": {"opening_event": "x"}}
    world = {"worldview_md": "x", "canon_md": "x", "outline_md": OUTLINE_OK, "arc_md": ARC_OK}
    try:
        BBS._generate_volume_outline(book, core, world, "契约", "一句话", "m", Hooks(), on_retry=retries.append)
    except ValueError as e:
        assert "卷纲一致性机检未通过" in str(e) and "chapter_out_of_range" in str(e)
    else:
        raise AssertionError("修复耗尽必须抛 ValueError")
    # 初始 6 次 + 2 轮修复（bootstrap_node_retries=2，每轮只重跑 interface）
    assert calls.count("interface") == 1 + 2
    assert calls.count("skeleton") == 1 and calls.count("rules") == 1
    assert len(retries) == 2 and all(r["stage"] == "volume_outline.merged" for r in retries)
    assert [r["attempt"] for r in retries] == [3, 6]