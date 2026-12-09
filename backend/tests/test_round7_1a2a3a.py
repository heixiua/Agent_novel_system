"""1A/3A 的确定性回归：补卡写盘、设定候选校验、设定进入装配上下文。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace


def _card(chapter: int = 4) -> dict:
    return {
        "chapter_title": f"第{chapter}章 雨夜对账",
        "chapter_card_md": (
            f"# 章纲卡 · 第{chapter:02d}章《雨夜对账》\n\n"
            "## 一、章节作用\n让主角拿到新证据。\n\n"
            "## 二、章节梗概\n1. 主角回到药庐。\n2. 发现账册缺页。\n\n"
            "## 三、场景拍\n- 地点：药庐\n- POV：陆簿评\n- 目标：找账册\n- 冲突：有人先到\n- 转折：账册缺页\n- 结果：拿到残页\n- 伏笔：残页上的印\n\n"
            "## 四、给写手的硬规则\n- 第三人称限知。\n- 单段长度按本书风格范式执行。\n- 章末留钩子。\n\n"
            "## 五、章末钩子\n缺页是谁撕的？\n\n"
            "## 六、本章起讫状态（含情绪起讫）\n从查账的笃定 → 发现缺页后的发凉。\n\n"
            "## 七、独立成章的依据\n拿到残页是下一章查印的前提，不能并进上一章。\n\n"
            "## 八、厚写与压缩安排\n厚写翻账与发现缺页；压缩回药庐的路。\n\n"
            "## 九、本章情绪任务\n让读者先觉得账能对上，再让他发现对不上。\n\n"
            "## 十、章尾收尾（具体到最后一拍）\n他把残页对着灯，看清半枚印。\n\n"
            "## 十一、章尾承诺与信息缺口\n承诺：残页能指认一个人；缺口：印是谁的。\n\n"
            "## 十二、信息边界\n只说残页有印，不许说印属谁。\n"
        ),
        "chapter_cast": [{"name": "陆簿评", "level": "A", "purpose": "POV"}],
        "foreshadows": [{"content": "残页上的半枚印章", "type": "through_object", "planted_chapter": chapter, "planned_recover_chapter": 0}],
    }


def test_write_card_chapter4_keeps_existing_foreshadow(tmp_path: Path):
    from server.services.book_bootstrap_service import write_card

    (tmp_path / "canon").mkdir()
    old = "# 伏笔\n\n- F001｜旧伏笔｜类型：single_beat｜埋设：第1章｜状态：待回收｜回收：待定\n"
    (tmp_path / "canon" / "伏笔.md").write_text(old, encoding="utf-8")

    files = write_card(SimpleNamespace(content_root=str(tmp_path)), _card(4), chapter=4)

    card = tmp_path / "outlines" / "02_章纲卡" / "第04章.md"
    cast = tmp_path / "canon" / "chapter_cast_第04章.md"
    assert card.is_file() and "# 章纲卡" in card.read_text(encoding="utf-8")
    assert cast.is_file() and "陆簿评" in cast.read_text(encoding="utf-8")
    fore = (tmp_path / "canon" / "伏笔.md").read_text(encoding="utf-8")
    assert "F001" in fore and "旧伏笔" in fore, "后续章补卡不能覆盖已有伏笔"
    assert "F002" in fore and "残页上的半枚印章" in fore, "新伏笔应追加"
    assert "outlines/02_章纲卡/第04章.md" in files


def test_has_chapter_card_rejects_empty_file(tmp_path: Path):
    from server.services import chapter_card_service as C

    p = tmp_path / "outlines" / "02_章纲卡" / "第05章.md"
    p.parent.mkdir(parents=True)
    p.write_text("", encoding="utf-8")
    assert C.has_chapter_card(tmp_path, 5) is False
    p.write_text("# 章纲卡 · 第05章\n\n## 一、章节作用\n有内容\n", encoding="utf-8")
    assert C.has_chapter_card(tmp_path, 5) is True


def test_ensure_chapter_card_generates_on_missing(tmp_path: Path, monkeypatch):
    from server.services import chapter_card_service as C

    root = tmp_path
    (root / "canon").mkdir()
    (root / "canon" / "口径表.md").write_text("硬规则：不得出现现代物品。", encoding="utf-8")
    (root / "canon" / "characters.json").write_text(
        json.dumps({"characters": [{"id": "陆簿评", "tier": "A", "role": "账房"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "outlines" / "01_大纲与规划").mkdir(parents=True)
    (root / "outlines" / "01_大纲与规划" / "世界观设定.md").write_text("架空王朝。", encoding="utf-8")
    (root / "outlines" / "01_大纲与规划" / "总纲_第1卷.md").write_text("卷纲：查账。", encoding="utf-8")
    (root / "chapters").mkdir()
    (root / "chapters" / "第03章.md").write_text("上一章结尾。", encoding="utf-8")

    raw = _card(4)
    payload = json.dumps(raw, ensure_ascii=False)

    from server.services import llm_service

    monkeypatch.setattr(llm_service, "_chat", lambda *a, **k: {"ok": True, "text": payload, "model": "fake"})
    monkeypatch.setattr(llm_service, "resolve_model_for_role", lambda *a, **k: _async("fake"))
    monkeypatch.setattr(llm_service, "resolve_temperature_for_role", lambda *a, **k: _async(0.4))

    class Hooks:
        def cancelled(self):
            return False

        def progress(self, *a, **k):
            return None

        def checkpoint(self, *a, **k):
            return None

    book = SimpleNamespace(
        content_root=str(root), owner_id="u1", name="测试书", genre="玄幻", style="冷硬"
    )
    out = asyncio.run(C.ensure_chapter_card(book, 4, "让主角查到账册缺页", Hooks()))
    assert out["ok"] and out["generated"] is True
    assert (root / "outlines" / "02_章纲卡" / "第04章.md").is_file()
    assert "第04章" in (root / "outlines" / "02_章纲卡" / "第04章.md").read_text(encoding="utf-8")


async def _async(value):
    return value


def test_asset_candidates_validate_evidence_and_duplicates():
    from server.services import asset_extract_service as A

    text = "陆簿评走进药庐，把青铜药碾放回木架，账册的残页压在碾槽底下。"
    raw = [
        {"kind": "place", "name": "物品：药庐", "summary": "主角查账的地方", "evidence": "陆簿评走进药庐", "confidence": "high"},
        {"kind": "item", "name": "青铜药碾", "summary": "压着残页的旧药碾", "evidence": "把青铜药碾放回木架", "confidence": "high"},
        {"kind": "item", "name": "编造的玉佩", "summary": "模型编的", "evidence": "他掏出一枚玉佩", "confidence": "high"},
        {"kind": "乱写", "name": "账册", "summary": "类型不在白名单", "evidence": "账册的残页", "confidence": "high"},
        {"kind": "item", "name": "青铜药碾", "summary": "同批重复", "evidence": "把青铜药碾放回木架", "confidence": "low"},
    ]
    valid, rejected = A.validate_candidates(raw, text, 3, existing={("item", "账册")})
    names = [(v["kind"], v["name"]) for v in valid]
    assert ("place", "药庐") in names
    assert ("item", "青铜药碾") in names
    assert len(valid) == 2
    assert any("证据不是本章原文" in x for x in rejected)
    assert any("未知类型" in x for x in rejected)
    assert any("重复" in x for x in rejected)


def test_asset_markdown_has_traceable_evidence():
    from server.services import asset_extract_service as A

    cand = {
        "kind": "place", "kind_label": "地点", "name": "药庐",
        "summary": "主角查账的地方", "evidence": "陆簿评走进药庐", "chapter": 3,
    }
    md = A.asset_markdown(cand)
    assert "# 药庐" in md and "陆簿评走进药庐" in md and "第3章" in md


def test_context_includes_accepted_setting(client, auth, book):
    bid = book["id"]
    r = client.post(
        f"/api/books/{bid}/assets",
        json={"kind": "place", "name": "药庐", "summary": "主角查账的地方"},
        headers=auth,
    )
    assert r.status_code == 200, r.text

    c = client.get(f"/api/books/{bid}/chapters/1/context", headers=auth)
    assert c.status_code == 200, c.text
    part = next(
        p for p in c.json()["parts"] if str(p.get("label") or "").startswith("已确认设定")
    )
    assert "药庐" in part["text"], "人工入库的设定必须进入下一章装配上下文"


def test_asset_extract_falls_back_to_assistant_model(client, auth, book, monkeypatch):
    """researcher 没配模型时，提炼必须复用 assistant 通道，不能掉进默认 API 链。"""
    bid = book["id"]
    info = book["resp"].get("book") or book["resp"]
    root = Path(info["content_root"])
    (root / "chapters").mkdir(parents=True, exist_ok=True)
    text = "陆簿评走进药庐，把青铜药碾放回木架。"
    (root / "chapters" / "第01章.md").write_text(text, encoding="utf-8")

    from server.services import llm_service

    calls = []

    async def fake_resolve(uid, role, *a, **k):
        calls.append(("resolve", role))
        return "" if role == "researcher" else "deepseek-chat"

    async def fake_temp(uid, role, *a, **k):
        return 0.3

    def fake_chat(role, messages, **kwargs):
        calls.append(("chat", role, kwargs.get("model")))
        payload = [{
            "kind": "place", "name": "药庐", "summary": "主角查账的地方",
            "evidence": "陆簿评走进药庐", "confidence": "high",
        }]
        return {"ok": True, "text": json.dumps(payload, ensure_ascii=False), "model": "fake"}

    monkeypatch.setattr(llm_service, "resolve_model_for_role", fake_resolve)
    monkeypatch.setattr(llm_service, "resolve_temperature_for_role", fake_temp)
    monkeypatch.setattr(llm_service, "_chat", fake_chat)

    r = client.post(f"/api/books/{bid}/assets/extract", json={"chapter": 1}, headers=auth)
    assert r.status_code == 200, r.text
    assert ("chat", "researcher", "deepseek-chat") in calls
    assert r.json()["valid_count"] == 1


def test_asset_extract_accept_writes_file_and_enters_context(client, auth, book):
    bid = book["id"]
    info = book["resp"].get("book") or book["resp"]
    root = Path(info["content_root"])
    (root / "chapters").mkdir(parents=True, exist_ok=True)
    text = "陆簿评走进执法堂，把暗红腰牌碎片放在案上。"
    (root / "chapters" / "第01章.md").write_text(text, encoding="utf-8")

    cand = {
        "kind": "place", "name": "执法堂", "summary": "宗门核验证物的权力机构",
        "evidence": "陆簿评走进执法堂", "confidence": "high", "chapter": 1,
    }
    r = client.post(
        f"/api/books/{bid}/assets/extract",
        json={"chapter": 1, "accept": [cand]},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] == 1 and data["created_items"][0]["name"] == "执法堂"
    rel = data["created_items"][0]["rel_path"]
    p = root / rel
    assert p.is_file() and "陆簿评走进执法堂" in p.read_text(encoding="utf-8")

    ctx = client.get(f"/api/books/{bid}/chapters/1/context", headers=auth)
    assert ctx.status_code == 200, ctx.text
    part = next(
        x for x in ctx.json()["parts"] if str(x.get("label") or "").startswith("已确认设定")
    )
    assert "执法堂" in part["text"]


