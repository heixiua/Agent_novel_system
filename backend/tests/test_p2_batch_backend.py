"""P2 批量修复 · 后端批回归测试（dist78 / 2026-12-07）。

覆盖本批负责的 7 条（后端分区）：
- R10-P2-01 改密 403 文案不下发接口路径
- R10-P2-03 设定 md：## 优先分段，无 ## 时按 ### 拆，sync 幂等
- R10-P2-05 悬念卡按 F 编号自然升序，非 F 条目排后
- R10-P2-06 采纳/保存：0 字节目标不产 .bak，非空 .bak 字节数等于原文件
- R10-P2-09 装配伏笔以 伏笔.md 为人源，json 仅兜底
- R10-P2-10 伏笔 planted_chapter 从章纲卡「本章伏笔」段回填
- R10-P2-11 档案变化句完整收束；身份描述不冒充关系段

规矩：lib.*/server.* 一律在函数/fixture 内 import；临时库走 tmp_path /
pytest 隔离 DATA_DIR，绝不指向真实库。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path


def _root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def _mk_draft(root: Path, number: int, text: str) -> str:
    d = root / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    name = f"ch{number:02d}_20261207_120000.json"
    (d / name).write_text(
        json.dumps({"chapter": number, "text": text, "model": "test",
                    "check": {"pass": True, "p1_count": 0, "p2_count": 0}},
                   ensure_ascii=False),
        encoding="utf-8", newline="\n",
    )
    return name


# ============ R10-P2-01 改密文案不含 /api/ 路径 ============


def test_r10_p2_01_change_password_hint_has_no_api_path(client, auth):
    """403 detail 不出现任何 /api/... 路径，但仍提示先改初始密码。"""
    from sqlalchemy import select

    from lib.db import get_session_factory
    from lib.models import Setting, User
    from server.auth import PWD_CHANGED_KEY

    async def _set_flag(value: str) -> None:
        factory = get_session_factory()
        async with factory() as s:
            uid = (await s.execute(select(User).limit(1))).scalar_one().id
            row = (
                await s.execute(
                    select(Setting).where(Setting.user_id == uid, Setting.key == PWD_CHANGED_KEY)
                )
            ).scalar_one_or_none()
            if row is None:
                s.add(Setting(user_id=uid, key=PWD_CHANGED_KEY, value=value))
            else:
                row.value = value
            await s.commit()

    asyncio.run(_set_flag("0"))
    try:
        r = client.get("/api/books", headers=auth)
        assert r.status_code == 403, r.text
        detail = str(r.json()["detail"])
        assert "/api/" not in detail, detail
        assert "请先修改初始密码" in detail, detail
    finally:
        # 会话级 client/auth 被后续用例复用，必须还原改密标记，否则全场 403
        asyncio.run(_set_flag("1"))


# ============ R10-P2-03 设定 ### 拆条 + 幂等 ============


def test_r10_p2_03_h3_only_splits_into_cards():
    """文件没有 ##、只有 ### 小节时，每个 ### 一条卡；标题去末尾括号。"""
    from server.services.canon_sync import _parse_canon_md

    text = (
        "# 设定\n\n"
        "### 地点（老城区）\n雨夜的旧书店，门口挂着黄铜铃。\n\n"
        "### 人物风貌\n进门先看见玻璃柜里的旧表。\n\n"
        "### 物件\n一只掉漆的旅行袋。\n"
    )
    cards = _parse_canon_md(text, "setting")
    titles = [t for t, _ in cards]
    assert titles == ["地点", "人物风貌", "物件"], cards
    assert not any("全文" in t for t, _ in cards)


def test_r10_p2_03_h2_takes_precedence_h3_is_inline():
    """有 ## 时按 ## 分段，### 只是段内子标题，不单独出卡。"""
    from server.services.canon_sync import _parse_canon_md

    text = (
        "# 设定\n\n"
        "## 地点\n### 街角\n书店在街角。\n### 周边\n巷子很窄。\n\n"
        "## 天气\n常年下雨，空气潮湿。\n"
    )
    cards = _parse_canon_md(text, "setting")
    titles = [t for t, _ in cards]
    assert titles == ["地点", "天气"], cards
    assert "街角" not in titles and "周边" not in titles


def test_r10_p2_03_sync_is_idempotent_and_stale_cards_removed(client, auth, book):
    """重复 sync 不新增重复卡；删掉的小节要清掉旧索引。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    three = (
        "# 设定\n\n"
        "### 地点\n雨夜书店。\n\n### 人物\n进门是玻璃柜。\n\n### 物件\n黄铜门铃。\n"
    )
    _write(root / "canon" / "设定.md", three)

    r1 = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
    assert r1.status_code == 200, r1.text
    assert r1.json()["counts"].get("setting") == 3

    r2 = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["counts"].get("setting") == 3
    assert body2["created"] == 0, body2

    # 删掉一个小节后再 sync：旧卡必须被清掉，不能残留重复/幽灵卡
    two = "# 设定\n\n### 地点\n雨夜书店。\n\n### 人物\n进门是玻璃柜。\n"
    _write(root / "canon" / "设定.md", two)
    r3 = client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)
    assert r3.status_code == 200, r3.text
    body3 = r3.json()
    assert body3["counts"].get("setting") == 2, body3
    assert body3["stale_removed"] >= 1, body3

    rows = client.get(f"/api/books/{bid}/assets", headers=auth).json()["assets"]
    names = [a["name"] for a in rows if a["kind"] == "setting"]
    assert "设定：物件" not in names
    assert set(names) == {"设定：地点", "设定：人物"}


# ============ R10-P2-05 悬念 F 编号自然升序 ============


def test_r10_p2_05_suspense_natural_order(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    _write(
        root / "canon" / "伏笔.md",
        "# 伏笔\n\n"
        "- F4｜第四条线索，埋设：卷一。\n"
        "- F1｜第一条线索，埋设：卷一。\n"
        "- F3｜第三条线索，埋设：卷一。\n"
        "- F2｜第二条线索，埋设：卷一。\n",
    )
    client.post(f"/api/books/{bid}/assets/sync-canon", headers=auth)

    # 两张非 F 悬念卡，验证它们排在 F 条目之后、且保持原相对顺序
    for nm in ("线索：甲", "线索：乙"):
        pr = client.post(
            f"/api/books/{bid}/assets",
            json={"kind": "suspense", "name": nm, "summary": "非 F 条目"},
            headers=auth,
        )
        assert pr.status_code == 200, pr.text

    rows = client.get(f"/api/books/{bid}/assets?kind=suspense", headers=auth).json()["assets"]
    names = [a["name"] for a in rows]
    f_names = [n for n in names if n.startswith("伏笔：F")]
    other = [n for n in names if not n.startswith("伏笔：F")]
    assert f_names == ["伏笔：F1", "伏笔：F2", "伏笔：F3", "伏笔：F4"], names
    # 非 F 条目保持 DB 原序（updated_at desc：后建的在前），不参与 F 编号排序
    assert other == ["线索：乙", "线索：甲"], names


# ============ R10-P2-06 0 字节不产 .bak ============


def test_r10_p2_06_adopt_does_not_create_zero_byte_bak(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)

    # 1) 目标非空：采纳必须备份，且 .bak 字节数等于原文件
    old_text = "旧稿原文，一共这么多字。"
    client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "一", "text": old_text},
                headers=auth)
    name1 = _mk_draft(root, 1, "采纳后的新正文内容。")
    r = client.post(f"/api/books/{bid}/drafts/{name1}/adopt", headers=auth)
    assert r.status_code == 200, r.text

    baks = list((root / "chapters").glob("*.bak"))
    assert len(baks) == 1, [b.name for b in baks]
    assert baks[0].stat().st_size == len(old_text.encode("utf-8")), baks[0].name
    assert baks[0].stat().st_size > 0

    # 2) 目标 0 字节：直接覆盖，不生成 .bak
    client.post(f"/api/books/{bid}/chapters", json={"number": 2, "title": "二", "text": ""},
                headers=auth)
    name2 = _mk_draft(root, 2, "空目标被采纳后的正文。")
    r2 = client.post(f"/api/books/{bid}/drafts/{name2}/adopt", headers=auth)
    assert r2.status_code == 200, r2.text
    baks2 = [b for b in (root / "chapters").glob("*.bak")]
    assert len(baks2) == 1, [b.name for b in baks2]  # 仍是上一步那一张，没有新增 0 字节 bak


def test_r10_p2_06_chapter_save_backup_guard_regression(client, auth, book):
    """chapters.py 保存路径同类保护回归：非空才备份；0 字节目标不产 .bak。"""
    bid = book["id"]
    root = _root(client, auth, bid)

    # 非空 → 备份字节数等于保存前原文
    old_text = "保存前的原文内容。"
    client.post(f"/api/books/{bid}/chapters", json={"number": 3, "title": "三", "text": old_text},
                headers=auth)
    before = (root / "chapters" / "第03章.md").stat().st_size
    r = client.patch(f"/api/books/{bid}/chapters/3", json={"text": "保存后的新正文。"},
                     headers=auth)
    assert r.status_code == 200, r.text
    baks = list((root / "chapters").glob("第03章*.bak"))
    assert len(baks) == 1, [b.name for b in baks]
    assert baks[0].stat().st_size == before
    assert baks[0].stat().st_size > 0

    # 0 字节 → 不备份
    client.post(f"/api/books/{bid}/chapters", json={"number": 4, "title": "四", "text": ""},
                headers=auth)
    r2 = client.patch(f"/api/books/{bid}/chapters/4", json={"text": "空章保存后的正文。"},
                      headers=auth)
    assert r2.status_code == 200, r2.text
    assert not list((root / "chapters").glob("第04章*.bak"))


# ============ R10-P2-09 装配以 伏笔.md 为人源 ============


def test_r10_p2_09_context_uses_foreshadow_md_without_json(client, auth, book):
    bid = book["id"]
    root = _root(client, auth, bid)
    _write(
        root / "canon" / "伏笔.md",
        "# 伏笔\n\n"
        "- F1｜五人签名的同一只手，埋设：卷一。\n"
        "- F2｜三本未归档登记簿，埋设：卷一。\n",
    )
    # 刻意不写 foreshadow.json：旧口径只读 json 会报“缺伏笔”，新口径必须读 md。
    assert not (root / "canon" / "foreshadow.json").exists()

    ctx = client.get(f"/api/books/{bid}/chapters/1/context", headers=auth).json()
    by = {p["label"]: p for p in ctx["parts"]}
    fore = by["本章相关伏笔"]
    assert fore["missing"] is False, fore
    assert fore["bytes"] > 0, fore
    assert "F1" in fore["text"] and "F2" in fore["text"], fore["text"]


def test_r10_p2_09_md_with_zero_items_does_not_fallback_to_stale_json(tmp_path: Path):
    """伏笔.md 存在但 0 条 F 时，不回落 stale/旧 foreshadow.json（T1 代码闭环）。"""
    from server.services.canon_sync import load_foreshadow_items

    _write(tmp_path / "canon" / "伏笔.md", "# 伏笔\n\n（本章还没有列任何 F 条目）\n")
    _write(
        tmp_path / "canon" / "foreshadow.json",
        json.dumps({"items": [{"id": "F9", "content": "旧快照幽灵条目"}]}, ensure_ascii=False),
    )
    items = load_foreshadow_items(tmp_path)
    assert items == [], [it["id"] for it in items]


# ============ R10-P2-10 planted_chapter 从章纲卡回填 ============


def test_r10_p2_10_planted_chapter_from_chapter_card(tmp_path: Path):
    from server.services.canon_sync import load_foreshadow_items

    _write(
        tmp_path / "canon" / "伏笔.md",
        "# 伏笔\n\n"
        "- F1｜显式埋设第三条，埋设：第3章。\n"
        "- F2｜待回填，第一章出现。\n"
        "- F3｜待回填，第一章先出现，第二章再起。\n"
        "- F4｜兼容旧路径章纲卡。\n",
    )
    _write(
        tmp_path / "outlines" / "02_章纲卡" / "第01章.md",
        "# 第01章\n\n## 【本章伏笔】\n- F2 前置铺垫。\n- F3 氛围带出。\n",
    )
    _write(
        tmp_path / "outlines" / "02_章纲卡" / "第02章.md",
        "# 第02章\n\n## 【本章伏笔】\n- F3 再次出现。\n",
    )
    _write(
        tmp_path / "outlines" / "第02章.md",
        "# 第02章（旧路径）\n\n## 【本章伏笔】\n- F4 旧路径回填。\n",
    )

    items = {it["id"]: it for it in load_foreshadow_items(tmp_path)}

    # 显式「埋设：第N章」优先，不被章纲卡覆盖
    assert items["F1"]["planted_chapter"] == 3
    assert items["F1"]["planted_source"] == "canon/伏笔.md"

    # 0 章号 → 章纲卡最早出现章号回填
    assert items["F2"]["planted_chapter"] == 1
    assert items["F2"]["planted_source"] == "outlines/02_章纲卡/第01章.md#本章伏笔"
    # F3 第一章已出现，不能被第二章覆盖
    assert items["F3"]["planted_chapter"] == 1
    assert items["F3"]["planted_source"] == "outlines/02_章纲卡/第01章.md#本章伏笔"
    # 兼容旧书路径 outlines/第NN章.md
    assert items["F4"]["planted_chapter"] == 2
    assert "第02章.md#本章伏笔" in items["F4"]["planted_source"]


def test_r10_p2_10_archive_snapshot_carries_backfilled_chapter(tmp_path: Path):
    """档案构建写派生快照时，回填的章号必须带进去（不再全 0）。"""
    from server.services.archive_build_service import build_archive

    _write(tmp_path / "canon" / "角色.md", "# 角色\n\n## 林晚\n修复师。\n")
    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n书店。\n")
    _write(
        tmp_path / "canon" / "伏笔.md",
        "# 伏笔\n\n- F2｜待回填，第一章出现。\n",
    )
    _write(
        tmp_path / "outlines" / "02_章纲卡" / "第01章.md",
        "# 第01章\n\n## 【本章伏笔】\n- F2 前置铺垫。\n",
    )
    _write(tmp_path / "chapters" / "第01章.md", "林晚走进书店，翻开一本旧书。\n")

    rep = build_archive(tmp_path)
    assert rep["ok"] is True
    snap = json.loads((tmp_path / "canon" / "foreshadow.json").read_text(encoding="utf-8"))
    f2 = [x for x in snap["items"] if x["id"] == "F2"][0]
    assert f2["planted_chapter"] == 1
    assert f2["planted_source"] == "outlines/02_章纲卡/第01章.md#本章伏笔"


# ============ R10-P2-11 变化句完整 + 关系段不冒充身份 ============


def test_r10_p2_11_archive_change_sentences_complete(tmp_path: Path):
    from server.services.archive_build_service import build_archive
    from server.services.archive_service import build_chapter_archive

    _write(
        tmp_path / "canon" / "角色.md",
        "# 角色\n\n"
        "## 林晚\n- **身份**：29 岁，市图书馆古籍修复师。\n\n"
        "## 阿棠\n- **身份**：旅馆侍应生。\n",
    )
    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n雨夜书店。\n")
    long_clause = "她发现书脊夹层里藏着一张泛黄的旧照片" + "，" + "细节很多" * 30
    _write(
        tmp_path / "chapters" / "第01章.md",
        f"”林晚发现书脊上刻着妹妹的名字。{long_clause}。\n\n"
        "阿棠站在柜台后面，没有说话。\n",
    )

    rep = build_archive(tmp_path)
    assert rep["ok"] is True
    state = json.loads((tmp_path / "canon" / "character_state.json").read_text(encoding="utf-8"))
    linwan = state["characters"]["林晚"]
    rec = linwan[0]["state"]

    # 变化句：不以孤立引号/分号/逗号开头或结尾；超长句按边界收束并补句号
    for s in rec["changes"]:
        assert s[:1] not in "”“'‘’；;，,", s
        assert s[-1:] not in "”“'‘’；;，,", s
        assert not s.startswith("**"), s
    joined = " ".join(rec["changes"])
    assert "”" not in joined, joined

    # 阿棠只有出场、没有变化动词 → 中性句，不用出场次数冒充
    atang = state["characters"]["阿棠"][0]["state"]
    assert atang["condition"] == "本章仅出场，未提取到明确处境变化"
    assert atang["changes"] == []

    # 档案装配：身份描述进「出场人物」段，不混进「关系」段
    arch = build_chapter_archive(tmp_path, 1)
    texts = {s["tag"]: s["text"] for s in arch["sections"]}
    if "关系" in texts:
        assert "身份：" not in texts["关系"], texts["关系"]
    assert "出场人物" in texts, texts
    assert "林晚" in texts["出场人物"]
    assert "身份：" in texts["出场人物"]
