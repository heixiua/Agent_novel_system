#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""novel_engine 01_引擎/api_client.py —— 无状态 LLM API 客户端。

职责：
  - 统一走 OpenAI 兼容 /v1/chat/completions（agnes/火山/AMD/硅基/nvidia 都兼容）
  - 按岗位注入温度（writer 0.8 / qc 0.2 / researcher 0.3 / control 0.2）
  - 不预置默认厂商：必须由调用方/用户传入 tiers，或用显式启用的本机 WorkBuddy 档
  - 输出质量守卫：检测乱码/异常字符，命中自动重试下一档（API 无状态，模型不知道自己乱码）
  - 每次调用落运行日志目录/api_calls.jsonl（时间/岗位/档位/token/延迟/是否降级）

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
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from paths import log_dir  # noqa: E402

# 运行日志目录：MOAN_LOG_DIR > DATA_DIR/logs > storage/logs（见 paths.log_dir）
LOG = log_dir() / "api_calls.jsonl"
ENV_FILE = Path(r"D:\AI agent cache\dsh\.env")
# 密钥文件多路径回落。2026-11-24 补第三条：用户把 key 放在 C:\Users\<user>\.dsh\.env，
# 里面才有 AGNES_API_KEY2/3/4 轮转、VOLCENGINE_ARK、AMD、SILICONFLOW —— 少读它等于降级链只剩第一档。
# 用 Path.home() 拼，不写死用户名。
# ★ P1-04（清洁机）：不再写死开发机的 D:\ 路径——安装到别人机器上这些路径不存在，
#   写死只会让“本机能跑、清洁机全挂”。只认 ①显式 MOAN_ENV_FILE ②用户主目录的 .dsh/.env。
ENV_FILES = []
if os.environ.get("MOAN_ENV_FILE", "").strip():
    ENV_FILES.append(Path(os.environ["MOAN_ENV_FILE"].strip()))
ENV_FILES.append(Path.home() / ".dsh" / ".env")

# 岗位温度口径（写死，改这里=改全局）
ROLE_TEMP = {"writer": 0.8, "qc": 0.2, "researcher": 0.3, "control": 0.2,
             "agent": 0.7, "reviser": 0.3, "default": 0.4}  # agent=任务卡策划；reviser=返修，低温锁风格

# 降级链：不预置任何厂商默认。
#
# ★ 2026-12 发布决策 C（第三轮修复单 §4）+ 新用户口径（2026-12-08）：
#   WorkBuddy 是「本机 DSH vault 明文 JWT + 多账号轮转」的订阅积分通道，
#   不是 WorkBuddy 给 MoAn 的 OAuth 授权。**交付构建不进默认链、设置页不展示**；
#   只有显式 MOAN_ENABLE_WORKBUDDY=1（本机开发 / 本人明确授权）才启用。
#   同时不再把 Agnes→AMD 当默认：别人机器上没有 Agnes Key，默认链只会报假“网络不通”。
#   新用户必须先登录、在设置里选模型或添加自定义模型；没选时返回明确 NO_MODEL。
WORKBUDDY_TIER = {
    "name": "workbuddy", "base": "", "model": "deepseek-v4.1-flash",
    "keys": [], "special": "workbuddy",
    "note": "订阅积分；明文 JWT 从 DSH vault 读，stream=true 直连网关；默认 deepseek-v4.1-flash(x0.11)",
}
# 阶段AP：AMD 官方中转（OpenAI 兼容）实验档 —— 可选、默认关（MOAN_ENABLE_AMD=1 才进链）。
# Key 不写死：运行时按 env → .env/DSH credentials 解析；日志/返回值只记是否送达，不记 Key。
AMD_TIER = {
    "name": "amd", "base": os.environ.get("AMD_API_URL", "https://developer.amd.com.cn/radeon/api/v1"),
    "model": "DeepSeek-V4.1-Flash", "keys": [], "special": "openai_compat",
}
API_TIERS: list[dict] = []


def workbuddy_enabled() -> bool:
    """WorkBuddy 档是否启用：只有显式开 env 才进链（交付构建默认关闭）。"""
    return os.environ.get("MOAN_ENABLE_WORKBUDDY", "").strip() == "1"


def amd_enabled() -> bool:
    """AMD 实验档是否启用：只有显式 MOAN_ENABLE_AMD=1 才进链（交付构建默认关闭）。"""
    return os.environ.get("MOAN_ENABLE_AMD", "").strip() == "1"


def resolve_amd_key() -> str:
    """AMD Key 解析：系统 env → .env（含 ~/.dsh/.env）→ DSH credentials（只读）。

    只返回字符串；调用方不得打印/落盘。找不到返回空串，由上层给出明确报错。
    """
    v = (os.environ.get("AMD_API_KEY") or "").strip()
    if v:
        return v
    try:
        v = str(load_env().get("AMD_API_KEY") or "").strip()
        if v:
            return v
    except Exception:
        pass
    cred_paths = []
    dsh_home = (os.environ.get("DSH_HOME") or "").strip()
    if dsh_home:
        cred_paths.append(Path(dsh_home) / ".credentials.yaml")
    cred_paths.append(Path.home() / ".dsh" / ".credentials.yaml")
    for cp in cred_paths:
        try:
            if not cp.is_file():
                continue
            for line in cp.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"^\s*AMD_API_KEY\s*:\s*(.+?)\s*$", line)
                if m:
                    val = m.group(1).strip().strip('"').strip("'")
                    if val:
                        return val
        except Exception:
            continue
    return ""


def amd_tier() -> dict:
    """返回当前进程的 AMD tier（base 每次从 env 现读，避免 import 时固化）。"""
    t = dict(AMD_TIER)
    t["base"] = (os.environ.get("AMD_API_URL") or t["base"] or "").strip()
    return t


def default_tiers() -> list[dict]:
    """当前进程的默认链。每次重新算，env 改了不用重载模块。"""
    chain = [dict(WORKBUDDY_TIER)] if workbuddy_enabled() else []
    if amd_enabled():
        chain.append(amd_tier())
    chain += [dict(t) for t in API_TIERS]
    return chain


# 兼容旧引用（例如 --probe）；chat() 内部用 default_tiers() 现算
TIERS = default_tiers()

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
              max_tokens: int, timeout: int = 180, cache_rounds: int = 0,
              include_temperature: bool = True) -> dict:
    url = base.rstrip("/") + "/chat/completions"
    body = {"model": model, "messages": messages,
            "max_tokens": max_tokens, "stream": False}
    if include_temperature:
        body["temperature"] = temperature
    # 火山方舟 DeepSeek 是思考模型：默认先写 reasoning_content，短 JSON 调用会被思考
    # 吃满 max_tokens 而正文为空。这里对 Ark 的 deepseek-* 显式关闭思考，正文直接输出。
    if "ark.cn-beijing.volces.com" in base and model.startswith("deepseek-"):
        body["thinking"] = {"type": "disabled"}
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
        # 2026-12-09 加：取缓存命中量（缺口 #18）。
        # 不同 provider 放的位置不一样：OpenAI 系在 prompt_tokens_details.cached_tokens，
        # Anthropic 系在 cache_read_input_tokens。取不到就是 0，不猜。
        cached = 0
        det = usage.get("prompt_tokens_details") or {}
        if isinstance(det, dict):
            cached = int(det.get("cached_tokens") or 0)
        if not cached:
            cached = int(usage.get("cache_read_input_tokens") or 0)
        return {"ok": True, "text": text, "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "cached_tokens": cached,
                "latency": round(time.time() - t0, 2),
                "temperature_sent": "temperature" in body,
                "request_temperature": body.get("temperature")}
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
         cancel_check=None, include_temperature: bool = True) -> dict:
    """按降级链发一次无状态请求。返回 text + 用了哪档 + 是否降级 + 每档尝试记录。
    cache_rounds>0：给前 N 条消息打缓存断点（C方案，章内迭代复用稳定前缀）。
    temperature 非 None 时显式覆盖该 role 默认温度（不污染全局，豆包审查 C-P1）。
    cancel_check：每个档位/Key 尝试前查一次；用户取消后不再继续烧下一档。"""
    temp = float(temperature) if temperature is not None else ROLE_TEMP.get(role, ROLE_TEMP["default"])
    env = load_env()
    chain = tiers if tiers is not None else default_tiers()
    attempts = []

    # [TRACE-ONLY] 对比测评探针：仅当显式设 MOAN_TRACE_DIR 时，把每次模型调用的
    # role/messages 原文落盘（不含 key）。默认不写，产品行为不变。
    # 用途：同类产品"注入块对比"测评要拿到 writer 实际 prompt 原文。
    _trace_dir = os.environ.get("MOAN_TRACE_DIR", "").strip()
    if _trace_dir:
        try:
            import uuid as _uuid
            _td = Path(_trace_dir)
            _td.mkdir(parents=True, exist_ok=True)
            _rec = {
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "id": _uuid.uuid4().hex[:8],
                "role": role,
                "model": (tiers[0].get("model", "") if tiers else ""),
                "temperature": temp,
                "max_tokens": max_tokens,
                "messages": messages,
                "tiers": [{"name": t.get("name", ""), "model": t.get("model", ""),
                           "special": t.get("special", "")} for t in chain],
            }
            (_td / f"call_{_rec['ts'].replace(':', '').replace('-', '')}_{_rec['id']}.json").write_text(
                json.dumps(_rec, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass  # 探针失败绝不影响主流程

    def _cancel_result():
        return {"ok": False, "cancelled": True, "error": "用户取消", "text": "",
                "tier_used": "", "model": "", "temperature": temp,
                "temperature_sent": False, "request_temperature": None,
                "degraded": bool(attempts), "attempts": attempts}

    for tier in chain:
        if cancel_check is not None and cancel_check():
            log_call({"tier": tier.get("name", ""), "role": role, "temp": temp,
                      "ok": False, "error": "用户取消（档位未发起）"})
            return _cancel_result()
        # 订阅制通道（WorkBuddy）：走专用客户端，不用 OpenAI 兼容的 call_once
        if tier.get("special") == "workbuddy":
            # 发布决策 C：交付构建不用本机 vault 凭证池，除非显式开启 dev-only。
            if not workbuddy_enabled():
                attempts.append({"tier": tier.get("name", "workbuddy"),
                                 "skip": "WorkBuddy 档未启用（交付构建默认关闭）"})
                continue
            # 清洁机/未授权：没有本地 vault 就明确说「没有授权凭证」，
            # 不要伪装成「无密钥」——两件事的处置完全不同（P1-04/P2-14）。
            try:
                import subscription_client as SC  # type: ignore

                accounts = SC.available_accounts()
            except Exception as e:  # noqa: BLE001
                accounts = []
                attempts.append({"tier": tier["name"], "skip": f"WorkBuddy 通道不可用：{e}"})
                continue
            if not accounts:
                attempts.append({"tier": tier["name"],
                                 "skip": "WorkBuddy 未授权（本机无 vault 凭证；交付构建不启用该档）"})
                continue
            try:
                r = SC.workbuddy_chat(messages, model=tier["model"], timeout=timeout, max_tokens=max_tokens)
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
                        "account": r.get("account", ""), "credit": r.get("credit"),
                        # 2026-12-09 加：记录 token 与缓存命中量（缺口 #18）
                        "prompt_tokens": r.get("prompt_tokens", 0),
                        "completion_tokens": r.get("completion_tokens", 0),
                        "cached_tokens": r.get("cached_tokens", 0)})
            log_call(rec)
            # 阶段AQ：订阅制通道不走 OpenAI 兼容请求体，无法证实 temperature 实际发出；
            # 如实返回 False/None，供上层温度硬校验拦截（不允许静默当作已传）。
            return {"ok": True, "text": r["text"], "tier_used": tier["name"],
                    "model": tier["model"], "temperature": temp,
                    "temperature_sent": False, "request_temperature": None,
                    "degraded": len(attempts) > 0, "attempts": attempts,
                    "prompt_tokens": 0, "completion_tokens": 0,
                    "account": r.get("account", ""), "credit": r.get("credit")}
        keys = []
        if tier.get("api_key"):
            # web_gateway：llm_service 已注入真实 key（不是环境变量名）
            keys = [tier["api_key"]]
        else:
            keys = [env[k] for k in tier["keys"] if env.get(k)]
        # 阶段AP：AMD（openai_compat）Key 优先级 env → .env/DSH credentials；缺失明确跳过，不静默换档
        if not keys and tier.get("special") == "openai_compat":
            _ak = resolve_amd_key()
            if _ak:
                keys = [_ak]
            else:
                attempts.append({"tier": tier["name"],
                                 "skip": "无密钥（AMD_API_KEY 未配置，且 DSH credentials 无此 key）"})
                continue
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
            if include_temperature:
                r = call_once(base, tier["model"], key, messages, temp, max_tokens, timeout,
                              cache_rounds=cache_rounds)
            else:
                r = call_once(base, tier["model"], key, messages, temp, max_tokens, timeout,
                              cache_rounds=cache_rounds, include_temperature=False)
            rec = {"tier": tier["name"], "model": tier["model"], "role": role,
                   "temp": temp, "ok": r["ok"],
                   "temperature_sent": bool(r.get("temperature_sent", include_temperature)),
                   "request_temperature": r.get("request_temperature")}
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
                        # 2026-12-09 加：缓存命中量（缺口 #18）
                        "cached_tokens": r.get("cached_tokens", 0),
                        "latency": r["latency"], "degraded": len(attempts) > 0})
            log_call(rec)
            return {"ok": True, "text": r["text"], "tier_used": tier["name"],
                    "model": tier["model"], "temperature": temp,
                    "temperature_sent": bool(r.get("temperature_sent", include_temperature)),
                    "request_temperature": r.get("request_temperature"),
                    "degraded": len(attempts) > 0, "attempts": attempts,
                    "prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"]}
    # 审查 P3（#16）：原来只回「全部档位失败」，断网和密钥过期长得一模一样。
    # 按 attempts 归因，给用户一句能动手的话；并给出 code 供前端/后端分流。
    joined = " ".join(str(a.get("error") or a.get("skip") or "") for a in attempts).lower()
    code = "UPSTREAM"
    if not attempts:
        hint, code = "没有可用档位（未配置模型或密钥）", "NO_MODEL"
    elif any(k in joined for k in ("connect", "timed out", "timeout", "network", "dns",
                                   "unreachable", "ssl", "proxy", "connection")):
        hint, code = "网络不通，检查本机网络/代理后重试", "NETWORK"
    elif any(k in joined for k in ("401", "403", "unauthorized", "invalid api key", "invalid_api_key")):
        hint, code = "认证失败：Key 无效或无权限（去 设置 → 自定义模型 检查 Key）", "AUTH"
    elif any(k in joined for k in ("quota", "credit", "余额", "欠费", "429")):
        hint, code = "额度/限流问题，检查账户余额或稍后重试", "QUOTA"
    elif all(a.get("skip") for a in attempts):
        if any("workbuddy" in str(a.get("skip", "")).lower() or "授权" in str(a.get("skip", "")) for a in attempts):
            hint, code = "还没有可用的模型通道：去 设置 → 模型配置 填自己的 BaseURL/模型/Key（或本地 Ollama）", "NO_MODEL"
        else:
            hint, code = "所有档位都被跳过（缺密钥或 base_url）", "NO_MODEL"
    else:
        hint = "上游返回错误，展开 attempts 看具体原因"
    return {"ok": False, "code": code, "error": f"全部档位失败：{hint}", "attempts": attempts,
            "degraded": True, "text": ""}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """探测不跟随重定向：避免 302 指向内网/元数据地址绕过 base_url SSRF 校验。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def probe_openai_endpoint(base_url: str, api_key: str, timeout: float = 4.0) -> dict:
    """自定义模型保存前的连通性探测（P2-14）。

    返回 {status: ok|auth|unreachable|http_error, code, detail}：
    - ok：`GET {base}/models` 200（不算生成可用，但至少 URL/Key 通）
    - auth：401/403 → **拒绝保存**（Key/权限明确不对）
    - unreachable：DNS/超时/拒连 → 允许保存但标 unverified
    - http_error：其它状态（如 404 没实现 /models、3xx 重定向不跟随）→ 允许保存但标 unverified
    """
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if not base:
        return {"status": "unreachable", "code": 0, "detail": "没有填 Base URL"}
    url = base + "/models"
    req = urllib.request.Request(url, method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    t0 = time.time()
    try:
        opener = urllib.request.build_opener(_NoRedirectHandler())
        with opener.open(req, timeout=timeout) as r:
            r.read(1024)
        return {"status": "ok", "code": r.status, "detail": f"HTTP {r.status}",
                "latency_ms": int((time.time() - t0) * 1000)}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
        status = "auth" if e.code in (401, 403) else "http_error"
        return {"status": status, "code": e.code, "detail": f"HTTP {e.code}: {detail}",
                "latency_ms": int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"status": "unreachable", "code": 0, "detail": f"{type(e).__name__}: {e}",
                "latency_ms": int((time.time() - t0) * 1000)}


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
