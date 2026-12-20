"""阶段18 精简注入（assemble_lean）测试。

注意：按项目约定，lib.* / server.* 只在函数/fixture 内 import，避免模块级收集
把 settings 固化到真实数据目录。
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture()
def lean_env(tmp_path, monkeypatch):
    """在 tmp_path 造一本最小但块齐全的书，并把 _own_book 指向它。"""
    from server.routers import production_context as pc

    root = tmp_path / "book"
    # 章纲卡
    _write(root, "outlines/02_章纲卡/第01章.md",
           "# 第1章 章纲卡\n地点：清河县衙\n人物：周砚\n核心：周砚发现薄纸有鬼。")
    _write(root, "outlines/02_章纲卡/第02章.md",
           "# 第2章 章纲卡\n地点：县城茶摊\n人物：周砚\n核心：茶摊二钱起疑。")
    # 已写第1章正文（供第2章装前文样本/上一章状态）
    prose = ("周砚把账册推到灯下，没说话。掌柜眯眼看他：“二钱一分，一分不少。”"
             "他笑了笑，把薄纸折好塞进袖口。门外有人敲了三下，又停了。"
             "他起身去开门，院里只剩风。") * 8
    _write(root, "chapters/第01章.md", prose)
    # 出场人物声纹
    _write(root, "canon/characters.json", json.dumps({
        "characters": [
            {"id": "周砚", "voice": "短句，带刺，先笑后顶", "syntax_ban": "书面腔"},
            {"id": "掌柜", "voice": "慢条斯理，爱算账"},
        ]
    }, ensure_ascii=False))
    _write(root, "canon/chapter_cast_第01章.md", "| 周砚 | A | 主角 |\n")
    _write(root, "canon/chapter_cast_第02章.md", "| 周砚 | A | 主角 |\n")
    # 必留硬约束
    _write(root, "canon/口径表.md", "# 口径表\n- 钱：二钱一分\n- 数字不许变")
    _write(root, "bible/风格范式.md", "# 风格范式\n- 短句，克制，不用现代词")
    _write(root, "canon/clock.md", "# 时间线与信息差\n- 当前：第一天辰时\n- 信息差：读者知道薄纸，周砚不知道")
    _write(root, "canon/读者反馈.json", json.dumps({
        "reader_contract": [
            {"level": "P1", "count": 9, "why": "别堆模板句", "fix": "翻层写法轮换", "quote": "他先……"}
        ]
    }, ensure_ascii=False))
    _write(root, "canon/数值总账.json", json.dumps({
        "items": [{"item": "银子", "unit": "两", "balance": 3,
                   "moves": [{"chapter": 1, "quote": "剩三两"}]}],
        "pending": [],
    }, ensure_ascii=False))
    _write(root, "canon/时间线.json", json.dumps({
        "chapters": [{"chapter": 1, "mark": "第一天辰时", "certainty": "high"},
                     {"chapter": 2, "mark": "第一天午后", "certainty": "medium"}]
    }, ensure_ascii=False))
    # 降级块
    _write(root, "canon/伏笔.json", json.dumps({
        "foreshadows": [
            {"id": "F001", "name": "手背旧红痕", "planted_chapter": 1,
             "planned_recover_chapter": 5, "plant": "第一章埋", "use": "第二章用",
             "recover": "第五章收", "discipline": "不许提前说破"},
            {"id": "F002", "name": "梁上旧账册", "planted_chapter": 5,
             "planned_recover_chapter": 21, "plant": "第五章埋",
             "use": "中段用", "recover": "第二十一章收", "discipline": "不许提前"},
            {"id": "F003", "name": "去年旧案", "planted_chapter": 10,
             "planned_recover_chapter": 24, "plant": "第十章埋",
             "use": "后段用", "recover": "第二十四章收", "discipline": "不许提前"},
        ],
        "no_plant": "很长很长的全局说明" * 200,
    }, ensure_ascii=False))

    _write(root, "canon/信息悬念地图.md", """# 信息悬念地图

## 一、信息表
| 编号 | 信息 | 读者 | 周砚 | 首次出现 |
| --- | --- | --- | --- | --- |
| A1 | 薄纸有鬼 | 知道 | 不知道 | 第1章 |
| A2 | 梁上账册 | 知道 | 不知道 | 第5章 |
| A3 | 旧案真相 | 不知道 | 不知道 | 第10章 |

## 二、倒叙用法
这里是很长的全局说明，不应进入 lean 注入。

## 三、读者的钟
读者已知薄纸，等待周砚发现。

## 四、阶段扣留清单
阶段一（第1–6章）：扣留 A2、A3，只放薄纸。
阶段二（第7–12章）：扣留 A3，放出账册。
阶段三（第13–18章）：放出旧案线索。
阶段四（第19–24章）：全部揭开。
""")

    for i, (rel, title) in enumerate([
        ("主线/01-薄纸.md", "薄纸"),
        ("主线/02-茶摊.md", "茶摊"),
        ("主线/03-第三道.md", "第三道"),
        ("主线/04-更远.md", "更远节点"),
        ("主线/05-最远.md", "最远节点"),
    ], start=1):
        _write(root, f"canon/故事线/{rel}",
               f"---\nplanned_chapter: {i}\n---\n# {title}\n节点内容{i}")
    _write(root, "outlines/01_大纲与规划/世界观设定.md", """# 世界观设定

## 一、地理
**清河县衙（县衙）**
县衙位于清河县正中，是本章主场景。

**府城**
离清河县百里，与本章无关。

**北境雪山**
极远之地，与本章无关。
""")
    _write(root, "outlines/01_大纲与规划/总纲_定稿.md", """# 总纲
全书卖点是小镇官场的暗账与翻案。

## 第一卷 起
第1章：周砚在县衙发现薄纸。
""")
    _write(root, "outlines/01_大纲与规划/卷纲_第1卷.md", """# 第1卷 卷纲
目标：把薄纸送出去。
| 第1–6章 | 发现薄纸 |
| 第7–12章 | 县衙反查 |
""")
    _write(root, "outlines/01_大纲与规划/卷弧_第1卷.md", """# 第1卷 卷弧

### 弧1（第1–6章） 薄纸
周砚发现薄纸，第一次施压来自胡师爷。

### 弧2（第7–12章） 反查
府城来人，账册露头。
""")
    _write(root, "canon/价目与道具.md", "# 价目与道具\n- 茶：二钱一分\n- 账册：一本")
    _write(root, "canon/待确认实体.json", json.dumps({
        "items": [{"name": "无名老头", "kind": "person", "status": "待确认",
                   "seen_in": [1], "confidence": "medium", "evidence_quotes": ["老头递纸"]}]
    }, ensure_ascii=False))
    _write(root, "materials/style_fingerprint.json", json.dumps({"sent_median": 12}, ensure_ascii=False))

    book = SimpleNamespace(id="book-lean-test", content_root=str(root))
    monkeypatch.setattr(pc, "_own_book", _make_fake_own_book(book))
    return SimpleNamespace(root=root, book=book, pc=pc)


def _make_fake_own_book(book):
    async def _own_book(book_id, user, session):
        return book
    return _own_book


class _FakeSession:
    async def execute(self, *args, **kwargs):
        raise RuntimeError("no db in unit test")


def _labels(res):
    return [p["label"] for p in res["parts"]]


@pytest.mark.asyncio
async def test_lean_chapter1_under_20kb_and_required_blocks(lean_env):
    from server.routers.production_context import LEAN_BUDGET, assemble_lean

    res = await assemble_lean("book-lean-test", 1, LEAN_BUDGET, SimpleNamespace(id="u"), _FakeSession())
    assert res["ok"] is True
    assert res["lean"] is True
    assert res["budget"] == LEAN_BUDGET == 20000
    assert res["total_bytes"] <= 20000
    assert res["within_budget"] is True

    labels = _labels(res)
    for kw in ["章纲卡", "声纹", "口径表", "风格范式", "数值总账", "时间线", "clock", "读者契约"]:
        assert any(kw in lb for lb in labels), f"缺必留块: {kw}; 现有 {labels}"
    # clock 必须在逐章时间表之前（scene_sim 的 _pick("时间线") 取第一处匹配）
    clock_idx = next(i for i, lb in enumerate(labels) if "clock" in lb)
    table_idx = next(i for i, lb in enumerate(labels) if "逐章时间表" in lb)
    assert clock_idx < table_idx


@pytest.mark.asyncio
async def test_lean_degraded_blocks_are_slimmed(lean_env):
    from server.routers.production_context import assemble_lean

    res = await assemble_lean("book-lean-test", 1, 100000, SimpleNamespace(id="u"), _FakeSession())
    by_label = {p["label"]: p for p in res["parts"]}
    labels = list(by_label)
    # 待确认实体默认不喂
    assert not any("待确认实体" in lb for lb in labels)

    fore = next(p for lb, p in by_label.items() if "伏笔" in lb)
    assert "F001" in fore["text"] and "F002" not in fore["text"] and "F003" not in fore["text"]
    assert "很长很长的全局说明" not in fore["text"]

    susp = next(p for lb, p in by_label.items() if "信息悬念地图" in lb)
    assert "读者的钟" in susp["text"]
    assert "阶段一（第1–6章）" in susp["text"] and "阶段二" not in susp["text"]
    assert "| A1 |" in susp["text"] and "| A3 |" not in susp["text"]
    assert "| A3 |" not in susp["text"]
    assert "倒叙用法" not in susp["text"]

    story = next(p for lb, p in by_label.items() if "故事线" in lb)
    assert "节点内容1" in story["text"] and "节点内容2" in story["text"]
    assert "节点内容3" not in story["text"] and "节点内容4" not in story["text"]

    world = next(p for lb, p in by_label.items() if "世界观设定" in lb)
    assert "清河县衙" in world["text"]
    assert "北境雪山" not in world["text"]


@pytest.mark.asyncio
async def test_lean_prev_state_only_for_number_gt_1(lean_env):
    from server.routers.production_context import assemble_lean

    user = SimpleNamespace(id="u")
    r1 = await assemble_lean("book-lean-test", 1, 100000, user, _FakeSession())
    assert not any("上一章状态" in p["label"] for p in r1["parts"])

    r2 = await assemble_lean("book-lean-test", 2, 100000, user, _FakeSession())
    prev = [p for p in r2["parts"] if "上一章状态" in p["label"]]
    assert len(prev) == 1 and prev[0]["missing"] is False
    assert "周砚" in prev[0]["text"]


@pytest.mark.asyncio
async def test_lean_budget_trims_only_degraded_blocks(lean_env):
    from server.routers.production_context import assemble_lean

    user = SimpleNamespace(id="u")
    full = await assemble_lean("book-lean-test", 1, 100000, user, _FakeSession())
    protected_kw = ("章纲卡", "声纹", "口径表", "风格范式", "时间线", "逐章时间表",
                    "读者契约", "数值总账", "前文样本量化", "上一章状态")
    protected_kw = tuple(kw for kw in protected_kw
                         if any(kw in p["label"] for p in full["parts"]))
    protected_bytes = sum(
        p["bytes"] for p in full["parts"]
        if any(k in p["label"] for k in protected_kw)
    )
    small_budget = protected_bytes + 20
    res = await assemble_lean("book-lean-test", 1, small_budget, user, _FakeSession())

    assert res["within_budget"] is True
    assert res["total_bytes"] <= small_budget
    assert res["trimmed"], "小预算下应裁掉降级块"
    labels = _labels(res)
    # 必留块一个都不能少
    for kw in protected_kw:
        assert any(kw in lb for lb in labels), f"必留块被误裁: {kw}"
    # 被裁的是降级块，进入 missing/note
    assert not any(any(k in t for k in protected_kw) for t in res["trimmed"])
    assert any("伏笔" in t or "信息悬念地图" in t for t in res["trimmed"])
    for t in res["trimmed"]:
        assert t in res["missing"]
    assert "裁掉降级块" in res["note"]