# -*- coding: utf-8 -*-
"""阶段AP：AMD tier 接入（默认关）+ Key 优先级 + 温度透传/省略。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))


class _FakeResp:
    def __init__(self, payload: dict):
        self._b = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self, n: int = -1):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_amd_tier_default_off(monkeypatch):
    from server.services import llm_service as L
    import api_client as A

    monkeypatch.delenv("MOAN_ENABLE_AMD", raising=False)
    monkeypatch.delenv("MOAN_ENABLE_WORKBUDDY", raising=False)
    assert L.amd_enabled() is False
    assert L._tier_for_model("DeepSeek-V4.1-Flash") is None
    assert all(t.get("name") != "amd" for t in A.default_tiers())


def test_amd_tier_enabled_and_key_sources(monkeypatch):
    from server.services import llm_service as L

    monkeypatch.setenv("MOAN_ENABLE_AMD", "1")
    monkeypatch.setattr(L.settings, "amd_api_url", "https://amd.example/v1")
    monkeypatch.setattr(L.settings, "amd_api_key", "test-env-key-123")
    tiers = L._tier_for_model("DeepSeek-V4.1-Flash")
    assert tiers and len(tiers) == 1
    t = tiers[0]
    assert t["name"] == "amd"
    assert t["base"] == "https://amd.example/v1"
    assert t["model"] == "DeepSeek-V4.1-Flash"
    assert t["special"] == "openai_compat"
    assert t["api_key"] == "test-env-key-123"
    ok, why = L.tier_available(t, {})
    assert ok is True, why


def test_resolve_amd_key_env_then_credentials_then_missing(monkeypatch, tmp_path):
    import api_client as A

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("DSH_HOME", str(tmp_path / ".dsh"))
    monkeypatch.setenv("AMD_API_KEY", "env-key-abc")
    assert A.resolve_amd_key() == "env-key-abc"

    monkeypatch.delenv("AMD_API_KEY", raising=False)
    monkeypatch.setattr(A, "load_env", lambda: {})
    # 干净环境：找不到就返回空串（不静默伪造）
    assert A.resolve_amd_key() == ""

    dsh = tmp_path / ".dsh"
    dsh.mkdir(parents=True, exist_ok=True)
    (dsh / ".credentials.yaml").write_text("AMD_API_URL: https://x\nAMD_API_KEY: cred-key-xyz\n", encoding="utf-8")
    assert A.resolve_amd_key() == "cred-key-xyz"


def test_amd_request_body_has_temperature_and_can_omit(monkeypatch, tmp_path):
    import api_client as A

    captured: list[dict] = []

    def fake_urlopen(req, timeout=0):
        captured.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp({"choices": [{"message": {"content": "正文"}}],
                          "usage": {"prompt_tokens": 3, "completion_tokens": 5}})

    monkeypatch.setattr(A.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(A, "LOG", tmp_path / "api_calls.jsonl")
    tier = [dict(A.amd_tier(), api_key="test-key-should-not-leak")]
    monkeypatch.setenv("MOAN_ENABLE_AMD", "1")

    r = A.chat("writer", [{"role": "user", "content": "写"}], tiers=tier, temperature=0.8)
    assert r["ok"] is True and r["tier_used"] == "amd"
    assert captured[-1]["model"] == "DeepSeek-V4.1-Flash"
    assert captured[-1]["temperature"] == 0.8
    assert captured[-1]["stream"] is False
    assert r["temperature_sent"] is True and r["request_temperature"] == 0.8

    r2 = A.chat("writer", [{"role": "user", "content": "写"}], tiers=tier, include_temperature=False)
    assert r2["ok"] is True
    assert "temperature" not in captured[-1]
    assert r2["temperature_sent"] is False and r2["request_temperature"] is None

    log_txt = (tmp_path / "api_calls.jsonl").read_text(encoding="utf-8")
    assert "test-key-should-not-leak" not in log_txt
    assert '"temperature_sent": true' in log_txt


def test_amd_missing_key_reports_explicitly(monkeypatch, tmp_path):
    import api_client as A

    monkeypatch.delenv("AMD_API_KEY", raising=False)
    monkeypatch.setattr(A, "load_env", lambda: {})
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "nodsh"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(A, "LOG", tmp_path / "api_calls.jsonl")
    r = A.chat("writer", [{"role": "user", "content": "写"}],
               tiers=[dict(A.amd_tier(), api_key="")])
    assert r["ok"] is False
    joined = json.dumps(r["attempts"], ensure_ascii=False)
    assert "无密钥" in joined and "AMD_API_KEY" in joined


def test_chat_passes_temperature_to_amd_and_experiment_flags(monkeypatch):
    from server.services import llm_service as L
    import api_client as A

    calls: list[dict] = []

    def fake_chat(role, messages, **kw):
        calls.append({"role": role, "messages": messages, **kw})
        return {"ok": True, "text": "ok", "model": "DeepSeek-V4.1-Flash",
                "tier_used": "amd", "temperature": kw.get("temperature"),
                "temperature_sent": kw.get("include_temperature", True)}

    monkeypatch.setattr(A, "chat", fake_chat)
    monkeypatch.setenv("MOAN_ENABLE_AMD", "1")
    monkeypatch.setattr(L.settings, "amd_api_url", "https://amd.example/v1")
    monkeypatch.setattr(L.settings, "amd_api_key", "k-test")
    monkeypatch.setattr(L.settings, "quota_enabled", False)
    monkeypatch.setattr(L, "_USER_ID_CTX", type(L._USER_ID_CTX)("ap_test_uid", default=""))

    r = L._chat("writer", [{"role": "user", "content": "x"}],
                model="DeepSeek-V4.1-Flash", temperature=0.8)
    assert r["ok"] is True
    assert calls[-1]["tiers"][0]["name"] == "amd"
    assert calls[-1]["temperature"] == 0.8
    assert "include_temperature" not in calls[-1]

    L._chat("writer", [{"role": "user", "content": "x"}],
            model="DeepSeek-V4.1-Flash", include_temperature=False)
    assert calls[-1]["include_temperature"] is False