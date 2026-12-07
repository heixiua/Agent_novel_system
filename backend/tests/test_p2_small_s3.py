"""P2 补修 S3（dist79 / 2026-12-07）：可解析的真实模型提议 · 离线护栏。

覆盖：
- 合法 JSON PROPOSE 块解析成功，错误列表为空；
- 伪格式块（YAML/键值对/散文，dist78 实证形态）解析失败但 `proposal_parse_error`
  有值（含原始片段前 200 字），不静默丢弃、标记不残留在正文；
- 未闭合（缺 <<END>>）的 PROPOSE 块同样记错误；
- 角色改名守卫走 `chat_service.guard_proposal`（与 confirm_proposal 同一路径），
  阻断且磁盘不变、无半写文件；
- chat 响应成功时 `proposal_parse_error` 为空，失败时带错误。

铁律：lib.*/server.* 一律在函数/fixture 内 import；临时库走 tmp_path / pytest
隔离 DATA_DIR，绝不指向真实库。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _valid_block(target: str, content: str, reason: str = "S3 回归") -> str:
    p = {"op": "write_asset", "target": target, "content": content, "reason": reason}
    return "确认一下。\n\n<<PROPOSE>>\n" + json.dumps(p, ensure_ascii=False) + "\n<<END>>"


# ---------------- parser：合法 JSON ----------------


def test_s3_parser_valid_json_block_parsed():
    from server.services import chat_service

    text = _valid_block("canon/角色.md", "# 角色卡\n\n## 甲\n描述。\n")
    clean, proposals, errors = chat_service.parse_proposals(text)

    assert len(proposals) == 1
    p = proposals[0]
    assert p["op"] == "write_asset"
    assert p["target"] == "canon/角色.md"
    assert p["content"] == "# 角色卡\n\n## 甲\n描述。\n"
    assert errors == []
    assert "<<PROPOSE>>" not in clean
    assert "<<END>>" not in clean


# ---------------- parser：伪格式不静默 ----------------


def test_s3_parser_pseudo_key_value_format_records_error():
    """dist78 实证形态：<<PROPOSE>> + write_asset + target=... content=... 键值对。"""
    from server.services import chat_service

    pseudo = (
        "<<PROPOSE>>\n"
        "write_asset\n"
        "target=canon/角色.md\n"
        "content=\n"
        "# 角色卡：林见微\n\n"
        "## 林见微\n- 身份：档案楼守档人。\n"
        "<<END>>"
    )
    clean, proposals, errors = chat_service.parse_proposals(pseudo)

    assert proposals == []
    assert len(errors) == 1
    assert "JSON 对象" in errors[0]
    # 错误必须带原始片段（前 200 字内），不能只有一句笼统失败
    assert "林见微" in errors[0]
    assert "target=canon/角色.md" in errors[0]
    # 标记被剥除，不残留在干净正文里被当成普通文本忽略
    assert "<<PROPOSE>>" not in clean
    assert "<<END>>" not in clean


def test_s3_parser_unclosed_block_records_error():
    """只有 <<PROPOSE>> 开头、缺 <<END>> 闭合：同样记错误，不静默。"""
    from server.services import chat_service

    text = "建议改名。\n<<PROPOSE>>\ntarget=canon/角色.md\ncontent=正文片段"
    clean, proposals, errors = chat_service.parse_proposals(text)

    assert proposals == []
    assert len(errors) == 1
    assert "<<END>>" in errors[0]
    assert "正文片段" in errors[0]
    assert "<<PROPOSE>>" not in clean


def test_s3_parser_invalid_op_records_error():
    """是 JSON 对象但 op 不在白名单：记错误，不进提议列表。"""
    from server.services import chat_service

    raw = {"op": "delete_file", "target": "canon/角色.md", "content": "x"}
    text = "<<PROPOSE>>\n" + json.dumps(raw, ensure_ascii=False) + "\n<<END>>"
    clean, proposals, errors = chat_service.parse_proposals(text)

    assert proposals == []
    assert len(errors) == 1
    assert "op 非法" in errors[0]
    assert "delete_file" in errors[0]


# ---------------- guard：改名阻断、不落盘 ----------------


def test_s3_guard_blocks_rename_and_keeps_disk(tmp_path: Path):
    """守卫与 confirm_proposal 同一路径：改名阻断；磁盘 sha 前后一致，无半写文件。"""
    from server.services import chat_service

    root = tmp_path
    (root / "canon").mkdir(parents=True)
    old = "# 角色卡\n\n## 沈照夜（守档人）\n身份：档案楼守档人。\n"
    (root / "canon" / "角色.md").write_text(old, encoding="utf-8", newline="\n")
    old_sha = hashlib.sha256(old.encode("utf-8")).hexdigest()

    new = "# 角色卡\n\n## 林见微（守档人）\n身份：档案楼守档人。\n"
    p = {"op": "write_asset", "target": "canon/角色.md", "content": new, "reason": "测试改名"}

    ok, why = chat_service.validate_proposal(p, set(), root)
    assert ok, why

    guard = chat_service.guard_proposal(p, root)
    assert guard["ok"] is False
    assert "疑似角色改名" in guard["reason"]
    assert guard["renames"] == [{"old": "沈照夜", "new": "林见微"}]
    assert guard["old_sha256"] == old_sha
    assert guard["preview_sha256"] == hashlib.sha256(new.encode("utf-8")).hexdigest()

    # 磁盘未变；canon 目录里只有原角色卡，没有备份/半写文件
    on_disk = (root / "canon" / "角色.md").read_text(encoding="utf-8")
    assert hashlib.sha256(on_disk.encode("utf-8")).hexdigest() == old_sha
    assert "沈照夜" in on_disk and "林见微" not in on_disk
    assert sorted(x.name for x in (root / "canon").iterdir()) == ["角色.md"]


# ---------------- 路由响应：proposal_parse_error 可见 ----------------


def test_s3_chat_response_exposes_parse_error(client, auth, book, monkeypatch):
    """失败时响应带 proposal_parse_error；成功路径该字段为空。"""
    from server.services import llm_service as L

    bid = book["id"]
    sid = client.post(
        f"/api/books/{bid}/chat/sessions", json={"title": "S3"}, headers=auth
    ).json()["session_id"]

    # 1) 伪格式：响应必须带解析错误，且没有提议落库
    pseudo = (
        "<<PROPOSE>>\nwrite_asset\ntarget=canon/角色.md\ncontent=\n"
        "# 角色卡：林见微\n\n## 林见微\n身份：守档人。\n<<END>>"
    )
    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": pseudo, "model": "stub-s3",
    })
    r = client.post(
        f"/api/books/{bid}/chat/sessions/{sid}/messages",
        json={"content": "把沈照夜改成林见微"}, headers=auth,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["proposal_parse_error"], "伪格式解析失败必须在响应里可见"
    assert body["proposal_parse_errors"]
    assert body["message"]["proposed"] == []

    # 2) 合法 JSON：解析成功，错误字段为空
    valid = _valid_block("canon/设定.md", "# 设定\n雨夜城，旧港。\n")
    monkeypatch.setattr(L, "_chat", lambda *a, **k: {
        "ok": True, "text": valid, "model": "stub-s3",
    })
    r2 = client.post(
        f"/api/books/{bid}/chat/sessions/{sid}/messages",
        json={"content": "补一条设定"}, headers=auth,
    )
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["proposal_parse_error"] == ""
    assert body2["proposal_parse_errors"] == []
    assert len(body2["message"]["proposed"]) == 1
