# -*- coding: utf-8 -*-
"""阶段AC 单测：WorkBuddy 多账号 LRU 均衡轮转（全离线：fake vault + fake urlopen，禁止真调模型）。"""
from __future__ import annotations

import io
import json
import time
import urllib.error
from pathlib import Path

import pytest

# 4 个虚拟账号（id 前 8 位互不相同，同真实 vault 的形态：uuid 风格）
ACCOUNTS = [
    ("1f5d5051-aaaa-4a11-9000-000000000001", "tok-secret-1"),
    ("b07ae206-bbbb-4b22-9000-000000000002", "tok-secret-2"),
    ("c0821951-cccc-4c33-9000-000000000003", "tok-secret-3"),
    ("e32ed90e-dddd-4d44-9000-000000000004", "tok-secret-4"),
]


def _fake_vault(root: Path, accounts: list[tuple[str, str]]) -> list[Path]:
    d = root / "vault"
    d.mkdir(exist_ok=True)
    files = []
    for i, (aid, tok) in enumerate(accounts):
        p = d / f"{i}_{aid[:8]}.json"
        p.write_text(json.dumps({"accountId": aid, "auth": {"accessToken": tok, "expiresAt": 0}},
                                ensure_ascii=False), encoding="utf-8")
        files.append(p)
    return files


class _FakeResp:
    def __init__(self, lines: list[bytes]):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self._lines)


def _ok_lines(text: str = "好") -> list[bytes]:
    return [b'data: {"choices":[{"delta":{"content":"' + text.encode("utf-8") + b'"}}]}\n',
            b"data: [DONE]\n"]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """把轮转/冷却状态文件都指到 tmp_path，绝不碰真实 data_path。"""
    import subscription_client as SC

    monkeypatch.setattr(SC, "_rotation_file", lambda: tmp_path / "wb_rotation.json")
    monkeypatch.setattr(SC, "_cooldown_file", lambda: tmp_path / "wb_cooldowns.json")
    return SC, tmp_path


def test_ac_rotation_file_location_under_data_path():
    import subscription_client as SC
    from lib.config import settings

    p = SC._rotation_file()
    assert p.name == "wb_rotation.json" and p.parent.name == "web_ai"
    assert str(p).startswith(str(settings.data_path))


def test_ac_rotation_load_bump_roundtrip(env):
    SC, tmp = env
    assert SC._load_rotation() == {}
    assert not (tmp / "wb_rotation.json").exists()
    SC._bump_rotation(ACCOUNTS[0][0])
    d = SC._load_rotation()
    rec = d[ACCOUNTS[0][0]]
    assert rec["calls"] == 1 and rec["last_used"] > 0
    first_ts = rec["last_used"]
    time.sleep(0.01)
    SC._bump_rotation(ACCOUNTS[0][0])
    d = SC._load_rotation()
    assert d[ACCOUNTS[0][0]]["calls"] == 2 and d[ACCOUNTS[0][0]]["last_used"] > first_ts
    SC._bump_rotation(ACCOUNTS[1][0])
    d = SC._load_rotation()
    assert d[ACCOUNTS[1][0]]["calls"] == 1
    assert not (tmp / "wb_rotation.json.tmp").exists()  # 原子写：tmp 已 replace 掉
    # 坏文件不炸 → 当成 {}
    (tmp / "wb_rotation.json").write_text("{bad json", encoding="utf-8")
    assert SC._load_rotation() == {}


def test_ac_order_candidates_lru(env):
    SC, _ = env
    cands = [("t1", ACCOUNTS[0][0]), ("t2", ACCOUNTS[1][0]), ("t3", ACCOUNTS[2][0]), ("t4", ACCOUNTS[3][0])]
    ids = [a for _, a in SC._order_candidates(cands, {})]
    # 从未用过：确定性按 id 升序
    assert ids == sorted(a for a, _ in ACCOUNTS)
    # 用过 1 个 → 其余未用过的（last_used=0）排前，用过的排最后
    rot = {ACCOUNTS[0][0]: {"last_used": 100.0, "calls": 1}}
    assert [a for _, a in SC._order_candidates(cands, rot)] == [ACCOUNTS[1][0], ACCOUNTS[2][0], ACCOUNTS[3][0], ACCOUNTS[0][0]]
    # 全部用过 → 最久没用过的（last_used 最小）排最前
    rot4 = {
        ACCOUNTS[0][0]: {"last_used": 400.0, "calls": 2},
        ACCOUNTS[1][0]: {"last_used": 200.0, "calls": 1},
        ACCOUNTS[2][0]: {"last_used": 500.0, "calls": 3},
        ACCOUNTS[3][0]: {"last_used": 300.0, "calls": 1},
    }
    assert [a for _, a in SC._order_candidates(cands, rot4)] == [ACCOUNTS[1][0], ACCOUNTS[3][0], ACCOUNTS[0][0], ACCOUNTS[2][0]]
    # 同 last_used → calls 少优先，再按 id
    rot_tie = {a: {"last_used": 100.0, "calls": 1} for a, _ in ACCOUNTS}
    rot_tie[ACCOUNTS[0][0]]["calls"] = 2
    assert [a for _, a in SC._order_candidates(cands, rot_tie)] == [ACCOUNTS[1][0], ACCOUNTS[2][0], ACCOUNTS[3][0], ACCOUNTS[0][0]]


def test_ac_workbuddy_chat_rotates_lru_bumps_on_success_and_hides_secrets(env, monkeypatch):
    SC, tmp = env
    files = _fake_vault(tmp, ACCOUNTS)
    monkeypatch.setattr(SC, "_vault_files", lambda: files)
    seen_auth: list[str] = []

    def fake_urlopen(req, timeout=0):
        seen_auth.append(req.get_header("Authorization") or "")
        return _FakeResp(_ok_lines("好"))

    monkeypatch.setattr(SC.urllib.request, "urlopen", fake_urlopen)
    results = [SC.workbuddy_chat([{"role": "user", "content": "hi"}]) for _ in range(8)]
    assert all(r["ok"] for r in results)
    expect_round = [a[:8] for a, _ in sorted(ACCOUNTS)]
    # 8 次 = 两整轮，每账号 2 次；顺序 = id 升序（首轮全未用）→ 再按 last_used 最旧
    assert [r["used_account"] for r in results] == expect_round * 2
    assert seen_auth == ["Bearer " + t for _, t in sorted(ACCOUNTS)] * 2
    # 每个结果 account / used_account 都只是 8 位短前缀
    for r in results:
        assert len(r["account"]) == 8 and r["account"] == r["used_account"] and r["used_account"] in expect_round
    # 轮转状态：每账号 calls=2
    rot = SC._load_rotation()
    assert {k: v["calls"] for k, v in rot.items()} == {aid: 2 for aid, _ in ACCOUNTS}
    # 返回值不含 token / 完整 id
    blob = json.dumps(results, ensure_ascii=False)
    assert "tok-secret" not in blob
    for aid, tok in ACCOUNTS:
        assert aid not in blob and tok not in blob
    # 默认模型不变
    assert SC.WB_DEFAULT_MODEL == "deepseek-v4.1-flash"


def test_ac_failure_not_bumped_and_429_goes_cooldown(env, monkeypatch):
    SC, tmp = env
    accounts = ACCOUNTS[:2]
    files = _fake_vault(tmp, accounts)
    monkeypatch.setattr(SC, "_vault_files", lambda: files)
    calls: list[str] = []

    def fake_urlopen(req, timeout=0):
        auth = req.get_header("Authorization") or ""
        calls.append(auth)
        if auth.endswith("tok-secret-1"):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", None, io.BytesIO(b"rate limited"))
        return _FakeResp(_ok_lines("好"))

    monkeypatch.setattr(SC.urllib.request, "urlopen", fake_urlopen)
    r = SC.workbuddy_chat([{"role": "user", "content": "hi"}])
    assert r["ok"] is True and r["used_account"] == "b07ae206" and r["tried_accounts"] == 1
    rot = SC._load_rotation()
    assert list(rot.keys()) == [accounts[1][0]] and rot[accounts[1][0]]["calls"] == 1  # 429 的账号不 bump
    cd = SC._load_cooldowns()
    assert accounts[0][0] in cd and cd[accounts[0][0]] > time.time()
    assert "tok-secret-1" not in json.dumps(r, ensure_ascii=False)
    # 下一轮：冷却中的第一个仍被排除，只发一个请求给第二个
    calls.clear()
    r2 = SC.workbuddy_chat([{"role": "user", "content": "hi"}])
    assert r2["ok"] is True and r2["used_account"] == "b07ae206"
    assert calls == ["Bearer tok-secret-2"]


def test_ac_6004_code_chunk_marks_cooldown_and_not_bumped(env, monkeypatch):
    SC, tmp = env
    accounts = ACCOUNTS[:2]
    files = _fake_vault(tmp, accounts)
    monkeypatch.setattr(SC, "_vault_files", lambda: files)

    def fake_urlopen(req, timeout=0):
        auth = req.get_header("Authorization") or ""
        if auth.endswith("tok-secret-1"):
            return _FakeResp([b'data: {"code":6004,"msg":"\xe7\x93\xb6\xe5\x88\xb6\xef\xbc\x8c\xe5\xb0\x86\xe5\x9c\xa8 2099-01-01 10:00:00 UTC+8 \xe9\x87\x8d\xe7\xbd\xae"}\n'])
        return _FakeResp(_ok_lines("好"))

    monkeypatch.setattr(SC.urllib.request, "urlopen", fake_urlopen)
    r = SC.workbuddy_chat([{"role": "user", "content": "hi"}])
    assert r["ok"] is True and r["used_account"] == "b07ae206"
    rot = SC._load_rotation()
    assert list(rot.keys()) == [accounts[1][0]]  # 限流的第一个未 bump
    cd = SC._load_cooldowns()
    assert accounts[0][0] in cd and cd[accounts[0][0]] > time.time()


def test_ac_all_cooled_returns_error_without_request(env, monkeypatch):
    SC, tmp = env
    files = _fake_vault(tmp, ACCOUNTS[:2])
    monkeypatch.setattr(SC, "_vault_files", lambda: files)
    (tmp / "wb_cooldowns.json").write_text(
        json.dumps({a: time.time() + 600 for a, _ in ACCOUNTS[:2]}), encoding="utf-8")

    def _boom(*a, **k):
        raise AssertionError("冷却中不应发请求")

    monkeypatch.setattr(SC.urllib.request, "urlopen", _boom)
    r = SC.workbuddy_chat([{"role": "user", "content": "hi"}])
    assert r["ok"] is False and "限流冷却" in r["error"]
    assert SC._load_rotation() == {}