"""阶段 A（2026-12-20）：上下文装配可配置 context_config.json。

覆盖：
- 缺省全开，与旧行为一致（向后兼容）
- 保存/读回配置（落 <content_root>/context_config.json）
- 设定/角色/悬念 full ↔ name_only
- 章纲范围 near / volume / recent / specified
- tokens_est = bytes/1.6、token_budget{default:60000, model}、over 标记
"""
import json
from pathlib import Path


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def _seed_book(root: Path) -> None:
    _write(root / "outlines" / "02_章纲卡" / "第01章.md", "# 第1章 湿朱字\n\n- 周砚查账")
    _write(root / "outlines" / "02_章纲卡" / "第05章.md", "# 第5章 对账\n\n- 周砚对账")
    _write(root / "outlines" / "01_大纲与规划" / "世界观设定.md",
           "# 世界观\n\n## 一、力量体系\n炼气五档，每档三层，细密如账。\n\n## 二、势力\n县衙、漕帮。")
    _write(root / "canon" / "世界观图谱.json", json.dumps({
        "realms": [{"id": "r1", "name": "炼气"}],
        "factions": [{"id": "f1", "name": "县衙"}],
        "locations": [{"id": "l1", "name": "漕河码头"}],
    }, ensure_ascii=False))
    _write(root / "canon" / "characters.json", json.dumps({"characters": [
        {"id": "周砚", "voice": "说话慢，先问数后问人，从不抢话"},
        {"id": "老钱", "voice": "一口市井腔，爱用钱数打比方"},
    ]}, ensure_ascii=False))
    _write(root / "canon" / "信息悬念地图.md",
           "# 信息悬念地图（第 1 卷）\n\n## 一、信息表\n\n"
           "| id | info | who_knows | reader_gap | source | forces_action | release_recover |\n"
           "|---|---|---|---|---|---|---|\n"
           "| A1 | 朱字只有他看得见 | 周砚看见 | 知道只有他能看见 | 第1章 | 他先按做局查 | 第1章放 |\n\n"
           "## 三、读者的钟\n第1章：读者只知道册子有湿字。\n\n"
           "## 四、阶段扣留清单\n- 不让读者知道谁改的账。")
    for ch, title in ((1, "湿朱字"), (3, "三斗税"), (8, "远章")):
        _write(root / "canon" / "故事线" / "主线" / f"{ch:02d}-{title}.md",
               f"---\nline: 主线\nid: 主线/{ch:02d}\ntitle: {title}\nplanned_chapter: {ch}\n---\n\n## 选择与代价\n节点{ch}正文")


def test_default_config_backward_compatible(client, auth, book):
    """未保存配置 → 全开默认；新增 tokens_est / token_budget 字段，旧字段不动。"""
    root = Path(book["resp"]["book"]["content_root"])
    _seed_book(root)
    r = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["budget"] == 32000
    assert d["within_budget"] == (d["total_bytes"] <= 32000)
    assert d["config"]["setting"] == "full"
    assert d["config"]["characters"] == "full"
    assert d["config"]["suspense"] == "full"
    assert d["config"]["outline_scope"] == "near"
    assert d["tokens_est"] == int(d["total_bytes"] / 1.6 + 0.5)
    assert d["token_budget"]["default"] == 60000
    assert d["token_budget"]["model"] > 0
    assert d["over"] is False
    for p in d["parts"]:
        assert p["mode"] in ("full", "name_only")
        assert p["tokens_est"] == int(p["bytes"] / 1.6 + 0.5)
        assert "over" in p
    by = {p["label"]: p for p in d["parts"]}
    assert by["出场人物声纹"]["mode"] == "full"
    assert any(k.startswith("世界观设定") and v["mode"] == "full" for k, v in by.items())
    assert any(k.startswith("信息悬念地图") and v["mode"] == "full" for k, v in by.items())
    # 旧默认：故事线节点 本章前后各 2 章 → 只命中第 1、3 章，不含第 8 章
    story = next(v for k, v in by.items() if k.startswith("故事线节点"))
    assert "湿朱字" in story["text"] and "三斗税" in story["text"]
    assert "远章" not in story["text"]


def test_save_config_roundtrip_and_name_only(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _seed_book(root)
    full = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()

    # 默认读配置
    g = client.get(f"/api/books/{book['id']}/context-config", headers=auth)
    assert g.status_code == 200 and g.json()["config"]["setting"] == "full"

    cfg = {"setting": "name_only", "characters": "name_only", "suspense": "name_only"}
    r = client.put(f"/api/books/{book['id']}/context-config", json={"config": cfg}, headers=auth)
    assert r.status_code == 200, r.text
    saved = r.json()["config"]
    assert saved["setting"] == "name_only" and saved["characters"] == "name_only"
    assert saved["suspense"] == "name_only"

    # T3：落盘读回
    p = root / "context_config.json"
    assert p.is_file()
    assert json.loads(p.read_text(encoding="utf-8")) == saved

    # 不带 config 再 GET context → 生效（生成链路也吃到同一份配置）
    lean = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth).json()
    assert lean["config"]["setting"] == "name_only"
    by = {x["label"]: x for x in lean["parts"]}
    assert by["出场人物声纹"]["mode"] == "name_only"
    assert "周砚" in by["出场人物声纹"]["text"]
    assert "说话慢" not in by["出场人物声纹"]["text"]
    world = next(v for k, v in by.items() if k.startswith("世界观设定"))
    assert world["mode"] == "name_only"
    assert "炼气" in world["text"] and "县衙" in world["text"]
    assert "细密如账" not in world["text"]
    susp = next(v for k, v in by.items() if k.startswith("信息悬念地图"))
    assert susp["mode"] == "name_only"
    assert "A1" in susp["text"] and "朱字只有他看得见" in susp["text"]
    assert "读者的钟" not in susp["text"]

    assert lean["total_bytes"] < full["total_bytes"]
    assert lean["tokens_est"] == int(lean["total_bytes"] / 1.6 + 0.5)


def test_outline_scope_volume_recent_specified(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _seed_book(root)
    bid = book["id"]

    def story_text(ch: int = 1) -> str:
        d = client.get(f"/api/books/{bid}/chapters/{ch}/context", headers=auth).json()
        return next(p["text"] for p in d["parts"] if p["label"].startswith("故事线节点"))

    # recent：第 3 章最近 2 章（2–3）→ 只命中第 3 章
    client.put(f"/api/books/{bid}/context-config",
               json={"outline_scope": "recent", "recent_n": 2}, headers=auth)
    t = story_text(3)
    assert "三斗税" in t and "湿朱字" not in t and "远章" not in t

    # specified：第 1–8 章 → 三节点全含
    client.put(f"/api/books/{bid}/context-config",
               json={"outline_scope": "specified", "from_chapter": 1, "to_chapter": 8}, headers=auth)
    t = story_text(1)
    assert "湿朱字" in t and "三斗税" in t and "远章" in t

    # volume：book.json 缺 → 100 章一卷 → 全部命中
    client.put(f"/api/books/{bid}/context-config",
               json={"outline_scope": "volume"}, headers=auth)
    t = story_text(1)
    assert "远章" in t


def test_invalid_config_falls_back_to_defaults(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _seed_book(root)
    r = client.put(f"/api/books/{book['id']}/context-config",
                   json={"setting": "bogus", "outline_scope": "nope", "recent_n": 9999,
                         "from_chapter": 9, "to_chapter": 2}, headers=auth)
    assert r.status_code == 200, r.text
    c = r.json()["config"]
    assert c["setting"] == "full"
    assert c["outline_scope"] == "near"
    assert c["recent_n"] == 50
    assert c["from_chapter"] == 9 and c["to_chapter"] == 9

    # 磁盘文件损坏也回落默认，不炸装配
    (root / "context_config.json").write_text("{broken", encoding="utf-8")
    d = client.get(f"/api/books/{book['id']}/chapters/1/context", headers=auth)
    assert d.status_code == 200
    assert d.json()["config"]["setting"] == "full"


def test_part_over_flag_when_byte_budget_small(client, auth, book):
    root = Path(book["resp"]["book"]["content_root"])
    _seed_book(root)
    d = client.get(f"/api/books/{book['id']}/chapters/1/context?budget=10", headers=auth).json()
    assert d["within_budget"] is False
    assert any(p["over"] for p in d["parts"])
    assert d["over_budget_parts"]