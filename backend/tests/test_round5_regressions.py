"""第五轮回归：真实伏笔解析 / 共享卡 / 撤销 / 标题 / 用量书号。"""
from __future__ import annotations

import json
import os
from pathlib import Path

FIX = Path(__file__).resolve().parent / "fixtures" / "round5_fubi_real.md"


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def test_real_foreshadow_file_parses_all_eight():
    """必须用第四轮真实 AI 输出：F1｜、F2｜、F3｜、F7｜、F8｜、F4：… 混排 8 条。"""
    from server.services.canon_sync import parse_foreshadow_md

    text = FIX.read_text(encoding="utf-8")
    items = parse_foreshadow_md(text)
    assert [i["id"] for i in items] == ["F1", "F2", "F3", "F7", "F8", "F4", "F5", "F6"]
    assert len(items) == 8
    assert all(i["body"] for i in items)
    assert any("｜" in i["body"] for i in items[:5])


def test_foreshadow_mixed_separators_and_empty_body():
    """分隔符混排：全角竖线/半角竖线/冒号/顿号/点号/空格都要认，空正文保留条目。"""
    from server.services.canon_sync import parse_foreshadow_md

    text = (
        "- F1：冒号正文\n"
        "- F2、顿号正文\n"
        "- F3｜全角竖线正文\n"
        "- F4| 半角竖线正文\n"
        "- F5. 点号正文\n"
        "- F6 \n"
        "- F7 空格正文\n"
    )
    items = parse_foreshadow_md(text)
    assert [i["id"] for i in items] == ["F1", "F2", "F3", "F4", "F5", "F6", "F7"]
    bodies = {i["id"]: i["body"] for i in items}
    assert bodies["F1"] == "冒号正文"
    assert bodies["F2"] == "顿号正文"
    assert bodies["F3"] == "全角竖线正文"
    assert bodies["F4"] == "半角竖线正文"
    assert bodies["F5"] == "点号正文"
    assert bodies["F6"] == ""
    assert bodies["F7"] == "空格正文"


def test_canon_assets_suspense_count_matches_lines(tmp_path: Path):
    from server.services.canon_sync import collect_from_canon

    _write(tmp_path / "canon" / "伏笔.md", FIX.read_text(encoding="utf-8"))
    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n雨夜书店。\n")
    _write(tmp_path / "canon" / "角色.md", "# 角色\n\n## 林晚\n29 岁，修复师。\n")
    rows = collect_from_canon(tmp_path)
    suspense = [r for r in rows if r["kind"] == "suspense"]
    assert len(suspense) == 8, [r["name"] for r in suspense]
    assert [r["name"] for r in suspense] == [f"伏笔：F{i}" for i in (1, 2, 3, 7, 8, 4, 5, 6)]
    assert not any("全文" in r["name"] for r in suspense)


def test_archive_cast_is_clean_and_changes_are_not_counts(tmp_path: Path):
    from server.services.archive_build_service import build_archive
    from server.services.archive_service import build_chapter_archive

    _write(tmp_path / "canon" / "角色.md", """# 角色

## 林晚
- **身份**：29 岁，市图书馆古籍修复师，妹妹失踪。
- **与书店的关系**：暴雨夜误入，成为第一位见证者。
""")
    _write(tmp_path / "canon" / "设定.md", "# 设定\n\n## 地点\n雨夜书店。\n")
    _write(tmp_path / "canon" / "伏笔.md", "# 伏笔\n\n- F1：灯与雨同步｜第1章埋——状态：待回收。\n")
    _write(tmp_path / "chapters" / "第01章.md", "林晚走进书店，听见自己笑了一声。\n\n她发现书脊上有妹妹的名字。\n")
    build_archive(tmp_path)
    cast = (tmp_path / "canon" / "chapter_cast_第01章.md").read_text(encoding="utf-8")
    assert "**" not in cast
    assert "身份：身份" not in cast
    assert "暴雨夜误入" in cast

    ch = build_chapter_archive(tmp_path, 1)
    texts = {s["tag"]: s["text"] for s in ch["sections"]}
    assert "变化" in texts
    assert "出场" not in texts["变化"]
    assert "听见" in texts["变化"]


def test_chapter_title_from_outline_card(tmp_path: Path):
    from server.routers.chapters import _title_from_outline

    _write(tmp_path / "outlines" / "02_章纲卡" / "第01章.md",
           "# 第01章《拆迁通知》\n\n## 本章目标\n推进。\n")
    assert _title_from_outline(tmp_path, 1) == "拆迁通知"


def test_missing_explicit_model_reports_instead_of_silent_fallback(monkeypatch):
    from server.services import llm_service as L

    monkeypatch.setattr(L, "_tier_for_model", lambda m: None)
    r = L._chat("writer", [{"role": "user", "content": "x"}], model="ghost-model")
    assert r["ok"] is False
    assert r["error_code"] == "MODEL_NOT_CONFIGURED"
    assert "ghost-model" in r["error"]


def test_unreachable_custom_model_fails_with_clear_error_and_no_draft(client, auth, book):
    """错误/不可达通道必须明确失败，不静默 fallback、不落半章草稿。"""
    bid = book["id"]
    model = f"dead-{os.urandom(3).hex()}"
    add = client.post("/api/settings/custom-models", json={
        "provider": "deadgw", "model": model,
        "base_url": "http://127.0.0.1:1/v1", "api_key": "sk-dead",
    }, headers=auth)
    assert add.status_code == 200, add.text
    assert add.json()["verified"] is False
    patch = client.patch("/api/settings", json={"values": {"model.writer": model}}, headers=auth)
    assert patch.status_code == 200, patch.text

    root = _content_root(client, auth, bid)
    c = client.post(f"/api/books/{bid}/chapters", json={"number": 1, "title": "断链", "text": ""},
                    headers=auth)
    assert c.status_code == 200, c.text
    r = client.post(f"/api/books/{bid}/chapters/1/generate",
                    json={"instruction": "写一章"}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("ok") is False, body
    assert body.get("error"), body
    assert not list((root / "drafts").glob("*.json")), "失败时不能留下半章草稿"
    assert (root / "chapters" / "第01章.md").read_text(encoding="utf-8") == "", "失败时不能改正文"


def test_web_invalid_token_maps_to_auth_expired(monkeypatch, tmp_path: Path):
    from lib.config import settings
    from server.services import llm_service as L
    from server.services import web_ai_gateway as G

    monkeypatch.setattr(settings, "novel_config_dir", str(tmp_path))
    _write(tmp_path / "providers.json", json.dumps({
        "providers": {"web_gateway": {"surface": {"deepseek-web": {"models": ["deepseek-chat"]}}}}
    }))

    class DummyClient:
        def chat_completion(self, payload):
            return {"error": "INVALID_TOKEN"}

    class DummyAccount:
        account = {"provider": "deepseek", "id": "a1"}
        client = DummyClient()

    class DummyRegistry:
        def available(self):
            return [DummyAccount()]

    monkeypatch.setitem(G._STATE, "registry", DummyRegistry())
    r = L._chat_web_gateway({"model": "deepseek-chat", "temperature": 0.4},
                            "writer", [{"role": "user", "content": "x"}], 100, 5)
    assert r["ok"] is False
    assert r["error_code"] == "AUTH_EXPIRED"
    assert r["auth_error"] is True
    assert "登录" in r["error"]
    assert r["upstream_error"] == "INVALID_TOKEN"


def test_chat_sets_book_context_for_usage(client, auth, book, monkeypatch):
    from server.services import llm_service as L

    bid = book["id"]
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "书号上下文"},
                      headers=auth).json()["session_id"]
    seen: list[str] = []

    def fake_chat(role, messages, **kwargs):
        seen.append(L._BOOK_ID_CTX.get())
        return {"ok": True, "text": "收到", "model": "stub"}

    monkeypatch.setattr(L, "_chat", fake_chat)
    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                    json={"content": "你好"}, headers=auth)
    assert r.status_code == 200, r.text
    assert seen == [bid]


def _proposal_text(target: str, content: str) -> str:
    p = {"op": "write_asset", "target": target, "content": content, "reason": "测试"}
    return "确认一下。\n\n<<PROPOSE>>\n" + json.dumps(p, ensure_ascii=False) + "\n<<END>>"


def _content_root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def test_undo_new_file_deletes_instead_of_writing_empty(client, auth, book, monkeypatch):
    from server.services import llm_service as L

    bid = book["id"]
    root = _content_root(client, auth, bid)
    target = root / "canon" / "伏笔.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    assert not target.exists()

    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": _proposal_text("canon/伏笔.md", "# 伏笔\n\n- F1：测试｜第1章埋。\n"),
        "model": "stub",
    })
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "撤销新建"},
                      headers=auth).json()["session_id"]
    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                    json={"content": "写伏笔"}, headers=auth)
    assert r.status_code == 200, r.text
    mid = r.json()["message"]["id"]
    c = client.post(f"/api/books/{bid}/chat/messages/{mid}/confirm", headers=auth)
    assert c.status_code == 200, c.text
    rid = c.json()["revert_id"]
    assert target.read_text(encoding="utf-8").startswith("# 伏笔")

    u = client.post(f"/api/books/{bid}/chat/reverts/{rid}/undo", headers=auth)
    assert u.status_code == 200, u.text
    assert u.json()["action"] == "deleted"
    assert not target.exists(), "新建文件撤销后必须删除，不能留下 0 字节文件"


def test_undo_existing_file_restores_backup_and_checks_it(client, auth, book, monkeypatch):
    from server.services import llm_service as L

    bid = book["id"]
    root = _content_root(client, auth, bid)
    target = root / "canon" / "设定.md"
    _write(target, "# 设定\n\n## 地点\n旧内容。\n")

    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": _proposal_text("canon/设定.md", "# 设定\n\n## 地点\n新内容。\n"),
        "model": "stub",
    })
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "撤销覆盖"},
                      headers=auth).json()["session_id"]
    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                    json={"content": "改设定"}, headers=auth)
    mid = r.json()["message"]["id"]
    c = client.post(f"/api/books/{bid}/chat/messages/{mid}/confirm", headers=auth)
    assert c.status_code == 200, c.text
    rid = c.json()["revert_id"]
    assert "新内容" in target.read_text(encoding="utf-8")

    u = client.post(f"/api/books/{bid}/chat/reverts/{rid}/undo", headers=auth)
    assert u.status_code == 200, u.text
    assert "旧内容" in target.read_text(encoding="utf-8")


def test_undo_existing_file_refuses_missing_or_corrupt_backup(client, auth, book, monkeypatch):
    from server.services import llm_service as L

    bid = book["id"]
    root = _content_root(client, auth, bid)
    target = root / "canon" / "设定.md"
    _write(target, "# 设定\n\n## 地点\n原样。\n")

    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": _proposal_text("canon/设定.md", "# 设定\n\n## 地点\n改写。\n"),
        "model": "stub",
    })
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "坏备份"},
                      headers=auth).json()["session_id"]
    mid = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                      json={"content": "改设定"}, headers=auth).json()["message"]["id"]
    c = client.post(f"/api/books/{bid}/chat/messages/{mid}/confirm", headers=auth)
    assert c.status_code == 200, c.text
    rid = c.json()["revert_id"]
    backup = root / c.json()["backup"]
    assert backup.is_file()

    backup.unlink()
    missing = client.post(f"/api/books/{bid}/chat/reverts/{rid}/undo", headers=auth)
    assert missing.status_code == 409, missing.text
    assert "备份文件不存在" in missing.text
    assert "改写" in target.read_text(encoding="utf-8"), "拒绝撤销时不能改动目标文件"

    backup.write_bytes(b"corrupt")
    bad = client.post(f"/api/books/{bid}/chat/reverts/{rid}/undo", headers=auth)
    assert bad.status_code == 409, bad.text
    assert "校验失败" in bad.text
    assert "改写" in target.read_text(encoding="utf-8"), "校验失败时不能写空/写坏目标文件"
