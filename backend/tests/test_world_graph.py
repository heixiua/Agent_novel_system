"""新开书：五块世界观 + 结构化世界图谱（2026-12-08）。

锁三件事：
1. 文件名必须对齐 outline_audit 四层链（总纲_定稿 / 卷纲_第1卷 / 卷弧_第1卷）
2. 图谱数量与 id 引用必须代码校验，弱势力不许进
3. 落盘读回（write_world 直接读回比对）
"""
import json
from pathlib import Path
from types import SimpleNamespace


def _world_text() -> str:
    worldview = "\n".join([
        "## 一、力量体系", "炼气、筑基、金丹、元婴、化神五档。" + "破境要丹药，失败损寿。" * 20,
        "## 二、势力版图", "丹堂、官署、商会三方。" + "丹堂控药，官署控律，商会控货。" * 20,
        "## 三、地理与交通", "城东到码头步行两个时辰。" + "山路绕行多一日。" * 20,
        "## 四、资源与经济", "下品丹三十文一炉，丹堂抽三成。" + "灵石按两计价。" * 20,
        "## 五、规则与代价", "私立丹炉者罚没家产。" + "举报者可分三成。" * 20,
        "## 六、禁忌与恐惧", "触碰丹堂废料井者逐出城。" + "夜里不许点无罩灯。" * 20,
        "## 七、开篇切入点", "主角从废丹批次里发现账目缺口。" + "他被派去试毒。" * 20,
    ])
    canon = "| 类别 | 口径 | 说明 |\n|---|---|---|\n" + "".join(
        f"| 硬事实{i} | 口径{i}：城东到码头步行两个时辰，夜里封路 | 说明{i}：违反就会前后矛盾，必须逐章沿用 |\n"
        for i in range(1, 10))
    outline = "\n".join([
        "## 一、一句话卖点", "小人物用账本撬翻丹堂。" * 20,
        "## 二、核心冲突引擎", "主角要查账，丹堂要灭口，官署要维稳。" * 20,
        "## 三、主角弧", "从自保到举证到付出代价。" * 20,
        "## 四、卷结构", "第一卷查废丹，第二卷查人，第三卷查制度。" * 20,
        "## 五、语言方案", "短句，数据化，少形容词。" * 20,
        "## 六、群像落位", "主角查账，同伴供物证，对手销毁记录。" * 20,
        "## 七、写作硬约束", "每章至少一次代价，禁无代价胜利。" * 20,
    ])
    volume = "\n".join([
        "# 第 1 卷卷纲", "## 卷目标", "卷末丹堂倒台，制度仍在。" * 20,
        "## 弧表", "弧1｜废丹｜第1–30章｜失去证人", "弧2｜账册｜第31–60章｜失去靠山",
        "弧3｜立规｜第61–100章｜失去退路", "## 卷末变化", "主角升一级但被通缉。" * 20,
    ])
    arc = "\n".join([
        "# 第 1 卷卷弧",
        "### 弧1：废丹（第1–30章）", "- 弧内节拍：试毒；发现缺口；被警告；交物证；被夺证",
        "- 时间带：三天，从霜降到立冬，夜里封路", "- 必须回收：半枚残渣与批次号",
        "- 弧末钩子：证人失踪，主角被勒令停职",
        "### 弧2：账册（第31–60章）", "- 弧内节拍：查账；被栽赃；反查；烧账；抢残页",
        "- 时间带：半月，跨一场雨，官署秋审在即", "- 必须回收：账册缺页与丹堂抽成",
        "- 弧末钩子：官署介入，主角靠山被调走",
        "### 弧3：立规（第61–100章）", "- 弧内节拍：立规；试探；摊牌；代价；新规落地",
        "- 时间带：一月，从秋审到入冬第一场雪", "- 必须回收：账簿与证人下落",
        "- 弧末钩子：新规反噬，主角成为下一个被查的人",
        "（弧内每一拍都要落在本弧章界内，跨弧即返修；时间带写清季节与时点。）" * 3,
    ])
    return (f"<<<世界观设定>>>\n{worldview}\n<<<口径表>>>\n{canon}\n<<<总纲>>>\n{outline}\n"
            f"<<<卷纲>>>\n{volume}\n<<<卷弧>>>\n{arc}\n<<<END>>>")


def _graph() -> dict:
    realms = [{"name": f"境界{i}", "rank": i, "breakthrough": "服丹", "cost": "损寿",
               "lifespan": "百岁", "combat": "御剑"} for i in range(1, 6)]
    rules = [{"name": f"规则{i}", "cost": "罚没", "boundary": "城内", "enforcement": "官署"}
             for i in range(1, 4)]
    factions = [{"name": n, "position": "收税", "doctrine": "守序", "goal": "扩张", "resources": "人手"}
                for n in ("丹堂", "官署", "商会")]
    forces = [{"name": f"力量{i}", "type": "门派", "faction": "丹堂", "resources": "丹炉",
               "base": "城东", "objective": "夺账", "pressure": "被查",
               "narrative_role": "对手"} for i in range(1, 5)]
    locations = [{"name": f"地点{i}", "type": "城", "region": "东域", "terrain": "平原",
                  "risk_level": "中", "entry_constraint": "令牌", "exit_cost": "一日",
                  "controlling_force": "力量1"} for i in range(1, 6)]
    relations = [{"source": "力量1", "target": "力量2", "relation": "敌对", "tension": "争账"}
                 for _ in range(4)]
    resources = [{"name": f"资源{i}", "unit": "斤", "price": "三十文", "scarcity": "产地少",
                  "controller": "力量1"} for i in range(1, 5)]
    entries = [{"title": "废丹", "setup": "试毒", "first_conflict": "被指认", "stakes": "丢命"}]
    entries.append({"title": "账册", "setup": "查账", "first_conflict": "被烧", "stakes": "丢证人"})
    return {"power": {"system": "丹药", "realms": realms, "rules": rules},
            "factions": factions, "forces": forces, "locations": locations,
            "relations": relations, "resources": resources, "entries": entries}


def test_normalize_world_five_blocks():
    from server.services.book_bootstrap_service import _normalize_world

    w = _normalize_world(_world_text())
    assert w["worldview_md"].startswith("## 一、力量体系")
    assert w["outline_md"] and w["volume_md"] and w["arc_md"]


def test_normalize_graph_counts_and_refs():
    from server.services.book_bootstrap_service import _normalize_graph

    g = _normalize_graph(_graph())
    assert g["assessment"]["ready_for_novel_use"] is True
    assert g["assessment"]["counts"]["forces"] == 4


def test_normalize_graph_rejects_weak_force():
    from server.services.book_bootstrap_service import _normalize_graph

    bad = _graph()
    bad["forces"][0]["pressure"] = ""
    try:
        _normalize_graph(bad)
    except ValueError as e:
        assert "pressure" in str(e)
    else:
        raise AssertionError("缺 pressure 的弱势力必须被拒")


def test_graph_parts_split_and_merge():
    """图谱拆三块生成后，分块校验与整图校验必须一致通过（避免长 JSON 一次写崩）。"""
    from server.services.book_bootstrap_service import (
        _check_graph_forces, _check_graph_places, _check_graph_power, _normalize_graph,
    )

    g = _graph()
    power = _check_graph_power(g)
    forces = _check_graph_forces(g)
    names = {f["name"] for f in forces["forces"]}
    places = _check_graph_places(g, names)
    merged = {**power, **forces, **places}
    full = _normalize_graph(merged)
    assert full["assessment"]["counts"]["locations"] == 5
    assert full["assessment"]["counts"]["forces"] == 4


def test_graph_parts_reject_bad_sections():
    """分块校验要能指出是哪一块不合格，重试才有靶子。"""
    from server.services.book_bootstrap_service import (
        _check_graph_forces, _check_graph_places, _check_graph_power,
    )

    g = _graph()
    bad_power = dict(g, power=dict(g["power"]))
    bad_power["power"]["rules"][0]["cost"] = ""
    try:
        _check_graph_power(bad_power)
    except ValueError as e:
        assert "力量体系不合格" in str(e) and "cost" in str(e)
    else:
        raise AssertionError("缺 cost 的规则必须被拒")

    bad_forces = dict(g)
    bad_forces["relations"] = [dict(x, target="不存在") for x in g["relations"]]
    try:
        _check_graph_forces(bad_forces)
    except ValueError as e:
        assert "势力与关系不合格" in str(e) and "不在 forces" in str(e)
    else:
        raise AssertionError("关系指向不存在力量必须被拒")

    try:
        _check_graph_places(g, set())
    except ValueError as e:
        assert "地点与资源不合格" in str(e) and "力量1" in str(e)
    else:
        raise AssertionError("地点控制者不在力量名单必须被拒")


def test_canon_sync_reads_locations_dict(tmp_path):
    """新开书写的是 {"locations":[...]}，canon_sync 必须按 locations 键读出来，否则设定面板地点=0。"""
    from server.services.canon_sync import collect_from_canon

    canon = tmp_path / "canon"
    canon.mkdir()
    (canon / "locations.json").write_text(json.dumps({
        "locations": [{"name": "验收舱区", "type": "舱区", "description": "底层工位",
                       "region": "内环"}]
    }, ensure_ascii=False), encoding="utf-8")
    rows = collect_from_canon(tmp_path)
    places = [r for r in rows if r["kind"] == "place"]
    assert places and places[0]["name"] == "验收舱区"


def test_write_world_files_align_four_layer_chain(tmp_path):
    from server.services.book_bootstrap_service import _normalize_graph, _normalize_world, write_world

    book = SimpleNamespace(content_root=str(tmp_path))
    files = write_world(book, _normalize_world(_world_text()), _normalize_graph(_graph()))
    assert (tmp_path / "outlines" / "01_大纲与规划" / "总纲_定稿.md").is_file()
    assert (tmp_path / "outlines" / "01_大纲与规划" / "卷纲_第1卷.md").is_file()
    assert (tmp_path / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md").is_file()
    assert (tmp_path / "canon" / "世界观图谱.json").is_file()
    assert (tmp_path / "canon" / "设定.md").is_file()
    g = json.loads((tmp_path / "canon" / "世界观图谱.json").read_text(encoding="utf-8"))
    assert g["power"]["realms"][0]["rank"] == 1
    assert "力量体系" in (tmp_path / "canon" / "设定.md").read_text(encoding="utf-8")
    assert "outlines/01_大纲与规划/总纲_定稿.md" in files
