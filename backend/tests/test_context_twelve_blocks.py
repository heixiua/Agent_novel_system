"""装配上下文：7 块 → 13 块（2026-12-08）→ 19 块（2026-12-09）。

2026-12-08 补的六块：世界观 / 总纲 / 卷纲 / 卷弧 / 风格范式+正面样本 / clock
2026-12-09 再补的六块：故事线节点 / 信息悬念地图 / 前文样本量化 / 数值总账 / 逐章时间表 / 价目与道具

旧书兼容：只有 `总纲_第1卷.md` 时当总纲读，卷纲不重复喂同一份。
"""
from pathlib import Path


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def test_context_has_new_blocks(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _write(root / "outlines" / "01_大纲与规划" / "世界观设定.md", "# 世界观\n\n## 一、力量体系\n炼气五档")
    _write(root / "outlines" / "01_大纲与规划" / "总纲_定稿.md", "# 总纲\n\n## 二、核心冲突引擎\n丹堂要灭口")
    _write(root / "outlines" / "01_大纲与规划" / "卷纲_第1卷.md", "# 第 1 卷卷纲\n\n## 弧表\n弧1｜废丹｜第1–30章")
    _write(root / "outlines" / "01_大纲与规划" / "卷弧_第1卷.md", "# 卷弧\n\n### 弧1：废丹（第1–30章）")
    _write(root / "bible" / "风格范式.md", "# 风格\n\n短句，数据化")
    _write(root / "materials" / "正面样本.md", "# 正面样本\n\n他先看账，再看人")
    _write(root / "canon" / "clock.md", "# 时间线\n\n第1章清晨，陆簿评不知道账册被烧")

    ctx = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()
    assert ctx["ok"] is True
    by = {p["label"]: p for p in ctx["parts"]}
    labels = list(by)
    assert any(x.startswith("世界观设定") for x in labels), labels
    assert any(x.startswith("总纲") for x in labels), labels
    assert any(x.startswith("卷纲") for x in labels), labels
    assert any(x.startswith("卷弧") for x in labels), labels
    assert any(x.startswith("风格范式与正面样本") for x in labels), labels
    assert any(x.startswith("时间线与信息差") for x in labels), labels
    for key in labels:
        if key.startswith(("世界观设定", "总纲", "卷纲", "卷弧", "风格范式", "时间线")):
            assert by[key]["bytes"] > 0, by[key]
    assert len(ctx["parts"]) >= 13, labels


def test_context_has_storyline_and_suspense_blocks(client, auth, book):
    """2026-12-09 新增的六块：故事线 / 悬念地图 / 前文样本 / 数值总账 / 逐章时间表 / 价目与道具。"""
    import json

    root = Path(book["resp"]["book"]["content_root"])

    # 故事线节点（第 1 章附近 → 会被装配层捡到）
    _write(root / "canon" / "故事线" / "主线" / "01-湿朱字.md", """---
line: 主线
id: 主线/01
title: 湿朱字
planned_chapter: 1
role: 预告
pays_off:
touches: 主线,悬疑线
---

## 读者此刻在等
三个日头，他怎么把寡妇的三斗税弄明白？

## 选择与代价
他把册子带回房，犯了「册子不得带出房」的规矩

## 之前→之后
之前只想熬过这一季；之后手里多了一本簿子

## 读者看到的那一场
指腹在那行字上一抹，指头红了""")

    # 信息悬念地图
    _write(root / "canon" / "信息悬念地图.md", """# 信息悬念地图（第 1 卷）

## 一、信息表

| id | info | who_knows | reader_gap | source | forces_action | release_recover |
|---|---|---|---|---|---|---|
| A1 | 朱字只有他看得见 | 周砚看见 | 知道只有他能看见，差谁记的 | 第1章 摸到湿墨 | 他先按做局查 | 第1章放 / 卷三收 |

## 二、倒叙用法

- 引爆式：第 1 章先给旧纸

## 三、读者的钟

三日限，任何一章都要能回答还剩几个日头。

## 四、阶段扣留清单

阶段一（第 1–8 章）：必须扣留 —— 旧纸是谁写的""")

    # 数值总账
    _write(root / "canon" / "数值总账.json", json.dumps({
        "items": [{"item": "工食银", "unit": "钱", "balance": -6.3,
                   "moves": [{"chapter": 1, "delta": -6.3, "quote": "他垫出六钱三分"}]}],
        "pending": [],
        "note": "总数按变化累计",
    }, ensure_ascii=False, indent=2))

    # 逐章时间表
    _write(root / "canon" / "时间线.json", json.dumps({
        "chapters": [{"chapter": 1, "mark": "戌时", "evidence": "正文写明", "certainty": "high"}]
    }, ensure_ascii=False, indent=2))

    # 价目与道具
    _write(root / "canon" / "价目与道具.md", """# 价目与道具

## 一、价目表
| 项 | 价格 | 单位 | 归谁 |
|---|---|---|---|
| 米 | 七钱 | 一石 | 粮行 |

## 二、道具清单
| 道具 | 谁在用 | 用来做什么 | 一处具体细节 |
|---|---|---|---|
| 算盘 | 户房书吏 | 当场算给纳税人看 | 第 3 档有一粒拨不动 |""")

    ctx = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()
    assert ctx["ok"] is True
    by = {p["label"]: p for p in ctx["parts"]}
    labels = list(by)

    checks = {
        "故事线节点": "故事线节点",
        "信息悬念地图": "信息悬念地图",
        "数值总账": "数值总账",
        "逐章时间表": "逐章时间表",
        "价目与道具": "价目与道具",
    }
    for name, prefix in checks.items():
        key = next((k for k in labels if k.startswith(prefix)), None)
        assert key is not None, f"缺 {name} 块；现有 labels={labels}"
        assert by[key]["bytes"] > 0, f"{name} 块装配了但内容为空：{by[key]}"

    # 内容真进去了
    story_key = next(k for k in labels if k.startswith("故事线节点"))
    assert "湿朱字" in by[story_key]["text"]
    assert "读者此刻在等" in by[story_key]["text"]

    susp_key = next(k for k in labels if k.startswith("信息悬念地图"))
    assert "读者的钟" in by[susp_key]["text"]

    ledger_key = next(k for k in labels if k.startswith("数值总账"))
    assert "工食银" in by[ledger_key]["text"]

    price_key = next(k for k in labels if k.startswith("价目与道具"))
    assert "价目表" in by[price_key]["text"] or "七钱" in by[price_key]["text"]

    # 前文样本块：第 1 章无前文 → 允许为空，但块必须在
    assert any(k.startswith("前文样本量化") for k in labels), labels

    # 块数下限（13 块 + 本轮新增 6 块）
    assert len(ctx["parts"]) >= 19, f"只有 {len(ctx['parts'])} 块：{labels}"


def test_context_legacy_outline_name_fallback_no_duplicate(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _write(root / "outlines" / "01_大纲与规划" / "总纲_第1卷.md", "# 旧卷纲\n\n## 卷目标\n倒台")
    ctx = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()
    by = {p["label"]: p for p in ctx["parts"]}
    out = next(v for k, v in by.items() if k.startswith("总纲"))
    assert "旧卷纲" in out["text"]
    vol = next(v for k, v in by.items() if k.startswith("卷纲"))
    assert vol["bytes"] == 0, "同一份 总纲_第1卷.md 不能在总纲与卷纲里重复喂"
