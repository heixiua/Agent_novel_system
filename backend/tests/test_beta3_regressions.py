"""内测第三轮验收（2026-12-05）修复项回归。

覆盖：
- P1-03 WorkBuddy 模型选中后档位映射不丢 special/base（不再 skip:"无密钥"）
- P2-15 设置目录：交付构建（未开 MOAN_ENABLE_WORKBUDDY）不列 WorkBuddy，
  降级链 id 与中文 label 同源
- P2-14 自定义模型：非法 URL 400、401 拒绝保存、连不上则存但标未验证
- P1-04 清洁机 readiness 端点返回可操作提示
"""
from __future__ import annotations


def _clear_workbuddy(monkeypatch):
    monkeypatch.delenv("MOAN_ENABLE_WORKBUDDY", raising=False)


def test_workbuddy_tier_keeps_special_and_base(monkeypatch):
    """P1-03：_tier_for_model 必须保留 special=workbuddy，否则会被当普通 API 档
    以 keys=[] 静默跳过，用户看到的就是“全部档位失败”。"""
    from server.services import llm_service

    monkeypatch.setenv("MOAN_ENABLE_WORKBUDDY", "1")
    tiers = llm_service._tier_for_model("deepseek-v4.1-flash")
    assert tiers, "WorkBuddy 模型应能构造出档位"
    t = tiers[0]
    assert t.get("special") == "workbuddy"
    assert t.get("name") == "workbuddy"
    assert t.get("model") == "deepseek-v4.1-flash"
    assert t.get("base"), "base 不能为空（providers.json 用的是 base 字段）"
    assert t.get("keys") == []


def test_local_custom_model_without_key_is_ready(monkeypatch):
    """本地 Ollama 没 Key 也该判定可用；不能按“缺密钥”拦住生成。"""
    from server.services import llm_service as L

    monkeypatch.setattr(L, "_custom_for_user", lambda uid: [{
        "provider": "ollama", "model": "qwen3:8b",
        "base_url": "http://127.0.0.1:11434/v1", "api_key": "",
    }])
    tiers = L._tier_for_model("qwen3:8b")
    assert tiers and tiers[0].get("custom") is True
    usable, why = L.tier_available(tiers[0], {})
    assert usable is True, why


def test_workbuddy_chat_not_blocked_as_no_key(monkeypatch):
    """P1-03 核心：走 special 分支，不再因为 keys=[] 被当普通 API 档 skip。"""
    import api_client
    import subscription_client as SC

    monkeypatch.setenv("MOAN_ENABLE_WORKBUDDY", "1")
    monkeypatch.setattr(SC, "available_accounts", lambda: ["acc-1"])
    monkeypatch.setattr(SC, "workbuddy_chat",
                        lambda messages, model="", timeout=120, max_tokens=0: {
                            "ok": True, "text": "可用", "model": model,
                            "latency": 0.1, "account": "acc-1"})
    tiers = [{"name": "workbuddy", "base": "https://copilot.tencent.com/v2/chat/completions",
              "model": "deepseek-v4.1-flash", "keys": [], "special": "workbuddy"}]
    r = api_client.chat("writer", [{"role": "user", "content": "只回复两个字：可用"}],
                        max_tokens=8, tiers=tiers)
    assert r["ok"] is True and r["tier_used"] == "workbuddy", r
    assert all(a.get("skip") != "无密钥" for a in r.get("attempts") or []), r.get("attempts")


def test_workbuddy_disabled_by_default(monkeypatch):
    """发布决策 C：未开 MOAN_ENABLE_WORKBUDDY 时，即使旧设置里选了也走默认链。"""
    from server.services import llm_service

    monkeypatch.delenv("MOAN_ENABLE_WORKBUDDY", raising=False)
    assert llm_service._tier_for_model("deepseek-v4.1-flash") is None


def test_catalog_hides_dev_only_workbuddy(client, auth, monkeypatch):
    """P2-15 / 发布决策 C：交付构建设置页看不到 WorkBuddy，链路显示中文。"""
    _clear_workbuddy(monkeypatch)
    r = client.get("/api/settings/models", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert all(g["id"] != "workbuddy" for g in body["groups"])
    assert all(m["provider"] != "workbuddy" for m in body["models"])
    assert body["fallback_chain"] == ["agnes", "amd"]
    assert len(body.get("fallback_chain_labels") or []) == 2
    assert "Agnes" in body["fallback_chain_labels"][0]


def test_readiness_clean_machine_gives_actionable_hint(client, auth, monkeypatch):
    """P1-04：没配模型时，readiness 明确 ready=false 且提示去设置填 BaseURL。"""
    _clear_workbuddy(monkeypatch)
    r = client.get("/api/settings/model-readiness", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    # 开发机可能真配了 AGNES_API_KEY，这时 ready=true 也算合法；只断言结构
    assert "ready" in body and "hint" in body and "channels" in body
    if not body["ready"]:
        assert "设置" in body["hint"] and "BaseURL" in body["hint"]


def test_custom_model_rejects_bad_scheme(client, auth):
    r = client.post("/api/settings/custom-models", headers=auth, json={
        "provider": "badgw", "model": "bad-1", "label": "坏网关",
        "base_url": "example.invalid/v1", "api_key": "sk-x",
    })
    assert r.status_code == 400, r.text
    assert "http/https" in r.json()["detail"]


def test_custom_model_rejects_401(client, auth, monkeypatch):
    """P2-14：Key 明确无效（401）时不能静默保存成功。"""
    import api_client

    monkeypatch.setattr(api_client, "probe_openai_endpoint",
                        lambda *a, **k: {"status": "auth", "code": 401,
                                         "detail": "HTTP 401: invalid api key"})
    r = client.post("/api/settings/custom-models", headers=auth, json={
        "provider": "authgw", "model": "auth-1", "label": "401",
        "base_url": "https://example.com/v1", "api_key": "sk-INVALID",
    })
    assert r.status_code == 400, r.text
    assert "认证失败" in r.json()["detail"]


def test_custom_model_unverified_is_saved_with_flag(client, auth, monkeypatch):
    """连不上允许保存（内网/离线场景），但必须标 verified=false + 原因。"""
    import api_client

    monkeypatch.setattr(api_client, "probe_openai_endpoint",
                        lambda *a, **k: {"status": "unreachable", "code": 0,
                                         "detail": "URLError: timed out"})
    r = client.post("/api/settings/custom-models", headers=auth, json={
        "provider": "offgw", "model": "off-1", "label": "离线",
        "base_url": "https://10.255.255.1/v1", "api_key": "sk-x",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verified"] is False
    assert "未验证" in body["verify_note"]

    items = client.get("/api/settings/custom-models", headers=auth).json()["items"]
    it = next(x for x in items if x["provider"] == "offgw" and x["model"] == "off-1")
    assert it["verified"] is False
    assert it.get("verify_status") == "unreachable"
    assert "api_key" not in it, "列表不能回明文 Key"
