"""阶段 I2：书级一致性确定性机检测试。

四类反例必须被拦住（P1/P2），四类正例不报；prompt 约束与版本同步锁定。
注意：模块级不 import lib.* / server.*，只在测试函数内 import。
"""
from __future__ import annotations


def _arc_full(n: int = 40) -> str:
    # 5 弧均分 40 章：1-8 / 9-16 / 17-24 / 25-32 / 33-40
    step = n // 5
    lines = ["# 第 1 卷卷弧"]
    start = 1
    for i in range(1, 6):
        end = n if i == 5 else start + step - 1
        lines.append(f"### 弧{i}：第{i}弧（第{start}–{end}章）")
        lines.append("- 弧内节拍：抄供词、查缺页、核账册、对签名、落名字。")
        start = end + 1
    return "\n".join(lines)


def _table_rows(main_count: int, branch_count: int, payoff_chapters: set[int] | None = None) -> str:
    payoff_chapters = payoff_chapters or set()
    lines = ["| 章 | 必须完成的事 | 线/节点 |", "|---|---|---|"]
    main_i = 0
    branch_i = 0
    for ch in range(1, main_count + branch_count + 1):
        if ch <= main_count:
            main_i += 1
            node = f"主线/{main_i:02d}（阶段落点）"
        else:
            branch_i += 1
            node = f"支线某线/{branch_i:02d}（支线推进）"
        ev = "第{}章主角拿到一件具体物证。".format(ch)
        if ch in payoff_chapters:
            ev += "大兑现落地。"
        lines.append(f"| {ch} | {ev} | {node} |")
    return "\n".join(lines)


def _valid_volume(n: int = 40) -> str:
    # 40 章：10 主线 + 30 支线，9 处大兑现，间隔最大 5（符合 min_big_payoffs=9）
    payoffs = {1, 6, 11, 16, 21, 26, 31, 36, 40}
    rows = _table_rows(10, 30, payoffs)
    return (
        "# 第 1 卷卷纲\n\n"
        "## 〇、卷契约与对标回看\n"
        "本卷主线节点10个，支线节点30个，大兑现共9处，相邻两处大兑现间隔不超过5章。\n\n"
        "## 二、卷内章位表（逐章一行）\n"
        "这张表是落章顺序，不是章纲；逐章钩子、场面写法、对白交给章纲与正文。\n"
        + rows + "\n"
    )


def _core() -> dict:
    return {
        "protagonist": {"name": "沈砚"},
        "characters": [
            {"name": "沈砚"}, {"name": "崔季川"}, {"name": "徐九斤"},
            {"name": "门诚"}, {"name": "卜十三"}, {"name": "温照月"}, {"name": "赵崇山"},
        ],
    }


def _validate(**overrides):
    from server.services.book_consistency import validate_book_consistency

    kw = {
        "core": _core(),
        "arc_md": _arc_full(40),
        "outline_md": "## 四、卷结构\n卷末转折在第40章。\n",
        "volume_md": _valid_volume(40),
        "chapter_count": 40,
    }
    kw.update(overrides)
    return validate_book_consistency(**kw)


def test_positive_valid_materials_have_no_issues():
    report = _validate()
    assert report["ok"] is True
    assert report["p1"] == []
    assert report["p2"] == []
    stats = report["stats"]
    assert stats["actual_main_count"] == 10
    assert stats["actual_branch_count"] == 30
    assert stats["declared_main_count"] == 10
    assert stats["payoff_chapters"] == [1, 6, 11, 16, 21, 26, 31, 36, 40]
    assert max(g[2] for g in stats["payoff_gaps"]) == 5


def test_arc_gap_p1_and_overlap_p1():
    # 复验样本：40 章只写到 28 章
    broken = "\n".join([
        "# 第 1 卷卷弧",
        "### 弧1：第七张（第1–6章）", "### 弧2：未报之过（第7–12章）",
        "### 弧3：第七张署名（第13–18章）", "### 弧4：第四行（第19–24章）",
        "### 弧5：残（第25–28章）",
    ])
    report = _validate(arc_md=broken)
    assert report["ok"] is False
    gaps = [i for i in report["p1"] if i["code"] == "arc_chapter_gap"]
    assert gaps, "缺第29–40章必须报 P1"
    assert gaps[0]["detail"]["from"] == 29 and gaps[0]["detail"]["to"] == 40

    overlap = "\n".join([
        "# 第 1 卷卷弧",
        "### 弧1：一（第1–10章）", "### 弧2：二（第10–20章）",
        "### 弧3：三（第21–30章）", "### 弧4：四（第31–40章）",
    ])
    rep2 = _validate(arc_md=overlap)
    assert rep2["ok"] is False
    assert any(i["code"] == "arc_chapter_overlap" for i in rep2["p1"])


def test_chapter_out_of_range_p1():
    outline = "## 四、卷结构\n卷末转折在第40–43章。第43章前不许一次说尽。\n"
    report = _validate(outline_md=outline)
    assert report["ok"] is False
    hits = [i for i in report["p1"] if i["code"] == "chapter_out_of_range"]
    assert hits, "第43章超过本卷 40 章必须报 P1"
    assert hits[0]["source"] == "outline"
    assert hits[0]["detail"]["chapters"] == [43]

    volume = _valid_volume(40).replace("## 二、卷内章位表", "第43章前不许收。\n\n## 二、卷内章位表")
    rep2 = _validate(volume_md=volume)
    assert rep2["ok"] is False
    assert any(i["code"] == "chapter_out_of_range" and i["source"] == "volume" for i in rep2["p1"])


def test_volume_self_consistency_p1():
    # 复验样本：声明 40 主线 / 17 支线，表里实际 20 / 20；大兑现间隔 16→23 相隔 7 > 5
    rows = _table_rows(20, 20, {16, 23, 24, 40})
    volume = (
        "# 第 1 卷卷纲\n\n"
        "## 〇、卷契约与对标回看\n"
        "本卷主线节点四十个，支线节点十七个；大兑现共四处：第16章、第23章、第24章、第40章；"
        "相邻两处大兑现间隔不超过五章。\n\n"
        "## 二、卷内章位表（逐章一行）\n"
        "这张表是落章顺序，不是章纲。\n" + rows + "\n"
    )
    report = _validate(volume_md=volume)
    assert report["ok"] is False
    codes = {i["code"] for i in report["p1"]}
    assert "main_node_count_mismatch" in codes
    assert "branch_node_count_mismatch" in codes
    assert "payoff_gap_exceeded" in codes
    gap_issue = next(i for i in report["p1"] if i["code"] == "payoff_gap_exceeded")
    assert gap_issue["detail"]["gaps"][0] == [16, 23, 7]
    assert "第16→23章相隔7章" in gap_issue["message"]

    # 大兑现处数声明与表不一致也要报
    bad_count = volume.replace("大兑现共四处", "大兑现共五处")
    rep2 = _validate(volume_md=bad_count)
    assert any(i["code"] == "payoff_count_mismatch" for i in rep2["p1"])


def test_name_typo_p2_and_positive_name_ok():
    bad = _valid_volume(40).replace("## 二、卷内章位表", "其一，秦九斤装订簿上记的时辰。\n\n## 二、卷内章位表")
    report = _validate(volume_md=bad)
    assert report["ok"] is True, "人名错字是 P2 提示，不阻断"
    assert report["p1"] == []
    typos = [i for i in report["p2"] if i["code"] == "name_typo"]
    assert typos, "秦九斤 vs 徐九斤必须报 P2"
    assert typos[0]["detail"]["found"] == "秦九斤"
    assert typos[0]["detail"]["expected"] == "徐九斤"

    good = _validate(volume_md=_valid_volume(40).replace(
        "## 二、卷内章位表", "其一，徐九斤装订簿上记的时辰。\n\n## 二、卷内章位表"))
    assert good["p2"] == []

    # 故事线也纳入 P2 人名检查
    story_bad = _validate(story_md="徐九斤说：把秦九斤的簿子拿来。")
    assert any(i["code"] == "name_typo" and "story" in i["source"] for i in story_bad["p2"])


def test_prompt_versions_and_i2_constraints_registered():
    from server.prompting.registry import get_prompt
    from server.services.book_consistency import (
        BIG_PAYOFF_MAX_GAP, main_chapter_positions, min_big_payoffs,
        payoff_chapter_positions,
    )

    assert BIG_PAYOFF_MAX_GAP == 5
    assert min_big_payoffs(40) == 9
    assert len(main_chapter_positions(40)) == 12
    payoff_pos = payoff_chapter_positions(40)
    assert len(payoff_pos) == min_big_payoffs(40)
    assert payoff_pos[0] == 1 and payoff_pos[-1] == 40
    assert all(b - a <= BIG_PAYOFF_MAX_GAP for a, b in zip(payoff_pos, payoff_pos[1:]))

    vo = get_prompt("book_volume_outline")
    assert int(vo.version) >= 2
    for marker in ("{{chapter_count}}", "{{min_payoffs}}", "{{max_payoff_gap}}",
                   "{{main_nodes}}", "{{branch_nodes}}", "{{node_label_plan}}",
                   "{{payoff_points}}", "弧界沿用", "大兑现", "主线节点", "近形错字", "机检红线"):
        assert marker in vo.body, f"book_volume_outline 缺 I2 约束：{marker}"
    for marker in (
        "## 〇、卷契约与对标回看", "## 一、卷级核心问题（八项）",
        "## 二、卷内章位表（逐章一行）", "## 三、阶段设计（四阶段）",
        "## 四、卷纲→章纲接口（四块×九项）", "## 五、群像背景声音",
        "## 六、本卷严禁提前释放的底牌", "## 七、写手硬口径",
    ):
        assert marker in vo.body

    world = get_prompt("book_world")
    assert int(world.version) >= 8
    assert "第 1 卷章数：{{chapter_count}}" in world.body
    assert "最后一条必须到第 {{chapter_count}} 章" in world.body
    assert "三卷卷目标只写卷级概括" in world.body
    assert "一律不写「第N章」" in world.body
    assert "第41章及以后" in world.body
    assert "第40–43章" not in world.body


def test_q2_tone_chain_prompts_forbid_tone_instruction_and_cold_template():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    vo = get_prompt("book_volume_outline")
    assert "不学项只写情节结构 / 信息处理方式" in vo.body
    assert "严禁写『本卷对白冷硬 / 语气 / 口吻 / 腔调 / 报价先于抱怨』" in vo.body
    for pid in ("chapter_card_next", "chapter_bootstrap"):
        card = get_prompt(pid)
        assert "脾气钩子「……」" in card.body
        assert "不得抄『冷硬克制 / 像在算账 / 报价先于抱怨』" in card.body
        assert "逐条**原样抄录**" not in card.body