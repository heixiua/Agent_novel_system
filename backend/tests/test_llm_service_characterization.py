"""特征测试：记录 llm_service 公开入口的当前行为（拆包前基线）。

只断言当前真实返回/调用参数/副作用，不修行为。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def test_word_count_and_est_tokens():
    """word_count 只数 CJK 汉字；_est_tokens 中文 1 字≈1 token，其余 4 字符≈1 token。"""
    from server.services import llm_service as L

    assert L.word_count("甲a乙，丙！") == 3
    assert L.word_count("") == 0
    assert L._est_tokens("") == 0
    assert L._est_tokens("甲a乙，丙！abcd") == 5


def test_measure_style_and_format_measure_exact():
    """measure_style 量化口径与 format_measure 文案（QUANT 单一来源）逐字记录。"""
    from server.services import llm_service as L

    text = "甲说：“乙丙。”\n\n丁走进来。\n\n戊问：“来了？”丁点头。"
    m = L.measure_style(text)
    assert m == {
        "han": 15,
        "dialogue_han": 4,
        "dialogue_ratio": 26.7,
        "dialogue_lines": 2,
        "paragraphs": 3,
        "para_median": 4,
        "para_longest": 7,
        "exclamation": 0,
    }
    assert L.format_measure(m) == "\n".join([
        "- **对白汉字：4 字**（硬指标 900–1500）→ **低于下限，必须补对话**（还差 896 字）",
        "- 对白占比：26.7%（参考值 40–55%，偏低；占比受字数影响，**以绝对量为准**）",
        "- 对白句数：2",
        "- 全章汉字：15（要求 2200–2800）→ **低于下限，要补场面**",
        "- 段落数：3",
        "- **段长中位：4 字**（要求 ≤60）→ 达标",
        "- **最长段：7 字**（要求 ≤120）→ 达标",
        "- 感叹号：0（要求 ≤2）→ 达标",
    ])


def test_parse_json_loose_and_strip_code_fence():
    """宽容 JSON 解析：fence / 数组 / 弯引号整行 / LaTeX 反斜杠 / 非法输入返回 None。"""
    from server.services import llm_service as L

    assert L.strip_code_fence('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert L.parse_json_loose('```json\n{"a": "一"}\n```') == {"a": "一"}
    assert L.parse_json_loose('["甲", "乙"]') == ["甲", "乙"]
    # 弯引号必须整行“键: “值””形态才被修补；内联在同一行对象里的原样输出会解析失败
    assert L.parse_json_loose('{"quote": “我要搬鱼。”}') is None
    assert L.parse_json_loose(
        '{\n  "quote": “我要搬鱼。”沈砚说，“筐太重了。”\n}'
    ) == {"quote": "我要搬鱼。”沈砚说，“筐太重了。"}
    assert L.parse_json_loose('{"x": "$\\le$ 1"}') == {"x": "$\\le$ 1"}
    assert L.parse_json_loose("不是 JSON") is None


def test_clean_qc_text_removes_meta_talk():
    """_clean_qc_text：去掉元话语、取结论句，短结论原样保留。"""
    from server.services import llm_service as L

    assert L._clean_qc_text(
        "让我们重新审视一下：这说明有问题。实际上，结论是人物动机不足。"
    ) == "结论是人物动机不足。"
    assert L._clean_qc_text("对白偏少。") == "对白偏少。"
    assert L._clean_qc_text("") == ""


def test_tier_for_model_folding_and_custom_models(tmp_path: Path, monkeypatch):
    """_tier_for_model：providers.json 折 tier / web_gateway special / workbuddy 默认关 / 自定义模型按用户取。"""
    from server.services import llm_service as L

    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "providers.json").write_text(json.dumps({
        "providers": {
            "agnes": {
                "base_url": "https://agnes.example/v1",
                "key_envs": ["AGNES_API_KEY"],
                "models": ["agnes-3.0-flash", "agnes-3.0-pro"],
            },
            "deepseek-web": {"models": ["deepseek-v4.1-flash"]},
            "web_gateway": {"models": ["web-model-x"]},
            "workbuddy": {"base": "http://127.0.0.1:9", "model": "wb-model"},
        },
    }, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setenv("MOAN_ENABLE_WORKBUDDY", "")
    monkeypatch.setattr(L.settings, "novel_config_dir", str(cfg))
    monkeypatch.setattr(L, "_USER_ID_CTX", type(L._USER_ID_CTX)("llm_test_uid", default=""))
    monkeypatch.setitem(L._CUSTOM_MODELS, "u1", [])

    assert L._tier_for_model("agnes-3.0-flash") == [{
        "name": "agnes",
        "base": "https://agnes.example/v1",
        "base_env": "",
        "model": "agnes-3.0-flash",
        "keys": ["AGNES_API_KEY"],
    }]
    assert L._tier_for_model("deepseek-v4.1-flash") == [{
        "name": "deepseek-web",
        "base": "",
        "base_env": "",
        "model": "deepseek-v4.1-flash",
        "keys": [],
    }]
    assert L._tier_for_model("web-model-x") == [{
        "name": "web_gateway",
        "base": "",
        "base_env": "",
        "model": "web-model-x",
        "keys": [],
        "special": "web_gateway",
    }]
    # 未显式 MOAN_ENABLE_WORKBUDDY=1 时 workbuddy 档视为不存在
    assert L._tier_for_model("wb-model") is None
    assert L._tier_for_model("nope-model") is None

    # 自定义模型：按用户隔离；无用户上下文时返回全部（旧无 owner 数据兼容的当前行为）
    L._CUSTOM_MODELS["u1"] = [{
        "provider": "ollama",
        "base_url": "http://localhost:11434/v1",
        "model": "qwen-local",
        "api_key": "",
    }]
    assert L._tier_for_model("qwen-local") == [{
        "name": "ollama",
        "base": "http://localhost:11434/v1",
        "base_env": "",
        "model": "qwen-local",
        "keys": [],
        "api_key": "",
        "custom": True,
    }]


def test_chat_delegates_with_role_kwargs_and_model_guard(monkeypatch):
    """_chat：传给 engine.api_client.chat 的参数（cache_rounds/temperature/tiers）与未配置模型守卫。"""
    from server.services import llm_service as L

    calls: list[dict] = []

    class FakeApi:
        @staticmethod
        def chat(role, messages, **kw):
            calls.append({"role": role, "messages": messages, **kw})
            return {"ok": True, "text": "ok", "model": "m", "degraded": False}

    monkeypatch.setitem(sys.modules, "api_client", FakeApi)
    monkeypatch.setattr(L.settings, "quota_enabled", False)
    monkeypatch.setattr(L, "_USER_ID_CTX", type(L._USER_ID_CTX)("llm_test_uid", default=""))

    r = L._chat("writer", [{"role": "user", "content": "hi"}], temperature=0.3)
    assert r == {"ok": True, "text": "ok", "model": "m", "degraded": False}
    assert calls[-1] == {
        "role": "writer",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 8000,
        "timeout": 300,
        "tiers": None,
        "temperature": 0.3,
        "cancel_check": None,
        "cache_rounds": 1,
    }

    L._chat("qc", [{"role": "user", "content": "x"}])
    assert calls[-1]["cache_rounds"] == 0
    assert calls[-1]["temperature"] is None

    # 用户明确选了配置里不存在的模型：不调用上游，直接返回 MODEL_NOT_CONFIGURED
    before = len(calls)
    r2 = L._chat("writer", [{"role": "user", "content": "x"}], model="unknown-model-zz")
    assert len(calls) == before
    assert r2["ok"] is False
    assert r2["error_code"] == "MODEL_NOT_CONFIGURED"
    assert r2["retryable"] is False

    # cancel_check 为真：不调用上游，返回 cancelled
    r3 = L._chat("writer", [{"role": "user", "content": "x"}], cancel_check=lambda: True)
    assert len(calls) == before
    assert r3 == {"ok": False, "cancelled": True, "error": "用户取消", "text": ""}