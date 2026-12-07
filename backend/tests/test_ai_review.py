"""DB-02 后端 AI 审稿 + 局部改写回归测试（内测清扫 20261207）。

契约见 `docs/reviews/内测清扫_DB-02_接口样例_20261208.md`：
- 局部改写：复用 `POST /api/books/{id}/ai/text-task`，`kind=rewrite_selection`
- AI 审稿：`POST /api/books/{id}/chapters/{n}/review`

规矩：
- LLM 一律 mock，不打真实上游；
- lib.*/server.* 只在函数/fixture 内 import（conftest 隔离约束）；
- 每次都用测试书/测试章，不碰真实书库。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

CHAPTER_TEXT = (
    "沈砚推开门，屋里没有人。"
    "他把伞靠在墙边，看见桌上有一封信。"
    "信封上没有署名，只压着一枚旧铜钱，铜钱边缘磨得发亮。"
)

# 刻意混入模型常见毛病：分类三种、原句套引号、第二条原句不在正文但前 20 字在、
# 第三条整句编造；依据里带一段引号内旧规则（用于 related 抽取）。
REVIEW_RAW = (
    "明确冲突|沈砚推开门，屋里没有人。|上一章写他坐轮椅，这里却站着推门，人物事实矛盾。|改成他扶着门框起身。\n"
    "需作者确认|“信封上没有署名，只压着一枚旧铜钱，铜钱边还会说话。”|前文没有交代“铜钱会自己发声”这条规则，证据不足。|确认铜钱是否真有异响。\n"
    "表达建议|他忽然想起三年前的旧案。|连续两句“他想起”，节奏重复。|删掉一句，用动作带出。\n"
)


def _root(client, auth, bid: str) -> Path:
    r = client.get(f"/api/books/{bid}", headers=auth)
    assert r.status_code == 200, r.text
    return Path(r.json()["book"]["content_root"])


def _mk_chapter(client, auth, bid: str, number: int, text: str) -> None:
    r = client.post(
        f"/api/books/{bid}/chapters",
        json={"number": number, "title": f"第{number}章", "text": text},
        headers=auth,
    )
    assert r.status_code == 200, r.text


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _mock_chat(monkeypatch, reply: str, model: str = "mock-model") -> None:
    from server.services import llm_service

    def _fake(role, messages, **kwargs):  # noqa: ANN001, ANN003
        return {"ok": True, "text": reply, "model": model, "tier_used": "mock", "degraded": False}

    monkeypatch.setattr(llm_service, "_chat", _fake)


@pytest.fixture()
def chapter_book(client, auth, book):
    """带第 1 章正文的测试书（审稿要求章节存在）。"""
    _mk_chapter(client, auth, book["id"], 1, CHAPTER_TEXT)
    return book


# ============ 任务 A：局部改写（复用 ai/text-task） ============


def test_rewrite_selection_ok_no_fence_no_file_write(client, auth, book, monkeypatch):
    bid = book["id"]
    root = _root(client, auth, bid)
    _mk_chapter(client, auth, bid, 1, CHAPTER_TEXT)
    ch_file = root / "chapters" / "第01章.md"
    before = _sha(ch_file)

    _mock_chat(monkeypatch, "```\n沈砚推开门，屋里空着。他把伞靠在墙边，看见桌上一封信。\n```")

    r = client.post(
        f"/api/books/{bid}/ai/text-task",
        json={
            "kind": "rewrite_selection",
            "text": "沈砚推开门，屋里没有人。",
            "instruction": "更克制一点",
            "before": "雨下了一夜。",
            "after": "他把伞靠在墙边。",
        },
        headers=auth,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["kind"] == "rewrite_selection"
    assert body["text"] and "```" not in body["text"]
    assert isinstance(body["latency"], (int, float)) and body["latency"] >= 0
    assert body["prompt"]["id"] == "rewrite.selection"
    assert body["prompt"]["version"] == "1.0.0"
    assert len(body["prompt"]["fingerprint"]) == 12
    # 不写正文：章节文件 hash 不变
    assert _sha(ch_file) == before


@pytest.mark.parametrize(
    "payload,needle",
    [
        ({"kind": "rewrite_selection", "text": "   ", "instruction": "改一下"}, "选中段为空"),
        ({"kind": "rewrite_selection", "text": "字" * 2001, "instruction": "改一下"}, "选中段过长"),
        ({"kind": "rewrite_selection", "text": "正文一句。", "instruction": "改" * 201}, "改写要求过长"),
    ],
)
def test_rewrite_selection_boundaries_400(client, auth, book, payload, needle):
    r = client.post(f"/api/books/{book['id']}/ai/text-task", json=payload, headers=auth)
    assert r.status_code == 400, r.text
    assert needle in str(r.json().get("detail", "")), r.text


def test_rewrite_selection_llm_failure_502_without_stack(client, auth, book, monkeypatch):
    from server.services import llm_service

    monkeypatch.setattr(
        llm_service, "_chat",
        lambda *a, **k: {"ok": False, "text": "", "error": "认证失败：Key 无效或无权限"},
    )
    r = client.post(
        f"/api/books/{book['id']}/ai/text-task",
        json={"kind": "rewrite_selection", "text": "正文一句。", "instruction": "改"},
        headers=auth,
    )
    assert r.status_code == 502, r.text
    detail = str(r.json().get("detail", ""))
    assert "认证失败" in detail
    for leak in ("Traceback", "sk-", "C:\\", "/home/"):
        assert leak not in detail


def test_rewrite_selection_rejects_whole_chapter_output(client, auth, book, monkeypatch):
    _mock_chat(monkeypatch, "整章" * 5000)  # 10000 字，远超选中段规模
    r = client.post(
        f"/api/books/{book['id']}/ai/text-task",
        json={"kind": "rewrite_selection", "text": "正文一句。", "instruction": "改"},
        headers=auth,
    )
    assert r.status_code == 502, r.text
    assert "疑似整章输出" in str(r.json().get("detail", ""))


def test_existing_text_task_kinds_still_work(client, auth, book, monkeypatch):
    _mock_chat(monkeypatch, "改后的正文。")
    for kind in ("custom", "deai", "title"):
        r = client.post(
            f"/api/books/{book['id']}/ai/text-task",
            json={"kind": kind, "text": "原文一句。", "instruction": "按你的判断"},
            headers=auth,
        )
        assert r.status_code == 200, (kind, r.text)
        assert r.json()["text"] == "改后的正文。"


def test_rewrite_and_review_404_for_other_users_book(client, auth, book):
    bid = book["id"]
    _mk_chapter(client, auth, bid, 1, CHAPTER_TEXT)

    reg = client.post(
        "/api/auth/register",
        json={"username": f"db02u{os.urandom(3).hex()}", "password": "Other#2026x"},
    )
    assert reg.status_code == 200, reg.text
    other = {"Authorization": "Bearer " + reg.json()["access_token"]}

    r1 = client.post(
        f"/api/books/{bid}/ai/text-task",
        json={"kind": "rewrite_selection", "text": "正文一句。", "instruction": "改"},
        headers=other,
    )
    assert r1.status_code == 404, r1.text
    r2 = client.post(f"/api/books/{bid}/chapters/1/review", json={"text": CHAPTER_TEXT}, headers=other)
    assert r2.status_code == 404, r2.text


# ============ 任务 B：AI 审稿 ============


def test_review_three_categories_quote_and_in_text(client, auth, book, monkeypatch):
    bid = book["id"]
    root = _root(client, auth, bid)
    _mk_chapter(client, auth, bid, 1, CHAPTER_TEXT)
    ch_file = root / "chapters" / "第01章.md"
    before = _sha(ch_file)

    _mock_chat(monkeypatch, REVIEW_RAW)
    r = client.post(
        f"/api/books/{bid}/chapters/1/review",
        json={"text": CHAPTER_TEXT, "max_items": 8},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["prompt"]["id"] == "review.chapter"
    assert body["prompt"]["version"] == "1.1.0"
    items = body["items"]
    assert len(items) == 3
    assert [i["idx"] for i in items] == [0, 1, 2]
    assert [i["cat_i"] for i in items] == [0, 1, 2]
    assert [i["cat"] for i in items] == ["明确冲突", "需作者确认", "表达建议"]

    # 1) 原句精确命中
    assert items[0]["quote"] == "沈砚推开门，屋里没有人。"
    assert items[0]["in_text"] is True

    # 2) 原句整句不在正文（模型编了尾巴），但前 20 字 anchor 在 → in_text=True
    q2 = "信封上没有署名，只压着一枚旧铜钱，铜钱边还会说话。"
    assert items[1]["quote"] == q2
    assert q2 not in CHAPTER_TEXT
    assert items[1]["anchor"] == q2[:20]
    assert items[1]["anchor"] in CHAPTER_TEXT
    assert items[1]["in_text"] is True
    # 依据里引号内的旧规则被抽进 related
    assert items[1]["related"] == ["铜钱会自己发声"]

    # 3) 原句与 anchor 都不在正文 → in_text=False（前端不高亮）
    assert items[2]["quote"] == "他忽然想起三年前的旧案。"
    assert items[2]["in_text"] is False

    # 审稿不写文件
    assert _sha(ch_file) == before


def test_review_respects_max_items(client, auth, chapter_book, monkeypatch):
    _mock_chat(monkeypatch, REVIEW_RAW)
    r = client.post(
        f"/api/books/{chapter_book['id']}/chapters/1/review",
        json={"text": CHAPTER_TEXT, "max_items": 2},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) == 2


def test_review_garbage_output_is_ok_with_warning_not_500(client, auth, chapter_book, monkeypatch, caplog):
    _mock_chat(monkeypatch, "这一章整体不错，建议多打磨人物动机。")
    with caplog.at_level("WARNING", logger="novel.review"):
        r = client.post(
            f"/api/books/{chapter_book['id']}/chapters/1/review",
            json={"text": CHAPTER_TEXT},
            headers=auth,
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["items"] == []
    assert body.get("warning")
    # 日志留一行原因，且不带密钥/堆栈
    assert any("审稿输出无法解析" in rec.message for rec in caplog.records)
    joined = " ".join(rec.getMessage() for rec in caplog.records)
    for leak in ("sk-", "api_key", "Traceback"):
        assert leak not in joined


def test_review_failure_502_human_message(client, auth, chapter_book, monkeypatch):
    from server.services import llm_service

    monkeypatch.setattr(
        llm_service, "_chat",
        lambda *a, **k: {"ok": False, "text": "", "error": "全部档位失败：网络不通，检查本机网络/代理后重试"},
    )
    r = client.post(
        f"/api/books/{chapter_book['id']}/chapters/1/review",
        json={"text": CHAPTER_TEXT},
        headers=auth,
    )
    assert r.status_code == 502, r.text
    detail = str(r.json().get("detail", ""))
    assert "审稿失败" in detail and "网络不通" in detail
    for leak in ("Traceback", "sk-", "C:\\"):
        assert leak not in detail


def test_review_rejects_empty_and_oversize_text(client, auth, chapter_book):
    bid = chapter_book["id"]
    r1 = client.post(f"/api/books/{bid}/chapters/1/review", json={"text": "   "}, headers=auth)
    assert r1.status_code == 400, r1.text
    assert "正文为空" in str(r1.json().get("detail", ""))

    r2 = client.post(f"/api/books/{bid}/chapters/1/review", json={"text": "字" * 60001}, headers=auth)
    assert r2.status_code == 400, r2.text
    assert "过长" in str(r2.json().get("detail", ""))


def test_review_missing_chapter_404(client, auth, chapter_book):
    r = client.post(f"/api/books/{chapter_book['id']}/chapters/99/review", json={"text": CHAPTER_TEXT}, headers=auth)
    assert r.status_code == 404, r.text
    assert "章节不存在" in str(r.json().get("detail", ""))


def test_review_response_has_no_secret_or_abs_path(client, auth, chapter_book, monkeypatch):
    _mock_chat(monkeypatch, REVIEW_RAW)
    r = client.post(
        f"/api/books/{chapter_book['id']}/chapters/1/review", json={"text": CHAPTER_TEXT}, headers=auth
    )
    assert r.status_code == 200, r.text
    raw = r.text
    for leak in ("sk-", "api_key", "Authorization", "C:\\", "/home/", "Traceback"):
        assert leak not in raw, leak


# ============ 解析器单测（确定性，不经过路由） ============


def test_parse_review_output_tolerates_markdown_table_and_wrappers():
    from server.routers.production import parse_review_output

    raw = (
        "| 分类 | 原句 | 依据 | 建议 |\n"
        "|---|---|---|---|\n"
        "| 明确冲突 | “沈砚推开门，屋里没有人。” | 与前章矛盾 | 改掉 |\n"
    )
    items, warning = parse_review_output(raw, CHAPTER_TEXT, 8)
    assert warning == ""
    assert len(items) == 1
    assert items[0]["cat_i"] == 0
    assert items[0]["quote"] == "沈砚推开门，屋里没有人。"
    assert items[0]["in_text"] is True
