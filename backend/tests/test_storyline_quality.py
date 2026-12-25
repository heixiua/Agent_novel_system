"""阶段C：故事线四线质量校验（读者主问题 + 跨线牵动）。

对齐既有手册四线结构：每条线一个"读者主问题"（疑问句），每个节点 touches 至少牵动一条别的线。
"""
import pytest


def _node(ch=1, role="预告", touches="主线,悬疑线"):
    return {
        "id": "主线/01", "title": "湿朱字", "line": "主线",
        "reader_question": "他这一笔清得掉吗？",
        "planned_chapter": ch, "role": role, "pays_off": "",
        "reader_waiting": "三个日头他做得到吗？",
        "choice_and_cost": "他没声张，把簿子带走，犯了册子不出房的规矩",
        "before_after": "从只求熬过这一季，到手里多了三个日头",
        "scene": "他拨亮灯芯，指腹在朱字上一抹，指头红了",
        "touches": touches,
    }


def test_reader_question_required():
    from server.services.book_bootstrap_content import _check_storyline
    n = _node()
    n["reader_question"] = ""
    with pytest.raises(ValueError, match="读者主问题"):
        _check_storyline({"主线": [n]})


def test_reader_question_must_be_question():
    from server.services.book_bootstrap_content import _check_storyline
    n = _node()
    n["reader_question"] = "他清账的故事"
    with pytest.raises(ValueError, match="疑问句"):
        _check_storyline({"主线": [n]})


def test_touches_valid_line_names():
    from server.services.book_bootstrap_content import _check_storyline
    n = _node(touches="主线,不存在的线")
    with pytest.raises(ValueError, match="非法线名"):
        _check_storyline({"主线": [n]})


def test_touches_must_cross_lines():
    from server.services.book_bootstrap_content import _check_storyline
    n = _node(touches="主线")
    with pytest.raises(ValueError, match="只写了自己"):
        _check_storyline({"主线": [n]})


def test_valid_storyline_passes():
    from server.services.book_bootstrap_content import _check_storyline
    # 4条线各一节点，都跨线，都有读者主问题；主线至少4个
    main = [_node(ch=i, touches="主线,悬疑线") for i in range(1, 6)]
    ra = _node(); ra["line"] = "关系线A"; ra["id"] = "关系线A/01"; ra["touches"] = "关系线A,主线"
    ra["reader_question"] = "这个后生会被收服吗？"
    rb = _node(); rb["line"] = "关系线B"; rb["id"] = "关系线B/01"; rb["touches"] = "关系线B,主线"
    rb["reader_question"] = "他会护住这个人吗？"
    sus = _node(); sus["line"] = "悬疑线"; sus["id"] = "悬疑线/01"; sus["touches"] = "悬疑线,主线"
    sus["reader_question"] = "这本簿子是谁的？"
    _check_storyline({"主线": main, "关系线A": [ra], "关系线B": [rb], "悬疑线": [sus]})


def _four_lines():
    """四线齐、每节点跨线且牵动的线真实存在的最小合法包。"""
    main = [_node(ch=i, touches="主线,悬疑线") for i in range(1, 6)]
    for i, n in enumerate(main, 1):
        n["id"] = f"主线/{i:02d}"
    ra = _node(); ra["line"] = "关系线A"; ra["id"] = "关系线A/01"; ra["touches"] = "关系线A,主线"
    ra["reader_question"] = "这个后生会被收服吗？"
    rb = _node(); rb["line"] = "关系线B"; rb["id"] = "关系线B/01"; rb["touches"] = "关系线B,主线"
    rb["reader_question"] = "他会护住这个人吗？"
    sus = _node(); sus["line"] = "悬疑线"; sus["id"] = "悬疑线/01"; sus["touches"] = "悬疑线,主线"
    sus["reader_question"] = "这本簿子是谁的？"
    return {"主线": main, "关系线A": [ra], "关系线B": [rb], "悬疑线": [sus]}


def test_four_story_lines_required():
    """阶段K（G-03）：四线缺一条必须报错（缺线，而非静默通过）。"""
    from server.services.book_bootstrap_content import _check_storyline
    blocks = _four_lines()
    # 让所有节点的 touches 都不提悬疑线，确保命中的是「缺线」而不是 touches 指向不存在
    for n in blocks["主线"]:
        n["touches"] = "主线,关系线A"
    del blocks["悬疑线"]
    with pytest.raises(ValueError, match="故事线缺线.*悬疑线"):
        _check_storyline(blocks)
    # 随机缺一条也报
    blocks2 = _four_lines()
    del blocks2["关系线B"]
    with pytest.raises(ValueError, match="故事线缺线.*关系线B"):
        _check_storyline(blocks2)


def test_touches_must_point_to_existing_line():
    """阶段K（G-03）：touches 写了合法线名但该线在 blocks 里不存在 → 报错。"""
    from server.services.book_bootstrap_content import _check_storyline
    blocks = _four_lines()
    del blocks["悬疑线"]
    blocks["主线"][0]["touches"] = "主线,悬疑线"  # 线名合法，但悬疑线没有块
    with pytest.raises(ValueError, match="touches 指向不存在的线.*悬疑线"):
        _check_storyline(blocks)


def test_four_lines_all_present_passes():
    from server.services.book_bootstrap_content import _check_storyline
    _check_storyline(_four_lines())
