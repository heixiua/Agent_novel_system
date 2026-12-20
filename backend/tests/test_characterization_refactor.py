"""重构前的特征测试（Characterization Test）。

只记录“当前真实行为”，不评判对错；发现疑似历史 bug 的地方用注释标注。
后续拆分 production.py / book_bootstrap_service.py 时，这些断言必须原样通过。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace


def _minimal_card(chapter: int = 1) -> dict:
    sections = [
        "## 一、本章必发生的 3 件事\n\n1. 周砚翻开税册，夹页露出朱字。（来源：第1卷卷纲第1章章位表）\n2. 朱字无人认，户房众人互相推诿。（来源：故事线·悬疑线节点）\n3. 周砚接下核税差事，发现纸是真的。（来源：第1章种子）",
        "## 二、必须扣留（信息边界）\n\n- 本章不许说出朱字是谁写的。\n- 周砚还不知道朱字能改差事。\n- 不许出现“考成簿”三个字。",
        "## 三、章末停点\n\n他把纸夹回册子，门外有人叫他的名字。",
        "## 四、视角与 POV 不知道什么\n\n- POV：周砚\n- POV 本章不知道：1. 朱字是谁写的；2. 朱字能改差事。",
        "## 五、给写手的口气与拍感\n\n念给写手听：周砚嘴硬心软，嘴上先顶一句，手上却把纸边抹平；户房的人说话带县衙油滑气。节奏从慢翻册子起，到看见朱字收紧。",
    ]
    return {
        "chapter_title": f"第{chapter}章 朱字",
        "chapter_card_md": f"# 章纲卡 · 第{chapter:02d}章《朱字》\n\n" + "\n\n".join(sections),
        "chapter_cast": [{"name": "周砚", "level": "A", "purpose": "POV"}],
        "foreshadows": [{
            "content": "考成簿上的朱字只有周砚能看见",
            "type": "through_object",
            "planted_chapter": chapter,
            "planned_recover_chapter": chapter + 3,
        }],
    }


def test_characterization_context_route_shape(client, auth, book):
    """GET /context：结构、预算字段、parts 顺序与缺失标记固定。"""
    bid = book["id"]
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    root = Path((info.get("book") or info)["content_root"])
    (root / "outlines" / "02_章纲卡").mkdir(parents=True, exist_ok=True)
    (root / "outlines" / "02_章纲卡" / "第01章.md").write_text(
        "# 第1章章纲卡\n\n## 本章目标\n\n核税。\n", encoding="utf-8")
    (root / "canon").mkdir(parents=True, exist_ok=True)
    (root / "canon" / "口径表.md").write_text("# 口径表\n\n短句。\n", encoding="utf-8")

    r = client.get(f"/api/books/{bid}/chapters/1/context", headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["chapter"] == 1
    assert isinstance(data["parts"], list) and data["parts"]
    assert data["total_bytes"] == sum(p["bytes"] for p in data["parts"])
    assert data["budget"] == 32000
    assert data["within_budget"] == (data["total_bytes"] <= data["budget"])
    assert data["missing"] == [p["label"] for p in data["parts"] if p["missing"]]
    assert data["optional_missing"] == [p["label"] for p in data["parts"] if p.get("optional_missing")]
    labels = [p["label"] for p in data["parts"]]
    assert labels[0].startswith("章纲卡")
    assert any(x.startswith("口径表") for x in labels)
    for p in data["parts"]:
        assert {"label", "source", "bytes", "missing", "optional",
                "optional_missing", "preview", "text"} <= set(p)


def test_characterization_adopt_draft_requires_human_ok_for_unpassed_check(client, auth, book):
    """采纳草稿：check.pass=false 时不再静默放行（2026-12-19 A1 人审闸口）。

    历史行为（已被用户拍板收紧）：旧 adopt_draft 只校验 text/chapter，不读 check.pass，
    评审 pass=false 仍会写正式章（第 1 章 P1=0/P2=6 即此路径）。
    现行为：默认 409 拒绝；显式 human_ok=true 才放行且章节状态记 review。
    """
    bid = book["id"]
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    root = Path((info.get("book") or info)["content_root"])
    (root / "drafts").mkdir(parents=True, exist_ok=True)
    text = "第1章特征稿。周砚把册页合上。"
    draft = {
        "chapter": 1,
        "text": text,
        "instruction": "",
        "created_at": "2026-12-14T00:00:00",
        "check": {"ok": True, "pass": False, "p1_count": 0, "p2_count": 6,
                  "issues": [{"level": "P2", "type": "声纹", "why": "示例"}],
                  "summary": "需小修"},
    }
    (root / "drafts" / "ch01_characterization.json").write_text(
        json.dumps(draft, ensure_ascii=False), encoding="utf-8")

    r = client.post(f"/api/books/{bid}/drafts/ch01_characterization.json/adopt", headers=auth)
    assert r.status_code == 409, r.text

    r2 = client.post(f"/api/books/{bid}/drafts/ch01_characterization.json/adopt",
                     json={"human_ok": True}, headers=auth)
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["ok"] is True
    assert body["check_pass"] is False and body["status"] == "review"
    assert body["adopted_to"] == "chapters/第01章.md"
    assert (root / "chapters" / "第01章.md").read_text(encoding="utf-8") == text
    assert body["archive"]["ok"] is True


def test_characterization_write_card_file_set(tmp_path: Path):
    """一键开书章纲卡：第 1 章固定落这 3 个文件，正文卡路径固定。"""
    from server.services.book_bootstrap_service import write_card

    (tmp_path / "canon").mkdir()
    files = write_card(SimpleNamespace(content_root=str(tmp_path)), _minimal_card(1), chapter=1)
    assert set(files) == {
        "outlines/02_章纲卡/第01章.md",
        "canon/chapter_cast_第01章.md",
        "canon/foreshadow.json",
        "canon/伏笔.md",
    }
    assert (tmp_path / "outlines" / "02_章纲卡" / "第01章.md").is_file()
    assert (tmp_path / "canon" / "chapter_cast_第01章.md").is_file()
    assert (tmp_path / "canon" / "foreshadow.json").is_file()
    assert (tmp_path / "canon" / "伏笔.md").is_file()
    card = (tmp_path / "outlines" / "02_章纲卡" / "第01章.md").read_text(encoding="utf-8")
    assert card.startswith("# 章纲卡 · 第01章")
