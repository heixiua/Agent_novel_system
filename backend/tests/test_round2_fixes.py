"""豆包核验报告第二轮修复的回归测试。"""
from __future__ import annotations

import re
import time
from pathlib import Path


def test_auto_backup_millisecond_timestamp():
    """自动备份不能用秒级时间戳（会静默覆盖）。"""
    p = Path(__file__).resolve().parent.parent / "server/services/backup_service.py"
    src = p.read_text(encoding="utf-8")
    assert "%H%M%S_%f" in src, "自动备份仍用秒级时间戳"


def test_backup_service_two_runs_same_second(client, auth, book):
    """连续两次自动备份不覆盖。"""
    from server.services import backup_service as B

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "", "text": "x"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    me = client.get("/api/auth/me", headers=auth).json()["user"]
    p1 = B.backup_one(b["slug"], root, me["id"])
    p2 = B.backup_one(b["slug"], root, me["id"])
    assert p1 is not None and p2 is not None
    assert p1.name != p2.name, f"自动备份同秒覆盖：{p1.name} == {p2.name}"


def test_recover_ibak_on_start(client, auth, book):
    """崩溃残留 .ibak：正常文件缺失时应自动恢复。"""
    from server.services import reindex_service

    bid = book["id"]
    client.post(f"/api/books/{bid}/chapters",
                json={"number": 1, "title": "", "text": "原始内容"}, headers=auth)
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    b = info.get("book") or info
    root = Path(b["content_root"])
    chdir = root / "chapters"
    normal = chdir / "第01章.md"
    # 模拟崩溃：正常文件消失，只剩 .ibak
    ibak = chdir / ".第01章.20261202_120000_000.md.ibak"
    ibak.write_text("原始内容", encoding="utf-8")
    normal.unlink()

    rec = reindex_service.recover_ibak(root)
    assert "第01章.md" in rec, rec
    assert normal.is_file()
    assert normal.read_text(encoding="utf-8") == "原始内容"


def test_custom_models_isolated_per_user(client, auth):
    """自定义模型按 user 隔离：A 的模型不出现在 B 的解析里。"""
    import os

    from server.services import llm_service as L

    uid_a, uid_b = "userA-" + os.urandom(2).hex(), "userB-" + os.urandom(2).hex()
    L.set_custom_models([{"provider": "pa", "model": "model-a", "api_key": "key-a"}], user_id=uid_a)
    L.set_custom_models([{"provider": "pb", "model": "model-b", "api_key": "key-b"}], user_id=uid_b)

    L.set_user_context(uid_a)
    t = L._tier_for_model("model-a")
    assert t and t[0]["api_key"] == "key-a"
    assert L._tier_for_model("model-b") is None, "A 用户解析到了 B 的模型（串数据）"

    L.set_user_context(uid_b)
    t2 = L._tier_for_model("model-b")
    assert t2 and t2[0]["api_key"] == "key-b"
    assert L._tier_for_model("model-a") is None
    L.set_user_context("")


def test_chat_route_sets_user_context(client, auth, book, monkeypatch):
    """聊天路由必须设 set_user_context，否则 uid="" 会回退到全体用户的 custom 模型。"""
    from server.services import llm_service as L

    bid = book["id"]
    sid = client.post(f"/api/books/{bid}/chat/sessions", json={"title": "隔离测试"},
                      headers=auth).json()["session_id"]
    captured: list[str] = []

    def fake_chat(role, messages, **kwargs):
        captured.append(L._USER_ID_CTX.get())
        return {"ok": True, "text": "收到", "model": "stub", "task_id": ""}

    monkeypatch.setattr(L, "_chat", fake_chat)
    r = client.post(f"/api/books/{bid}/chat/sessions/{sid}/messages",
                    json={"content": "你好"}, headers=auth)
    assert r.status_code == 200, r.text
    uid = client.get("/api/auth/me", headers=auth).json()["user"]["id"]
    assert captured, "聊天没有走 _chat"
    assert captured[0] == uid, f"聊天链路 uid={captured[0]!r}，应为 {uid!r}"


def test_temperature_passed_explicitly():
    """温度走显式参数，不污染全局（豆包审查 ④）。"""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "engine"))
    import api_client as A

    before = dict(A.ROLE_TEMP)
    captured = []
    orig = A.call_once

    def fake(base, model, key, messages, temperature, max_tokens, timeout=180, cache_rounds=0):
        captured.append(temperature)
        return {"ok": True, "text": "收到", "prompt_tokens": 0,
                "completion_tokens": 0, "latency": 0.1}

    A.call_once = fake
    try:
        tier = [{"name": "f", "base": "http://x", "model": "m", "keys": [], "api_key": "k"}]
        A.chat("writer", [{"role": "user", "content": "x"}], tiers=tier, temperature=0.3)
        assert captured[-1] == 0.3
        A.chat("writer", [{"role": "user", "content": "x"}], tiers=tier)
        assert captured[-1] == 0.8, "不传温度时应回默认，不能粘住上次的 0.3"
    finally:
        A.call_once = orig
    assert A.ROLE_TEMP == before, "全局 ROLE_TEMP 被污染"


def test_no_dead_web_ai_code():
    """豆包 DOM 通道的死代码应已清干净。"""
    base = Path(__file__).resolve().parent.parent
    svc = (base / "server/services/llm_service.py").read_text(encoding="utf-8")
    assert "_try_web_channel" not in svc, "llm_service 仍有 _try_web_channel 死代码"
    assert "_web_site_for_role" not in svc, "llm_service 仍有 _web_site_for_role 死代码"
    cli = (base.parent / "frontend/src/api/client.ts").read_text(encoding="utf-8")
    # 允许注释里提到历史，但不能再有可调用的方法定义
    assert not re.search(r"^\s*webAiGateway:\s*\(", cli, re.M), "client.ts 仍有 webAiGateway 方法定义"


def test_shell_host_configurable():
    """打包壳监听地址可配置（默认 127.0.0.1，可设 0.0.0.0）。"""
    p = Path(__file__).resolve().parent.parent.parent / "_poc_exe/shell_v3.py"
    src = p.read_text(encoding="utf-8")
    assert "MOAN_HOST" in src
    assert "host=HOST" in src
