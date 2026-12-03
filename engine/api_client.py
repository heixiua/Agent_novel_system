#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/api_client.py —— 无状态 LLM API 客户端。

职责：
  - 统一走 OpenAI 兼容 /v1/chat/completions（agnes/火山/AMD/硅基/nvidia 都兼容）
  - 按岗位注入温度（writer 0.8 / qc 0.2 / researcher 0.3 / control 0.2）
  - 降级链：workbuddy(hy4-flash) → agnes-3.0-flash(5账户轮转) → 火山方舟(2账户) → AMD
  - 输出质量守卫：检测乱码/异常字符，命中自动重试下一档（API 无状态，模型不知道自己乱码）
  - 每次调用落 06_日志/api_calls.jsonl（时间/岗位/档位/token/延迟/是否降级）

密钥：只读环境变量名，绝不写进本文件/配置/日志。

用法：
  from api_client import chat, ROLE_TEMP
  out = chat("writer", messages=[{"role":"user","content":"写第3章"}], max_tokens=4000)
  print(out["text"], out["tier_used"], out["degraded"])
  # 单独探针： python api_client.py --probe
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
LOG = ENGINE / "06_日志" / "api_calls.jsonl"
ENV_FILE = Path(r"D:\AI agent cache\dsh\.env")
# 密钥文件多路径回落。2026-11-24 补第三条：用户把 key 放在 C:\Users\<user>\.dsh\.env，
# 里面才有 AGNES_API_KEY2/3/4 轮转、VOLCENGINE_ARK、AMD、SILICONFLOW —— 少读它等于降级链只剩第一档。
# 用 Path.home() 拼，不写死用户名。
ENV_FILES = [
    ENV_FILE,
    Path(r"D:\桌面\xdf\AI Agent\.env"),
    Path.home() / ".dsh" / ".env",
]

# 岗位温度口径（写死，改这里=改全局）
ROLE_TEMP = {"writer": 0.8, "qc": 0.2, "researcher": 0.3, "control": 0.2,
             "agent": 0.7, "reviser": 0.3, "default": 0.4}  # agent=任务卡策划；reviser=返修，低温锁风格

# 降级链：每个档位给 provider 取 key 的方式 + base_url + 模型名
# 顺序即优先级。
#
# ★ 2026-12-01 推翻旧结论：WorkBuddy 曾写为"只能活在 DSH 进程内，独立 Python 够不着"，
#  实证发现凭证是明文 JWT（DSH_HOME/workbuddy-vault/cn/*.json），独立进程直连
#  https://copilot.tencent.com/v2/chat/completions（stream=true）就能用，实测通过。
#  实现见 subscription_client.py，通过 special="workbuddy" 走专用调用逻辑。
TIERS = [
    # WorkBuddy 订阅积分：5 个扫码账号轮转。
    # 默认 deepseek-v4.1-flash（x0.11，实测可用）；hy4free 虽 x0.00 但扫码账号的网关不提供，
    # 会返回 11102 model service info not found —— 别用它当默认。
    {"name": "workbuddy", "base": "", "model": "deepseek-v4.1-flash",
     "keys": [], "special": "workbuddy",
     "note": "订阅积分；明文 JWT 从 DSH vault 读，stream=true 直连网关；5 账号轮转+限流自动切换；默认 deepseek-v4.1-flash(x0.11)"},
    {"name": "agnes_3_flash", "base": "https://apihub.agnes-ai.com/v1", "model": "agnes-3.0-flash",
     "keys": ["AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2", "AGNES_API_KEY3", "AGNES_API_KEY4"]},
    # 用户2026-11-22定：降级链只保留 Agnes → AMD。
    # 会话级(DSH)仍是主力产小说方式；API级是"人不在电脑前"的兜底，Agnes额度不够时由会话级接手。
    {"name": "amd", "base": "", "model": "Qwen3-27B", "keys": ["AMD_API_KEY"],
     "base_env": "AMD_API_URL", "note": "AMD 偶发乱码，输出守卫必查；三模型 Qwen3-27B/Gemma4-31B-IT/DeepSeek-V4-Flash-0731 可在配置切换"},
]

# 乱码/异常输出检测（API 无状态，模型自己不知道，必须机器查）
BAD_PATTERNS = [
    (r"\ufffd", "Unicode替换符U+FFFD"),
    (r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "控制字符"),
    (r"(?:[\u4e00-\u9fff]{1,3}){0}([\uD800-\uDFFF])", "孤立代理项"),
]


def load_env() -> dict:
    """读 .env（只在本进程内），不落盘、不打印。"""
    out = {}
    # 系统环境变量优先
    for k in ("AGNES_API_KEY", "AGNES_API_KEY2", "AGNES_API_KEY3", "AGNES_API_KEY4",
              "AGNES_BACKUP_API_KEY", "VOLCENGINE_ARK_API_KEY", "VOLCENGINE_ARK_API_KEY2",
              "AMD_API_KEY", "AMD_API_URL", "SILICONFLOW_API_KEY", "NVIDIA_API_KEY"):
        if os.environ.get(k):
            out[k] = os.environ[k]
    for ef in ENV_FILES:
        if not ef.is_file():
            continue
        for line in ef.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if m and m.group(1) not in out:
                v = m.group(2).strip().strip('"').strip("'")
                if v:
                    out[m.group(1)] = v
    return out


def quality_check(text: str) -> tuple[bool, str]:
    """返回 (是否合格, 原因)。乱码/空/截断/异常重复 → 不合格。"""
    if not text or not text.strip():
        return False, "空输出"
    for pat, label in BAD_PATTERNS:
        if re.search(pat, text):
            return False, label
    # 连续替换符、异常问号堆（AMD 乱码典型）
    if "???" in text or text.count("\ufffd") > 0:
        return False, "连续问号/替换符"
    # 全角问号异常密集（乱码常见）
    cjk_ratio = len(re.findall(r"[\u4e00-\u9fff]", text)) / max(len(text), 1)
    if cjk_ratio < 0.05 and len(text) > 200:
        return False, f"中文占比过低({cjk_ratio:.2f})，疑似乱码或语言错乱"
    return True, "ok"


def call_once(base: str, model: str, key: str, messages: list, temperature: float,
              max_tokens: int, timeout: int = 180, cache_rounds: int = 0) -> dict:
    url = base.rstrip("/") + "/chat/completions"
    body = {"model": model, "messages": messages, "temperature": temperature,
            "max_tokens": max_tokens, "stream": False}
    # 2026-11-24 C方案前缀缓存：cache_rounds>0 时给前 cache_rounds 条消息打
    # cache_control 断点（OpenAI兼容/Anthropic风格）。provider 不支持会忽略该字段，不报错。
    if cache_rounds > 0:
        body["messages"] = [dict(m) for m in messages]  # 不污染调用方
        for m in body["messages"][:cache_rounds]:
            m["cache_control"] = {"type": "ephemeral"}
    req = urllib.request.Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        return {"ok": True, "text": text, "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "latency": round(time.time() - t0, 2)}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        return {"ok": False, "error": f"HTTP {e.code}: {detail}", "latency": round(time.time() - t0, 2)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "latency": round(time.time() - t0, 2)}


def log_call(rec: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    rec["at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def chat(role: str, messages: list, max_tokens: int = 4000, timeout: int = 180,
         tiers: list | None = None, quality: bool = True, cache_rounds: int = 0,
         temperature: float | None = None,
         cancel_check=None) -> dict:
    """按降级链发一次无状态请求。返回 text + 用了哪档 + 是否降级 + 每档尝试记录。
    cache_rounds>0：给前 N 条消息打缓存断点（C方案，章内迭代复用稳定前缀）。
    temperature 非 None 时显式覆盖该 role 默认温度（不污染全局，豆包审查 C-P1）。
    cancel_check：每个档位/Key 尝试前查一次；用户取消后不再继续烧下一档。"""
    temp = float(temperature) if temperature is not None else ROLE_TEMP.get(role, ROLE_TEMP["default"])
    env = load_env()
    chain = tiers if tiers is not None else TIERS
    attempts = []

    def _cancel_result():
        return {"ok": False, "cancelled": True, "error": "用户取消", "text": "",
                "tier_used": "", "model": "", "temperature": temp,
                "degraded": bool(attempts), "attempts": attempts}

    for tier in chain:
        if cancel_check is not None and cancel_check():
            log_call({"tier": tier.get("name", ""), "role": role, "temp": temp,
                      "ok": False, "error": "用户取消（档位未发起）"})
            return _cancel_result()
        # 订阅制通道（WorkBuddy）：走专用客户端，不用 OpenAI 兼容的 call_once
        if tier.get("special") == "workbuddy":
            try:
                import subscription_client as SC  # type: ignore

                r = SC.workbuddy_chat(messages, model=tier["model"], timeout=timeout)
            except Exception as e:  # noqa: BLE001
                r = {"ok": False, "error": f"WorkBuddy 通道异常：{e}"}
            rec = {"tier": tier["name"], "model": tier["model"], "role": role,
                   "temp": temp, "ok": r["ok"]}
            if not r["ok"]:
                rec["error"] = r.get("error", "")
                attempts.append(rec)
                log_call(rec)
                continue
            if quality:
                good, why = quality_check(r["text"])
                if not good:
                    rec["quality_fail"] = why
                    rec["sample"] = r["text"][:80]
                    attempts.append(rec)
                    log_call(rec)
                    continue
            rec.update({"latency": r["latency"], "degraded": len(attempts) > 0,
                        "account": r.get("account", ""), "credit": r.get("credit")})
            log_call(rec)
            return {"ok": True, "text": r["text"], "tier_used": tier["name"],
                    "model": tier["model"], "temperature": temp,
                    "degraded": len(attempts) > 0, "attempts": attempts,
                    "prompt_tokens": 0, "completion_tokens": 0,
                    "account": r.get("account", ""), "credit": r.get("credit")}
        keys = []
        if tier.get("api_key"):
            # web_gateway：llm_service 已注入真实 key（不是环境变量名）
            keys = [tier["api_key"]]
        else:
            keys = [env[k] for k in tier["keys"] if env.get(k)]
        if not keys and not tier.get("skip"):
            attempts.append({"tier": tier["name"], "skip": "无密钥"})
            continue
        base = tier.get("base") or (env.get(tier.get("base_env", ""), "") if tier.get("base_env") else "")
        if not base:
            attempts.append({"tier": tier["name"], "skip": "无base_url（上游未接）"})
            continue
        for key in keys or [""]:
            if cancel_check is not None and cancel_check():
                attempts.append({"tier": tier["name"], "skip": "用户取消"})
                return _cancel_result()
            r = call_once(base, tier["model"], key, messages, temp, max_tokens, timeout,
                          cache_rounds=cache_rounds)
            rec = {"tier": tier["name"], "model": tier["model"], "role": role,
                   "temp": temp, "ok": r["ok"]}
            if not r["ok"]:
                rec["error"] = r["error"]
                attempts.append(rec)
                log_call(rec)
                continue
            if quality:
                good, why = quality_check(r["text"])
                if not good:
                    # AMD 乱码核心防线：命中就丢弃这档结果，换 key/换档重试
                    rec["quality_fail"] = why
                    attempted = r["text"][:80]
                    rec["sample"] = attempted
                    attempts.append(rec)
                    log_call(rec)
                    continue
            rec.update({"prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"],
                        "latency": r["latency"], "degraded": len(attempts) > 0})
            log_call(rec)
            return {"ok": True, "text": r["text"], "tier_used": tier["name"],
                    "model": tier["model"], "temperature": temp,
                    "degraded": len(attempts) > 0, "attempts": attempts,
                    "prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"]}
    # 审查 P3（#16）：原来只回「全部档位失败」，断网和密钥过期长得一模一样。
    # 按 attempts 归因，给用户一句能动手的话。
    joined = " ".join(str(a.get("error") or a.get("skip") or "") for a in attempts).lower()
    if not attempts:
        hint = "没有可用档位（未配置模型或密钥）"
    elif any(k in joined for k in ("connect", "timed out", "timeout", "network", "dns",
                                   "unreachable", "ssl", "proxy", "connection")):
        hint = "网络不通，检查本机网络/代理后重试"
    elif any(k in joined for k in ("401", "403", "unauthorized", "invalid api key", "invalid_api_key",
                                   "quota", "credit", "余额", "欠费")):
        hint = "凭据或额度有问题，检查 API Key 与账户余额"
    elif all(a.get("skip") for a in attempts):
        hint = "所有档位都被跳过（缺密钥或 base_url）"
    else:
        hint = "上游返回错误，展开 attempts 看具体原因"
    return {"ok": False, "error": f"全部档位失败：{hint}", "attempts": attempts,
            "degraded": True, "text": ""}


def probe() -> int:
    """最小探针：只发一句，验证链路 + 密钥 + 输出守卫是否工作。"""
    print("=== api_client 探针（按降级链发一条 hello） ===")
    out = chat("researcher", [{"role": "user", "content": "只回复两个字：收到"}], max_tokens=32, timeout=60)
    print(json.dumps({k: v for k, v in out.items() if k != "text"}, ensure_ascii=False, indent=1))
    print("输出:", out["text"][:100])
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    if "--probe" in sys.argv:
        sys.exit(probe())
    print("用法: python api_client.py --probe  或  from api_client import chat")
