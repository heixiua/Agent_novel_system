"""LLM 服务：包装 engine 的 api_client（不重写已有能力）。

关键设计（对齐 ainovel-cli 的 step 级 checkpoint）：
- 生成过程写 task.step + task.checkpoint，崩溃可续跑
- 每步落盘后读回（T3）
- 失败不静默：错误进 task.error + 事件流
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Callable

from lib.config import settings

# engine 目录加入 import 路径（api_client 是现成实现，不重写）
_engine = str(settings.engine_path)
if _engine not in sys.path:
    sys.path.insert(0, _engine)


# 用户上下文（contextvars）：路由层设置，_chat 内部读取用户自定义温度，
# 不用改每个 generate_* 函数的签名。并发请求互相隔离。
import contextvars

_USER_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("llm_user_id", default="")
_BOOK_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("llm_book_id", default="")


def set_user_context(user_id: str) -> None:
    _USER_ID_CTX.set(user_id)


def set_book_context(book_id: str) -> None:
    """设置当前小说上下文（用量账本按书归集；后台任务线程里也要显式设）。"""
    _BOOK_ID_CTX.set(book_id or "")


def _resolve_role_temp(role: str) -> float | None:
    """从用户设置读该 role 自定义温度（同步读 DB 需小心，这里用轻量方式）。"""
    uid = _USER_ID_CTX.get()
    if not uid:
        return None
    try:
        from lib.db import get_session_factory
        from lib.models import Setting
        from sqlalchemy import select

        # 同步读：用 asyncio 无法直接 await，这里读进程内缓存（user_settings 写入时刷新）
        return _USER_TEMP_CACHE.get(uid, {}).get(role)
    except Exception:
        return None


# 用户温度缓存：user_settings.patch_settings 写入时刷新 {uid: {role: temp}}
_USER_TEMP_CACHE: dict[str, dict[str, float]] = {}


def set_user_temp(uid: str, role: str, value: float | None) -> None:
    d = _USER_TEMP_CACHE.setdefault(uid, {})
    if value is None:
        d.pop(role, None)
    else:
        d[role] = value


# 自定义模型进程内缓存：**按用户隔离**（豆包审查 ④：原来全局 merge，A 的 key 会被 B 用掉）
# 结构：{user_id: [ {provider,model,label,base_url,api_key,kind}, ... ]}
_CUSTOM_MODELS: dict[str, list[dict]] = {}


def set_custom_models(items: list[dict], user_id: str = "") -> None:
    """刷新某用户的自定义模型缓存。

    user_id 为空时（兼容旧调用）按 items 里每项的 owner_id 分组；
    没有 owner_id 的归到 `""`（单用户场景）。
    """
    if user_id:
        _CUSTOM_MODELS[user_id] = list(items)
        return
    grouped: dict[str, list[dict]] = {}
    for it in items:
        uid = str(it.get("_owner") or it.get("user_id") or "")
        grouped.setdefault(uid, []).append(it)
    _CUSTOM_MODELS.clear()
    _CUSTOM_MODELS.update(grouped)


def _custom_for_user(user_id: str) -> list[dict]:
    """取某用户的自定义模型（精确匹配 + 兼容无 owner 的旧数据）。"""
    if user_id:
        return _CUSTOM_MODELS.get(user_id, [])
    return [it for lst in _CUSTOM_MODELS.values() for it in lst]


AUTH_ERROR_MARKERS = (
    "invalid_token", "invalid token", "signed out", "not logged in",
    "登录已失效", "登录失效", "未登录", "unauthorized",
)


def _web_error(message: str, *, code: str = "WEB_GATEWAY_ERROR", auth: bool = False) -> dict:
    """网页版通道错误：给产品能懂的话，同时保留可计量的 error_code。"""
    return {
        "ok": False,
        "text": "",
        "error": message,
        "error_code": code,
        "auth_error": auth,
        "retryable": auth,
        "degraded": False,
    }


def _chat_web_gateway(tier: dict, role: str, messages: list[dict],
                      max_tokens: int, timeout: int,
                      user_temp: float | None = None) -> dict:
    """网页版 AI（webai2api 网关）：同进程直调上游账号客户端。

    不走 HTTP、不需要 API Key、不受端口影响。用户选的 model 决定平台
    （deepseek-chat→deepseek 等），从已登录账号池里挑一个可用的客户端。
    """
    import time

    try:
        from server.services import web_ai_gateway as G

        registry = G._STATE.get("registry")
        if registry is None:
            return _web_error("网页 AI 网关未挂载（设 NOVEL_WEB_GATEWAY=1 重启）", code="WEB_GATEWAY_NOT_MOUNTED")

        model = tier["model"]
        # 模型 → provider 映射（providers.json 的 surface）
        import json
        from pathlib import Path
        from lib.config import settings as cfg

        p = Path(cfg.config_path) / "providers.json"
        prov = ""
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            for pid, surf in (data.get("providers", {}).get("web_gateway", {}).get("surface", {})).items():
                if model in (surf.get("models") or []):
                    prov = pid.replace("-web", "")
                    break
        if not prov:
            return _web_error(f"模型 {model} 未映射到网页平台", code="WEB_MODEL_UNMAPPED")

        # 找该平台可用账号客户端
        ac = None
        for a in registry.available():
            if str(a.account.get("provider", "")).lower() == prov:
                ac = a
                break
        if ac is None:
            return _web_error(f"{prov} 无可用账号（请先在设置里登录）", code="WEB_ACCOUNT_MISSING", auth=True)

        t0 = time.time()
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": False,
        }
        r = ac.client.chat_completion(payload)
        # 上游返回 OpenAI 兼容结构
        if isinstance(r, dict) and r.get("error"):
            raw_err = str(r["error"])[:500]
            lower = raw_err.lower()
            if any(mark in lower for mark in AUTH_ERROR_MARKERS):
                return {
                    **_web_error(
                        "网页版登录已失效（上游返回 INVALID_TOKEN）。"
                        "请在「设置 → AI 通道」重新登录；登录成功后停留主界面 5–10 秒，再点一次生成。",
                        code="AUTH_EXPIRED", auth=True,
                    ),
                    "upstream_error": raw_err,
                }
            return _web_error(f"网页 AI 返回错误：{raw_err[:300]}")
        choices = r.get("choices") or [] if isinstance(r, dict) else []
        text = ""
        if choices:
            text = (choices[0].get("message") or {}).get("content", "") or ""
        if not text:
            return _web_error(f"网页 AI 返回空内容：{str(r)[:200]}", code="WEB_EMPTY_RESPONSE")
        return {
            "ok": True, "text": text, "tier_used": "web_gateway",
            "model": model, "temperature": tier.get("temperature", 0.4),
            "degraded": False, "attempts": [],
            "prompt_tokens": 0, "completion_tokens": 0,
            "latency": round(time.time() - t0, 2), "account": ac.account.get("id", ""),
            "temp_note": (f"网页版不支持自定义温度（你设置的是 {user_temp}，实际按上游默认）"
                          if user_temp is not None else "网页版不支持自定义温度，上游按默认值处理"),
        }
    except Exception as e:  # noqa: BLE001
        raw = f"{type(e).__name__}: {e}"
        if any(mark in raw.lower() for mark in AUTH_ERROR_MARKERS):
            return _web_error(
                "网页版登录已失效（上游鉴权失败）。请在「设置 → AI 通道」重新登录后再试。",
                code="AUTH_EXPIRED", auth=True,
            )
        return _web_error(f"网页 AI 网关异常：{raw[:300]}")


def _est_tokens(text: str) -> int:
    """粗估 token：中文 1 字 ≈ 1 token，其余按 4 字符 1 token。

    为什么要估：部分网页网关通道不回 usage（实测 deepseek-v4.1-flash 经 workbuddy
    通道返回 prompt_tokens=0/completion_tokens=0）。账本全 0 等于没记账，
    计费前必须保证"至少有量"，宁可估、不可空。
    """
    if not text:
        return 0
    zh = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - zh
    return zh + (other + 3) // 4


def _record_usage(role: str, r: dict, messages: list[dict] | None = None) -> None:
    """记一次调用到用量账本（商业化地基：先有账，才谈计费）。"""
    try:
        from server.services import usage_service

        payload = dict(r)
        if not payload.get("prompt_tokens") and messages:
            payload["prompt_tokens"] = sum(_est_tokens(m.get("content") or "") for m in messages) + 8
            payload["estimated"] = True
        if not payload.get("completion_tokens"):
            payload["completion_tokens"] = _est_tokens(payload.get("text") or "")
            payload["estimated"] = True
        usage_service.record(
            _USER_ID_CTX.get() or "", role, payload, book_id=_BOOK_ID_CTX.get() or ""
        )
    except Exception:
        pass


def _chat(role: str, messages: list[dict], max_tokens: int = 8000, timeout: int = 300,
          model: str = "", allow_web: bool = True,
          temperature: float | None = None,
          cancel_check: Callable[[], bool] | None = None) -> dict:
    """调 engine.api_client.chat()，返回 {ok, text, model, degraded, ...}。

    model 非空时：把用户为该 role 选的模型构造成单档降级链，覆盖默认档位。
    allow_web：API 全档失败后，是否尝试网页 AI 通道（第三通道，不替代 API）。
    temperature 非 None 时覆盖该 role 的默认温度（用户可在设置里自调）。
    cancel_check：每个档位/Key 尝试前查一次，用户取消后不再继续烧下一档。
    """
    # 配额闸门（默认关闭）。开着且超额时直接拒绝，不烧上游额度。
    try:
        from lib.config import settings as _cfg

        if _cfg.quota_enabled:
            from server.services import usage_service

            st = usage_service.quota_state(_USER_ID_CTX.get() or "")
            if st.get("exceeded"):
                return {"ok": False, "text": "",
                        "error": f"本月额度已用完（{st['used_tokens']:,}/{st['limit_tokens']:,} tokens）"}
    except Exception:
        pass

    try:
        from api_client import chat  # type: ignore
    except Exception as e:
        return {"ok": False, "error": f"无法加载 engine.api_client：{e}", "text": ""}

    if cancel_check is not None and cancel_check():
        return {"ok": False, "cancelled": True, "error": "用户取消", "text": ""}

    tiers = None
    if model:
        tiers = _tier_for_model(model)
        if tiers is None:
            # 用户明确选了模型，配置里却没有：宁可报错，不静默掉回默认降级链
            return {
                "ok": False, "text": "",
                "error": f"所选模型「{model}」不在当前配置里（可能已删除/改名）。"
                         "请到设置里重新选择，或重新添加该模型。",
                "error_code": "MODEL_NOT_CONFIGURED",
                "retryable": False,
                "degraded": False,
            }

    # web_gateway（网页版 AI）：同进程直调上游 registry，不走 HTTP
    if tiers and tiers[0].get("special") == "web_gateway":
        eff_t = temperature if temperature is not None else _resolve_role_temp(role)
        # 网页平台不支持自定义温度，但结果里如实带上用户设置值，便于前端说明
        r = _chat_web_gateway(tiers[0], role, messages, max_tokens, timeout, user_temp=eff_t)
        _record_usage(role, r, messages)
        return r

    # 温度覆盖：显式参数 > 用户 context 设置 > 默认；**显式传参，不改全局**（豆包审查 C-P1）
    eff_temp = temperature if temperature is not None else _resolve_role_temp(role)

    # 2026-12-09 补：把 cache_rounds 传下去（缺口 #18）。
    # engine/api_client 早就支持 cache_control 断点（cache_rounds>0 时给前 N 条打标记），
    # 但 backend 这条链路从来没传过，等于缓存能力一直没生效。
    # 判据：写手的 prompt 前缀（世界观/总纲/卷纲/故事线…）在一章内多次调用时完全一样，
    # 值得缓存；质检/研究是一次性短调用，不缓存以免多打字段。
    _cache_rounds = 1 if role == "writer" else 0
    r = chat(role, messages, max_tokens=max_tokens, timeout=timeout, tiers=tiers,
             temperature=eff_temp, cancel_check=cancel_check,
             cache_rounds=_cache_rounds)
    # 注：豆包 DOM 兜底通道已删除（豆包审查 C-P1，实测不可用）
    _record_usage(role, r, messages)
    return r


def _tier_for_model(model: str) -> list[dict] | None:
    """把 providers.json 的某个 model 折成 api_client 认的 tier 结构（含 base/key）。

    找不到对应 provider 时返回 None（不猜，回落默认降级链）。
    自定义模型：从进程内缓存 _CUSTOM_MODELS 查（由 user_settings 路由在读写时刷新）。
    """
    import json
    from pathlib import Path

    from lib.config import settings as cfg

    # 先查**当前用户**的自定义模型（按 user 隔离，避免 A 的 key 被 B 用掉）
    uid = _USER_ID_CTX.get()
    for it in _custom_for_user(uid):
        if it.get("model") == model:
            raw_key = it.get("api_key") or ""
            try:
                from lib import secret_store

                raw_key = secret_store.decrypt(raw_key)  # DPAPI 解密（兼容旧明文）
            except Exception:
                pass
            return [{
                "name": it.get("provider") or "custom",
                "base": it.get("base_url") or "",
                "base_env": "",
                "model": model,
                "keys": [],
                "api_key": raw_key,
                "custom": True,  # 本地 Ollama 允许不带 Key；不能按“缺密钥”判不可用
            }]

    p = Path(cfg.config_path) / "providers.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return None
    for pid, pv in (data.get("providers") or {}).items():
        # web_gateway 是网页版网关（同进程挂载），base_url 不能用写死的 8770/旧路径
        if pid == "web_gateway":
            names = [str(m) for m in (pv.get("models") or [])]
            if model not in names:
                continue
            # 同进程直调上游 registry（_chat_web_gateway），不需要 base/Key
            return [{
                "name": pid,
                "base": "",
                "base_env": "",
                "model": model,
                "keys": [],
                "special": "web_gateway",
            }]
        if pid == "workbuddy":
            # 发布决策 C：交付构建不把旧设置里的 WorkBuddy 模型接回 vault。
            # 未显式 MOAN_ENABLE_WORKBUDDY=1 时当作不存在，回落默认链。
            if not workbuddy_enabled():
                continue
            # P1-03：旧代码只取 base_url/key_envs，workbuddy 配置用的是 base，
            # 结果 base=""、keys=[]，丢了 special 标记 → 被当普通 API 档 skip:"无密钥"。
            # 这里显式保留 special + model，base 兼容 base / base_url 两种写法。
            # 只匹配本档模型，不能把任意模型都吸到 workbuddy（会把自定义模型吞掉）。
            wb_names = []
            if pv.get("model"):
                wb_names.append(str(pv["model"]))
            wb_names.extend(str(m) for m in (pv.get("models") or []))
            if model not in wb_names:
                continue
            return [{
                "name": pid,
                "base": pv.get("base") or pv.get("base_url") or "",
                "base_env": pv.get("base_url_env") or "",
                "model": model,
                "keys": [],
                "special": "workbuddy",
            }]
        names = []
        if pv.get("model"):
            names.append(str(pv["model"]))
        names.extend(str(m) for m in (pv.get("models") or []))
        if model not in names:
            continue
        return [{
            "name": pid,
            "base": pv.get("base_url") or "",
            "base_env": pv.get("base_url_env") or "",
            "model": model,
            "keys": list(pv.get("key_envs") or []),
        }]
    return None


# ---------------- 模型可用性（P1-04 清洁机引导） ----------------

def _providers_cfg() -> dict:
    """读 providers.json（失败返回空 dict，不抛）。"""
    try:
        p = Path(settings.config_path) / "providers.json"
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def workbuddy_enabled() -> bool:
    """交付构建默认关闭；只有显式 MOAN_ENABLE_WORKBUDDY=1 才允许本机 WorkBuddy 档。"""
    import os

    return os.environ.get("MOAN_ENABLE_WORKBUDDY", "").strip() == "1"


def workbuddy_accounts() -> int:
    """本机 vault 里可用的 WorkBuddy 账号数（只数个数，不读 token 内容）。"""
    if not workbuddy_enabled():
        return 0
    try:
        import subscription_client as SC  # type: ignore

        return len(SC.available_accounts())
    except Exception:
        return 0


_AGNES_PROBE_CACHE: dict[str, tuple[float, dict]] = {}


def _tier_secret(tier: dict, env: dict) -> str:
    """取档位 Key：先看内存 api_key，再看 key_envs；绝不写日志。"""
    if tier.get("api_key"):
        return str(tier["api_key"])
    for name in tier.get("keys") or []:
        val = env.get(name) or ""
        if val:
            return str(val)
    return ""


def _agnes_chat_probe(base: str, key: str, model: str, timeout: float = 4.0) -> dict:
    """Agnes 的 /models 有时不校验 Key（错误 Key 也 200），必须再打一次 1-token 聊天才算数。"""
    import json
    import urllib.error
    import urllib.request

    import time

    url = base.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model or "agnes-3.0-flash",
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(256)
        return {"status": "ok", "code": r.status, "detail": f"chat HTTP {r.status}",
                "latency_ms": int((time.time() - t0) * 1000)}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
        status = "auth" if e.code in (401, 403) else "http_error"
        return {"status": status, "code": e.code, "detail": f"HTTP {e.code}: {detail}",
                "latency_ms": int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"status": "unreachable", "code": 0, "detail": f"{type(e).__name__}: {e}",
                "latency_ms": int((time.time() - t0) * 1000)}


def _probe_agnes(tier: dict, env: dict, timeout: float = 4.0) -> dict:
    """Agnes 主档短探活；结果缓存 60s，避免每次打开设置都打网络。"""
    import hashlib
    import time

    base = str(tier.get("base") or (env.get(tier.get("base_env", ""), "") if tier.get("base_env") else ""))
    key = _tier_secret(tier, env)
    if not base:
        return {"status": "no_base", "detail": "缺 base_url"}
    if not key:
        return {"status": "missing_key", "detail": "缺密钥"}
    digest = hashlib.sha256((base + "\0" + key).encode("utf-8", "ignore")).hexdigest()[:16]
    now = time.time()
    cached = _AGNES_PROBE_CACHE.get(digest)
    if cached and now - cached[0] < 60:
        return cached[1]
    try:
        from api_client import probe_openai_endpoint  # type: ignore

        r = probe_openai_endpoint(base, key, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        r = {"status": "unreachable", "detail": str(e)[:160]}
    # /models 在 Agnes 上可能不校验 Key，不能只凭它判可用；用 1-token 聊天复核。
    if r.get("status") == "ok":
        r = _agnes_chat_probe(base, key, str(tier.get("model") or "agnes-3.0-flash"), timeout=timeout)
    _AGNES_PROBE_CACHE[digest] = (now, r)
    return r


def _load_env() -> dict:
    try:
        from api_client import load_env  # type: ignore

        return load_env()
    except Exception:
        return {}


def tier_available(tier: dict, env: dict) -> tuple[bool, str]:
    """单个档位是否真的能发请求。返回 (可用, 不能用的原因)。"""
    if tier.get("special") == "workbuddy":
        if not workbuddy_enabled():
            return False, "WorkBuddy 档未启用（交付构建默认关闭）"
        n = workbuddy_accounts()
        if n <= 0:
            return False, "WorkBuddy 未授权：本机没有可用凭证"
        return True, ""
    if tier.get("special") == "web_gateway":
        # cookie/token 存在 ≠ 可用；只有账号 health=ok（探活过）才算 ready。
        from server.services.web_ai_gateway import model_state

        st = model_state(tier.get("model", ""))
        return bool(st.get("ready")), (st.get("why") or st.get("state") or "网页通道未验证")
    if tier.get("custom"):
        if not tier.get("base"):
            return False, "没有 base_url"
        return True, ""  # 本地 Ollama / 免鉴权网关可以没有 Key
    if tier.get("api_key"):
        if not tier.get("base"):
            return False, "没有 base_url"
        return (True, "") if tier["api_key"] else (False, "没有 Key")
    keys = [k for k in (tier.get("keys") or []) if env.get(k)]
    if not keys:
        return False, "缺密钥"
    base = tier.get("base") or (env.get(tier.get("base_env", ""), "") if tier.get("base_env") else "")
    if not base:
        return False, "缺 base_url"
    return True, ""


def model_ready(model: str, env: dict | None = None) -> tuple[bool, str]:
    """用户选的某个模型是否能真实调用（含自定义模型 / WorkBuddy 启用态）。"""
    if not model:
        return False, "没选模型"
    env = env if env is not None else _load_env()
    tiers = _tier_for_model(model) or []
    if not tiers:
        return False, f"模型不在可用清单：{model}"
    ok, why = tier_available(tiers[0], env)
    return ok, why


async def generation_readiness(user_id: str, role: str = "writer") -> dict:
    """生成前的模型可用性快照（P1-04 + 第六轮 R5-A1）。

    - 网页通道：未登录 / 已登录未验证 / 已验证可用（cookie 存在不算可用）
    - 没有用户选定的模型：直接 unconfigured，不探测 Agnes/AMD 内置链
    - Agnes 等厂商模型：用户主动选时才探活
    返回 {ready, source, model, channels, hint, agnes_key_present}
    """
    env = _load_env()
    agnes_key_present = bool(env.get("AGNES_API_KEY"))
    model = await resolve_model_for_role(user_id, role)
    channels: list[dict] = []

    def _state_from(ok: bool, why: str) -> str:
        if ok:
            return "已验证可用"
        if "缺密钥" in why:
            return "缺密钥"
        if why in ("未登录", "已登录未验证", "已验证可用"):
            return why
        if "未登录" in why or "未挂载" in why or "没有登录" in why or "登录已失效" in why:
            return "未登录"
        if "已登录未验证" in why:
            return "已登录未验证"
        return "未验证"

    if model:
        ok, why = model_ready(model, env)
        # 用户直接选 Agnes 时也要探活，不能只看 Key 存在
        tiers = _tier_for_model(model) or []
        state = _state_from(ok, why)
        if ok and tiers and str(tiers[0].get("name", "")).lower().startswith("agnes"):
            pr = _probe_agnes(tiers[0], env)
            if pr.get("status") != "ok":
                ok, why = False, f"Agnes 探活失败：{pr.get('detail') or pr.get('status')}"
                state = "密钥无效" if pr.get("status") == "auth" else "已配置未验证"
        channels.append({
            "name": "自定义/指定模型", "model": model, "ready": ok,
            "why": why, "state": state,
            "key_env": "AGNES_API_KEY" if "agnes" in model.lower() else "",
        })
        ready = ok
        source = "user_model"
    else:
        # 2026-12-08：不再把 Agnes/AMD 内置链当新用户默认。
        # 没有用户选定的模型 = 未配置；先引导登录后的设置，不偷用开发机 Key。
        ready = False
        source = "unconfigured"

    if ready:
        hint = ""
    elif source == "unconfigured":
        hint = (
            "还没有选择写作模型。请先到「设置 → 模型分配」选择一个模型，"
            "或点「+ 添加」填自己的 BaseURL / 模型 ID / API Key；"
            "没有配置前不会调用任何厂商，也不会把开发机的 Agnes Key 当默认。"
        )
    else:
        hint = (
            "所选模型还没有通过可用性校验（缺密钥 / BaseURL 错误 / 网络不通）；"
            "请到设置里检查后重试。网页通道须先登录并完成探活（已登录未验证 ≠ 可用）。"
        )
    return {
        "ready": ready,
        "source": source,
        "model": model,
        "channels": channels,
        "hint": hint,
        "agnes_key_present": agnes_key_present,
        "agnes_key_name": "AGNES_API_KEY",
    }


async def resolve_model_for_role(user_id: str, role: str) -> str:
    """查用户为该 role 配的模型；没有则返回空串（用默认降级链）。"""
    from sqlalchemy import select

    from lib.db import get_session_factory
    from lib.models import Setting

    factory = get_session_factory()
    async with factory() as session:
        row = (await session.execute(
            select(Setting).where(Setting.user_id == user_id, Setting.key == f"model.{role}")
        )).scalar_one_or_none()
        return (row.value if row else "") or ""


async def resolve_temperature_for_role(user_id: str, role: str) -> float | None:
    """查用户为该 role 自调的温度；没配返回 None（用默认）。"""
    from sqlalchemy import select

    from lib.db import get_session_factory
    from lib.models import Setting

    factory = get_session_factory()
    async with factory() as session:
        row = (await session.execute(
            select(Setting).where(Setting.user_id == user_id, Setting.key == f"temp.{role}")
        )).scalar_one_or_none()
        if not row or not row.value:
            return None
        try:
            return float(row.value)
        except ValueError:
            return None


def strip_code_fence(text: str) -> str:
    """模型常把 JSON 包在 ```json 里，剥掉。"""
    t = text.strip()
    m = re.match(r"^```[a-zA-Z]*\s*\n(.*?)\n```\s*$", t, re.S)
    return (m.group(1) if m else t).strip()


def _repair_smart_quote_values(text: str) -> str:
    """把模型把 JSON 字符串边界写成中文弯引号的常见畸形修回 ASCII。

    只处理“键: “值””整行形态，值内部的弯引号保持原样（它们不是 JSON 边界）。
    典型：`"quote": “我要搬鱼。”沈砚说，“筐太重了。”`
    """
    out: list[str] = []
    pat = re.compile(r'^(\s*"(?:[^"\\]|\\.)*"\s*:\s*)“(.+)”(\s*[,}]?\s*)$')
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = pat.match(line)
        if not m:
            out.append(line)
            continue
        inner = m.group(2).replace('"', '\\"')
        suffix = m.group(3)
        if not suffix.strip():
            # 原模型经常漏掉字符串后的逗号；只有下一行还是键时才补，避免尾逗号。
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and re.match(r'\s*"', lines[j]):
                suffix = ","
        out.append(f'{m.group(1)}"{inner}"{suffix}')
    return "\n".join(out)


def _repair_unquoted_string_values(text: str) -> str:
    """修模型漏写字符串起始引号的行：`"role":功能性角色",`。

    只处理“键: 非引号开头 + 行尾闭合引号”的非法行；合法 JSON 行以
    引号开头，不会被误改。
    """
    out: list[str] = []
    pat = re.compile(
        r'^(\s*"(?:[^"\\]|\\.)*"\s*:\s*)'
        r'([^\s"\[\]{},][^"\n]*?)"(\s*[,}]?\s*)$'
    )
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            out.append(f'{m.group(1)}"{m.group(2)}"{m.group(3)}')
        else:
            out.append(line)
    return "\n".join(out)


def _repair_unclosed_json_lines(text: str) -> str:
    """模型经常在长句 why/fix 末尾漏掉 ASCII 引号/逗号；按行补齐。"""
    lines = text.splitlines()
    out: list[str] = []
    key_re = re.compile(r'^\s*"(?:[^"\\]|\\.)*"\s*:')
    for i, line in enumerate(lines):
        if key_re.match(line) and line.count('"') % 2 == 1:
            line += '"'
        stripped = line.rstrip()
        # 对象/数组的开头不是“缺逗号的值行”，不能补逗号（`"protagonist": {`）。
        if key_re.match(line) and not stripped.endswith(("{", "[")):
            if not stripped.endswith((",", "}")):
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and re.match(r'\s*"(?:[^"\\]|\\.)*"\s*:', lines[j]):
                    line = line.rstrip() + ","
        out.append(line)
    return "\n".join(out)


def _clean_parsed_strings(obj: Any) -> Any:
    """清掉 JSON 里被当成转义解析出来的回车（2026-12-08 实包）。

    `$\\rightarrow$` 在 JSON 里是合法转义 `\\r`，json.loads 会解析成「CR + ightarrow」，
    写盘时再被 T3 读回校验判成不一致。这里统一把这段还原成箭头，其余裸 CR 删除。
    """
    if isinstance(obj, str):
        return obj.replace("\rightarrow", "→").replace("\r", "")
    if isinstance(obj, list):
        return [_clean_parsed_strings(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _clean_parsed_strings(v) for k, v in obj.items()}
    return obj


def _repair_json_backslashes(t: str) -> str:
    """修模型把 LaTeX 命令写进 JSON 字符串导致的非法转义（2026-12-08 实包）。

    实测：章纲卡写 `$\\le$` / `$\\rightarrow$`，`JSONDecodeError` 直接判整卡失败。
    规则：`\\` 后跟合法单字母转义（n/r/t/b/f）或 `\\u` 保持原样；其余字母串
    （如 `\\le`、`\\rightarrow`）补成 `\\\\`，让原文按字面保留。
    """
    def repl(m: re.Match) -> str:
        word = m.group(1)
        if word in ("n", "r", "t", "b", "f", "u"):
            return m.group(0)
        return "\\\\" + word

    return re.sub(r"\\([A-Za-z]+)", repl, t)


def parse_json_loose(text: str) -> Any:
    """宽容解析模型返回的 JSON（剥 fence → 直接 loads → 抓第一个完整 JSON 值）。

    同时支持 **对象 `{...}` 和数组 `[...]`**（2026-11-30 修：原来只抓花括号，
    导致关系抽取返回数组时解析成 None）。
    2026-12-07：修模型用中文弯引号当 JSON 字符串边界（Agnes 实测会把
    `"quote": “原文”` 写成非法 JSON，导致整章质检被判 failed）。
    """
    t = strip_code_fence(text)
    # 先按原样解析：模型有时输出完全合法的 JSON，后面的“修补”反而会把它改坏。
    # strict=False 允许字符串里的裸换行（模型长 logline 常见），但不接受缺引号/缺逗号。
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass
    t = _repair_smart_quote_values(t)
    t = _repair_json_backslashes(t)
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass
    t = _repair_unquoted_string_values(t)
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass
    t = _repair_unclosed_json_lines(t)
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass

    # 抓第一段完整的 [] 或 {}
    starts = [i for i in (t.find("["), t.find("{")) if i >= 0]
    if not starts:
        return None
    start = min(starts)
    opener = t[start]
    closer = "]" if opener == "[" else "}"

    # 括号配对扫描（跳过字符串内的括号）
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                try:
                    return _clean_parsed_strings(json.loads(t[start: i + 1]))
                except json.JSONDecodeError:
                    return None
    return None


def _hard_rules_with_settings(parts: dict[str, str]) -> str:
    """口径表 + 3A 人工勾选入库的设定；口径表优先，避免候选覆盖硬设定。"""
    def pick(label: str) -> str:
        for k, v in parts.items():
            if label in k and str(v or "").strip():
                return str(v)
        return ""

    base = pick("口径表") or "（无）"
    extra = pick("已确认设定")
    if extra:
        return (
            base
            + "\n\n【已确认设定（人勾选入库；与口径表冲突时以口径表为准）】\n"
            + extra
        )
    return base


def generate_chapter(ctx: dict, instruction: str = "", model: str = "",
                     cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    """用装配好的上下文生成一章草稿。

    ctx: assemble_context() 的返回（parts 里有每件的 text）
    model: 用户为 writer 角色配置的模型；空串走默认降级链。
    cancel_check: 用户取消检查（异步任务用），取消后不再尝试下一档。
    """
    from server.prompting.registry import get_prompt

    parts = {p["label"]: p["text"] for p in ctx.get("parts", [])}

    def pick(*keys: str) -> str:
        for k in keys:
            for label, text in parts.items():
                if k in label and text.strip():
                    return text
        return "（无）"

    prompt = get_prompt("chapter_draft").render(
        outline_card=pick("章纲卡"),
        prev_state=pick("上一章状态"),
        voices=pick("声纹"),
        style=pick("文风"),
        foreshadow=pick("伏笔"),
        hard_rules=_hard_rules_with_settings(parts),
        # 以下 6 块原先装配了却没进 prompt（assemble_context 白读盘）。v3 起接上。
        # 注意：style_paradigm 必须用「风格范式」，不能用「文风」——后者会撞「文风指纹」。
        worldview=pick("世界观设定"),
        master_outline=pick("总纲"),
        volume_outline=pick("卷纲"),
        volume_arc=pick("卷弧"),
        style_paradigm=pick("风格范式"),
        clock=pick("clock"),
        # 2026-12-09 加：故事线节点 + 信息悬念地图（对标马良 51 份节点 / 30 条悬念）
        story_nodes=pick("故事线节点"),
        suspense_map=pick("信息悬念地图"),
        prev_prose=pick("前文样本量化"),
        instruction=instruction or "（无额外要求）",
    )

    r = _chat("writer", [{"role": "user", "content": prompt}], max_tokens=16000, model=model,
              cancel_check=cancel_check)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "生成失败",
                "cancelled": bool(r.get("cancelled")),
                "attempts": r.get("attempts", [])}

    text = (r.get("text") or "").strip()
    return {
        "ok": bool(text),
        "text": text,
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "degraded": r.get("degraded", False),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
        "error": "" if text else "模型返回空文本",
    }


def repair_chapter(ctx: dict, draft_text: str, issues: list[dict], model: str = "",
                   cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    """按质检 P1 修稿（自动修复循环用）。

    只修 issues 指出的硬伤，输出完整修订稿；不新增剧情。失败返回 ok=False，
    由调用方决定保留上一稿还是标记 needs_attention。
    """
    from server.prompting.registry import get_prompt

    parts = {p["label"]: p["text"] for p in ctx.get("parts", [])}

    def pick(*keys: str) -> str:
        for k in keys:
            for label, text in parts.items():
                if k in label and text.strip():
                    return text
        return "（无）"

    lines = []
    for i, it in enumerate(issues[:20], 1):
        if not isinstance(it, dict):
            continue
        quote = str(it.get("quote") or "").strip()
        why = str(it.get("why") or it.get("detail") or "").strip()
        fix = str(it.get("fix") or "").strip()
        typ = str(it.get("type") or it.get("kind") or "问题").strip()
        lines.append(f"{i}. [{typ}] 原文：{quote[:80]}｜原因：{why[:120]}｜改法：{fix[:120]}")
    issues_text = "\n".join(lines) or "（质检未给出可读条目，按硬约束自查）"

    prompt = get_prompt("chapter_repair").render(
        outline_card=pick("章纲卡"),
        draft_text=draft_text[:24000],
        issues=issues_text,
        # 修稿必须知道当前对白占比，否则会"为通顺"把对白改成叙述。
        quant_actual=format_measure(measure_style(draft_text)),
        hard_rules=_hard_rules_with_settings(parts),
        # 修稿写手比初稿写手更需要这几块：修稿最常见的翻车是"为通顺砍对白"和"顺手说破伏笔"。
        # 原先 repair 只有 4 个变量，等于让修稿写手在不知道文风准绳与扣留清单的情况下改稿。
        worldview=pick("世界观设定"),
        master_outline=pick("总纲"),
        volume_outline=pick("卷纲"),
        volume_arc=pick("卷弧"),
        voices=pick("声纹"),
        style_paradigm=pick("风格范式"),
        clock=pick("clock"),
        # 2026-12-09 加：修稿也要知道故事线与扣留清单，否则会把伏笔说破
        story_nodes=pick("故事线节点"),
        suspense_map=pick("信息悬念地图"),
    )
    r = _chat("writer", [{"role": "user", "content": prompt}], max_tokens=16000, model=model,
              cancel_check=cancel_check)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "修稿失败",
                "cancelled": bool(r.get("cancelled"))}
    text = strip_code_fence((r.get("text") or "").strip())
    return {
        "ok": bool(text),
        "text": text,
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
        "error": "" if text else "修稿返回空文本",
    }


def expand_chapter(ctx: dict, draft_text: str, target_words: int = 2200, model: str = "",
                   cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    """把偏短但剧情完整的草稿扩写到 target_words 以上。

    只扩写原有场景，不新增剧情/设定；扩写结果仍要过原质检 + 机检，
    不合格就不自动采纳。返回 ok=False 时调用方保留原稿。
    """
    from server.prompting.registry import get_prompt

    parts = {p["label"]: p["text"] for p in ctx.get("parts", [])}

    def pick(*keys: str) -> str:
        for k in keys:
            for label, text in parts.items():
                if k in label and text.strip():
                    return text
        return "（无）"

    prompt = get_prompt("chapter_expand").render(
        outline_card=pick("章纲卡"),
        draft_text=draft_text[:24000],
        target_words=str(max(2000, min(4000, int(target_words or 2200)))),
        hard_rules=_hard_rules_with_settings(parts),
        voices=pick("声纹"),
        # 扩写也是重写正文，同样需要文风准绳与扣留清单（否则为凑字会把对白改成叙述）
        worldview=pick("世界观设定"),
        master_outline=pick("总纲"),
        volume_outline=pick("卷纲"),
        volume_arc=pick("卷弧"),
        style_paradigm=pick("风格范式"),
        clock=pick("clock"),
    )
    r = _chat("writer", [{"role": "user", "content": prompt}], max_tokens=16000, model=model,
              cancel_check=cancel_check)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "扩写失败",
                "cancelled": bool(r.get("cancelled"))}
    text = strip_code_fence((r.get("text") or "").strip())
    return {
        "ok": bool(text),
        "text": text,
        "model": r.get("model"),
        "tier": r.get("tier_used"),
        "prompt_tokens": r.get("prompt_tokens"),
        "completion_tokens": r.get("completion_tokens"),
        "error": "" if text else "扩写返回空文本",
    }


# ---- P2-1：质检返回文本的结论化清洗（确定性代码闭环，不靠 prompt 自觉）----

_QC_TEXT_LIMIT = 300  # why/fix/summary 硬上限（Python len 计，含标点）
_QC_FALLBACK = "未给出可读结论"

# 元话语审视类强动词。必须“代词 + 可选状语 + 本类动词”整组命中才算元话语，
# 否则像“我们走进档案馆”这种正文主语句不许误删。
# 裸“看”不在强动词表内：“看到/看见/看清”是正文组合，会被误吃成残句；
# 裸“看”只在带量词(+短宾语)、或带短宾语且后接冒号/句末时才算元话语（见 _QC_META_KAN）。
_QC_META_VERBS = (
    "重读", "复读", "回看", "回溯", "对照", "核对", "查看", "考量", "推敲",
    "审视", "检查", "看看", "梳理", "确认", "分析", "判断", "想想", "想",
)
_QC_META_ADVERBS = ("先", "再", "重新", "仔细", "来", "一起", "需要", "应该", "可以", "要", "又", "应当")
# 裸“看”的元话语形态：
#   1) 看+量词(一遍/一下…) [+短宾语]，宾语后可接冒号/句末/逗号；
#   2) 看+短宾语(章纲/原文)，只认冒号/句末（逗号留给正文，防“看到…”被误吃）。
_QC_META_KAN = (
    r"看(?:一遍|一下|一番|一回|几次)[^\s，,。：:！？!?；;]{0,6}"
    r"(?:[：:]|(?=[，,。！？!?；;\s]*$)|(?=[，,]))"
    r"|看[^\s，,。：:！？!?；;]{0,6}(?:[：:]|(?=[，,。！？!?；;\s]*$))"
)
_QC_META_RE = re.compile(
    r"(?:让我们|让我|我们|我)"
    r"(?:" + "|".join(_QC_META_ADVERBS) + r")*"
    r"(?:"
    + "|".join(sorted(_QC_META_VERBS, key=len, reverse=True))
    + r"|" + _QC_META_KAN
    + r")"
    r"(?:一遍|一下|一番|一回|几次)?"
    r"(?:[^\s，,。：:]{0,6}(?:[：:]|(?=[。！？!?；;\s]*$)))"
    r"?"
    r"\s*[：:，,。]?\s*"
)
_QC_LEAD_PHRASES = ("实际上", "事实上", "等等", "说白了", "老实说")
_QC_LEAD_RE = re.compile(r"(?:" + "|".join(_QC_LEAD_PHRASES) + r")\s*[，,：:]?\s*")
_QC_OPEN_RE = re.compile(r"^(?:嗯+|呃+|好的?|okay|ok)\s*[，,。：:]\s*", re.I)
_QC_CONNECTOR_RE = re.compile(r"^(?:首先|接下来|然后|不过|但是|然而)\s*[，,：:]?\s*")
_QC_CONCLUSION_LEADS = ("修正思路", "结论", "判定", "核心", "问题")
# 连接标点（句首/句尾可剥）；终结符 。！？ 属结论句本身，必须保留
_QC_CONNECTOR_CHARS = " ，,、；;：:"
_QC_TERMINAL_CHARS = "。！？!?"
_QC_ALL_STRIP = _QC_CONNECTOR_CHARS + _QC_TERMINAL_CHARS
_QC_SENTENCE_RE = re.compile(r"(?<=[。！？!?；;])")
_QC_BOUNDARY_RE = re.compile(r"(?<=[，、；;：:。！？!?])")
# 句号后紧跟的收尾引号/括号会被 _QC_SENTENCE_RE 切成独立残片，必须并回前句。
_QC_CLOSERS = "”’」』】）)]}"


def _strip_qc_meta(sentence: str) -> str:
    """去掉单句内的元话语前缀/插入语，保留其后的事实结论与句末终结符。"""
    s = sentence
    for _ in range(3):
        n = _QC_META_RE.sub("", s)
        n = _QC_LEAD_RE.sub("", n)
        n = _QC_CONNECTOR_RE.sub("", n)
        n = re.sub(r"\s+", " ", n).strip(_QC_CONNECTOR_CHARS)
        if n == s:
            break
        s = n
    return s


def _truncate_qc(text: str, limit: int = _QC_TEXT_LIMIT) -> str:
    """按标点边界截到 ≤limit；不切半句，不以连接标点结尾；句末终结符保留。"""
    if len(text) <= limit:
        return text
    parts = _QC_BOUNDARY_RE.split(text)
    out = ""
    for part in parts:
        if len(out) + len(part) <= limit:
            out += part
        else:
            break
    out = out.rstrip(_QC_CONNECTOR_CHARS)
    if not out:
        out = text[:limit].rstrip(_QC_CONNECTOR_CHARS)
    if len(out) < len(text) and not out.endswith(_QC_TERMINAL_CHARS) and len(out) + 1 <= limit:
        out += "…"
    return out


def _clean_qc_text(text: Any) -> str:
    """把质检模型的自言自语收敛成结论化说明（P2-1）。

    模型偶尔违反“只输出 JSON”的约束，在 why/fix/summary 里写“让我们重新审视…”
    “实际上…”等整段推理。UI 只该看到结论：这里确定性地去掉元话语，优先取结论句，
    硬上限 300 字符；清洗后为空给中性兜底，绝不把原文塞回去。
    """
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s:
        return ""

    # 模型已经给出短结论（≤300、无元话语）时原样保留。
    # 旧逻辑一律取“最后一句”，会把 "…如“今夜三份。誊完了吗。”" 截成 `誊完了吗。”`，
    # 甚至把句末收尾引号当成独立句子，P1 的 why/fix 只剩一个 `”`。
    if (
        len(s) <= _QC_TEXT_LIMIT
        and not _QC_META_RE.search(s)
        and not _QC_LEAD_RE.search(s)
        and not _QC_CONNECTOR_RE.search(s)
        and not _QC_OPEN_RE.search(s)
    ):
        return s

    s = _QC_OPEN_RE.sub("", s)

    raw_sentences = [_strip_qc_meta(x) for x in _QC_SENTENCE_RE.split(s)]
    sentences: list[str] = []
    for x in raw_sentences:
        if x.strip() and all(ch in _QC_CLOSERS for ch in x.strip()):
            if sentences:
                sentences[-1] += x.strip()
            continue
        sentences.append(x)
    sentences = [x for x in sentences if x.strip(_QC_ALL_STRIP)]
    if not sentences:
        return _QC_FALLBACK

    # 优先取结论引导词所在句；否则取末尾完整结论句（推理链最后一句通常是结论）
    picked = ""
    for sent in reversed(sentences):
        if sent.startswith(_QC_CONCLUSION_LEADS):
            picked = sent
            break
    if not picked:
        picked = sentences[-1]

    picked = _strip_qc_meta(picked)
    picked = _truncate_qc(picked)
    picked = picked.strip(_QC_CONNECTOR_CHARS)
    return picked or _QC_FALLBACK


def _clean_qc_issue(issue: Any) -> Any:
    if not isinstance(issue, dict):
        return issue
    out = dict(issue)
    for k in ("why", "fix"):
        if k in out:
            out[k] = _clean_qc_text(out[k])
    return out


def detect_style_drift(draft_text: str, baseline: dict) -> list[dict]:
    """文风漂移检测（2026-12-09 新增，缺口 #14）。

    和「对阈值」不同：这里比的是**本草稿 vs 本书前文均值**，看的是"是不是换了个人在写"。
    baseline 来自 production._prev_prose_fingerprint（第 2 章起才有）。

    返回 issues 列表（可直接塞进质检结果），无漂移时返回空列表。
    """
    import re as _re
    if not baseline:
        return []

    body = _re.sub(r"^---\n.*?\n---\n", "", draft_text or "", flags=_re.S)

    def han(x: str) -> int:
        return len(_re.findall(r"[\u4e00-\u9fff]", x))

    total = han(body)
    if total < 100:
        return []

    sents = [s.strip() for s in _re.split(r"[。！？…]", body) if han(s) > 0]
    slens = sorted(han(s) for s in sents)
    paras = [x.strip() for x in body.split("\n") if x.strip()]
    plens = sorted(han(x) for x in paras if han(x) > 0)
    quotes = _re.findall(r"[“「]([^”」]{1,400})[”」]", body)
    dlg = sum(han(q) for q in quotes)
    now = {
        "sent_median": slens[len(slens) // 2] if slens else 0,
        "para_median": plens[len(plens) // 2] if plens else 0,
        "dialogue_ratio": round(dlg / total * 100, 1),
        "exclamation": body.count("！") + body.count("!"),
    }

    issues: list[dict] = []

    def add(kind: str, cur, base, why: str, level: str = "P2"):
        issues.append({
            "level": level,
            "type": "文风量化",
            "quote": "",
            "why": f"{kind}漂移：本章 {cur}，前文均值 {base:.0f}。{why}",
            "fix": f"按前文区间调整（目标是回到 {base:.0f} 附近），不要建立新的写法习惯",
        })

    b = baseline
    # 句长漂移：偏离 40% 以上
    if b.get("sent_median") and now["sent_median"]:
        d = abs(now["sent_median"] - b["sent_median"]) / b["sent_median"]
        if d > 0.40:
            add("句长中位", f"{now['sent_median']} 字", b["sent_median"],
                "句子忽长忽短会让读者觉得换了个人在写。")
    # 段长漂移：偏离 50% 以上
    if b.get("para_median") and now["para_median"]:
        d = abs(now["para_median"] - b["para_median"]) / b["para_median"]
        if d > 0.50:
            add("段长中位", f"{now['para_median']} 字", b["para_median"],
                "段落节奏变了，读者会感到读起来不像同一本书。")
    # 对白占比漂移：绝对差 >12 个百分点
    if b.get("dialogue_ratio"):
        d = abs(now["dialogue_ratio"] - b["dialogue_ratio"])
        if d > 12:
            add("对白占比", f"{now['dialogue_ratio']}%", b["dialogue_ratio"],
                "对白比例突变是最明显的文风漂移信号。")

    return issues


def measure_style(text: str) -> dict[str, Any]:
    """确定性算出文风量化指标（不靠模型自带的感觉）。

    为什么必须代码算：模型自己数不准汉字数和对白占比，
    让它"自己判断对白够不够"等于没检查（AGENTS T1：不能靠 AI 自觉）。
    """
    import re as _re

    body = _re.sub(r"^---\n.*?\n---\n", "", text or "", flags=_re.S)

    def han(s: str) -> int:
        return len(_re.findall(r"[\u4e00-\u9fff]", s))

    total = han(body)
    quotes = _re.findall(r"[“「]([^”」]{1,400})[”」]", body)
    dlg = sum(han(q) for q in quotes)
    paras = [p.strip() for p in body.split("\n") if p.strip()]
    lens = sorted(han(p) for p in paras if han(p) > 0)
    return {
        "han": total,
        "dialogue_han": dlg,
        "dialogue_ratio": round(dlg / total * 100, 1) if total else 0.0,
        "dialogue_lines": len(quotes),
        "paragraphs": len(lens),
        "para_median": lens[len(lens) // 2] if lens else 0,
        "para_longest": lens[-1] if lens else 0,
        "exclamation": body.count("！") + body.count("!"),
    }


def format_measure(m: dict[str, Any]) -> str:
    """把量化结果写成给质检看的事实清单。

    ⚠ 口径单一来源：全部从 style_library.QUANT 取，不在这里另写一套数字。
    （2026-12-09 踩过：契约写 2200–2600、质检判 2200–2800，模型按契约写却被判超标/漏判）
    """
    from server.prompting.style_library import QUANT

    lo, hi = 40, 55
    ratio = m["dialogue_ratio"]
    dh_lo, dh_hi = QUANT["dialogue_han_lo"], QUANT["dialogue_han_hi"]
    dlg = m["dialogue_han"]
    # 绝对量优先：模型看百分比要做除法，看"对白汉字够不够"是直接可数的。
    if dlg < dh_lo:
        d_verdict = f"**低于下限，必须补对话**（还差 {dh_lo - dlg} 字）"
    elif dlg > dh_hi:
        d_verdict = f"高于上限（多了 {dlg - dh_hi} 字），可删冗余寒暄"
    else:
        d_verdict = "达标"

    ratio_note = "达标" if lo <= ratio <= hi else ("偏低" if ratio < lo else "偏高")

    w_lo, w_hi = QUANT["chapter_words_lo"], QUANT["chapter_words_hi"]
    han = m["han"]
    w_verdict = "达标" if w_lo <= han <= w_hi else ("**低于下限，要补场面**" if han < w_lo else "**高于上限，要删重复与无效描写（先删叙述，别删对白）**")

    pm, pl = QUANT["para_median_max"], QUANT["para_longest_max"]
    ex = QUANT["exclamation_max"]
    return "\n".join([
        f"- **对白汉字：{dlg} 字**（硬指标 {dh_lo}–{dh_hi}）→ {d_verdict}",
        f"- 对白占比：{ratio}%（参考值 {lo}–{hi}%，{ratio_note}；占比受字数影响，**以绝对量为准**）",
        f"- 对白句数：{m['dialogue_lines']}",
        f"- 全章汉字：{han}（要求 {w_lo}–{w_hi}）→ {w_verdict}",
        f"- 段落数：{m['paragraphs']}",
        f"- **段长中位：{m['para_median']} 字**（要求 ≤{pm}）→ {'达标' if m['para_median'] <= pm else '**超标**'}",
        f"- **最长段：{m['para_longest']} 字**（要求 ≤{pl}）→ {'达标' if m['para_longest'] <= pl else '**超标**'}",
        f"- 感叹号：{m['exclamation']}（要求 ≤{ex}）→ {'达标' if m['exclamation'] <= ex else '**超标**'}",
    ])


def check_chapter(ctx: dict, draft_text: str, model: str = "",
                  cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    """机检：让质检岗按章纲卡查草稿。返回解析后的 JSON。

    model: 用户为 qc 角色配置的模型；空串走默认降级链。
    cancel_check: 用户取消检查（异步任务用）。
    """
    from server.prompting.registry import get_prompt

    parts = {p["label"]: p["text"] for p in ctx.get("parts", [])}

    def pick(*keys: str) -> str:
        for k in keys:
            for label, text in parts.items():
                if k in label and text.strip():
                    return text
        return "（无）"

    # 量化指标由代码算，作为事实交给质检；质检不许自己重数。
    m = measure_style(draft_text)

    prompt = get_prompt("chapter_check").render(
        outline_card=pick("章纲卡"),
        draft_text=draft_text[:24000],
        voices=pick("声纹"),
        hard_rules=_hard_rules_with_settings(parts),
        style_paradigm=pick("风格范式"),
        quant_actual=format_measure(m),
        # 2026-12-09 加：质检要能判「该兑现的兑没兑现」「必须扣留的有没有说破」
        story_nodes=pick("故事线节点"),
        suspense_map=pick("信息悬念地图"),
    )

    r = _chat("qc", [{"role": "user", "content": prompt}], max_tokens=4000, model=model,
              cancel_check=cancel_check)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "质检调用失败",
                "cancelled": bool(r.get("cancelled")), "raw": ""}

    raw = r.get("text") or ""
    parsed = parse_json_loose(raw)
    if not isinstance(parsed, dict):
        # 解析不出来 / 返回了数组，都不算通过（T2：不许拿"没报错"当合格）
        kind = "数组" if isinstance(parsed, list) else "非法 JSON"
        return {"ok": False, "error": f"质检返回{kind}，期望对象", "raw": raw[:800]}

    issues = [_clean_qc_issue(i) for i in (parsed.get("issues") or [])]

    # 2026-12-09 加：文风漂移检测（代码算，不靠模型自己感觉）。
    # 比的是「本章 vs 本书前文均值」，不是「达标/不达标」——抓的是"换了个作者"。
    try:
        _baseline = (ctx or {}).get("prev_prose_fingerprint") or {}
        issues.extend(detect_style_drift(draft_text, _baseline))
    except Exception:
        pass   # 漂移检测失败不影响质检主流程

    p1 = [i for i in issues if isinstance(i, dict) and str(i.get("level", "")).upper() == "P1"]
    return {
        "ok": True,
        "pass": bool(parsed.get("pass")) and not p1,
        "issues": issues,
        "p1_count": len(p1),
        "p2_count": len(issues) - len(p1),
        "scene_beats_covered": parsed.get("scene_beats_covered"),
        "summary": _clean_qc_text(parsed.get("summary", "")),
        "model": r.get("model"),
        "degraded": r.get("degraded", False),
        "raw": raw[:2000],
    }


# ---- 定向续写（光标级 + 多候选，借鉴 AI-Novel + 旧稿创作交接）----

CONTINUE_INTENTS: dict[str, str] = {
    "continue": "继续写下一段：顺着当前场景自然往下推进，保持节奏。",
    "transition": "过渡：在场景/时间/视角之间做一段简洁自然的衔接。",
    "dialogue": "对白：以人物对话为主推进，声纹必须准确，减少叙述。",
    "description": "描写：聚焦环境、物件、身体感知的细节，动作要可感知。",
    "inner_thought": "内心：写人物的判断、盘算与认知翻层，不写成空泛抒情。",
    "conflict": "冲突：引入或升级对抗、阻力与危机感，推进矛盾。",
    # 兼容旧稿 creativeHandoff 的语义
    "continue_scene": "继续当前场景：顺着当前场景自然往下推进。",
    "reuse_clue": "回收旧线索：优先考虑伏笔，让一条已埋的线索在此处派上用场。",
    "opponent_move": "对手下一步：从对手/阻力一方的视角推进，写他的动作与打算。",
}


def continue_at_cursor(
    ctx: dict,
    intent: str,
    before: str,
    after: str,
    count: int = 3,
    instruction: str = "",
    model: str = "",
) -> dict[str, Any]:
    """光标级定向续写：返回 2-3 个候选，人挑一个插入（不自动落盘，T1）。

    ctx: assemble_context() 的返回（复用章纲卡/声纹/文风/伏笔/口径表）。
    before/after: 光标前/后的正文（服务端不信任前端，截到合理长度）。
    """
    from server.prompting.registry import get_prompt

    parts = {p["label"]: p["text"] for p in ctx.get("parts", [])}

    def pick(*keys: str) -> str:
        for k in keys:
            for label, text in parts.items():
                if k in label and text.strip():
                    return text
        return "（无）"

    # 服务端截断：光标前后各取有限字数，防止超预算
    before = (before or "")[-4000:]
    after = (after or "")[:2000]
    intent_text = CONTINUE_INTENTS.get(intent, CONTINUE_INTENTS["continue"])
    if intent not in CONTINUE_INTENTS:
        intent_text += f"（作者自定义意图：{intent[:80]}）"

    n = max(2, min(3, int(count or 3)))  # 强制 2-3，与 AI-Novel 一致

    prompt = get_prompt("continue_cursor").render(
        intent=intent_text,
        before=before if before.strip() else "（光标在章首，前面没有正文）",
        after=after if after.strip() else "（光标在章末，后面没有正文）",
        outline_card=pick("章纲卡"),
        voices=pick("声纹"),
        style=pick("文风"),
        hard_rules=_hard_rules_with_settings(parts),
        foreshadow=pick("伏笔"),
        count=n,
        instruction=instruction or "（无额外要求）",
    )

    r = _chat("writer", [{"role": "user", "content": prompt}], max_tokens=5000, model=model)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "续写调用失败", "attempts": r.get("attempts", [])}

    candidates = _parse_candidates(r.get("text") or "", n)

    # 内测 P3-02：模型常常只给 1 个候选，界面文案写「2-3 个」就对不上。
    # 不足 2 个时补调一次（要求写法不同），合并去重；仍不足就如实返回 1 个并说明。
    retried = False
    if len(candidates) < 2:
        retried = True
        prompt2 = prompt + "\n\n（上一次只给出不足两个候选。请换**不同**的写法重给，" \
                            f"严格返回 {n} 个 JSON 对象数组，content 各不重复。）"
        r2 = _chat("writer", [{"role": "user", "content": prompt2}], max_tokens=3200, model=model)
        if r2.get("ok"):
            for c in _parse_candidates(r2.get("text") or "", n):
                key = c["content"][:40]
                if any(x["content"][:40] == key for x in candidates):
                    continue
                c["id"] = f"c{len(candidates) + 1}"
                candidates.append(c)
                if len(candidates) >= n:
                    break

    if not candidates:
        return {
            "ok": False,
            "error": "模型没给出可用候选（返回的不是 JSON 数组或内容为空），请重试",
            "raw": (r.get("text") or "")[:600],
        }

    return {
        "ok": True,
        "intent": intent,
        "candidates": candidates[:n],
        "model": r.get("model"),
        "degraded": r.get("degraded", False) or retried,
        "note": ("候选未写入正文，需人工选择插入后再保存"
                 if len(candidates) >= 2 else
                 f"模型这次只给出 1 个可用候选（已自动补生成一次），可直接插入或再点一次生成"),
    }


def _parse_candidates(raw: str, n: int) -> list[dict[str, str]]:
    """把模型返回的 JSON 数组解析成候选列表（过滤空内容，最多 n 个）。"""
    parsed = parse_json_loose((raw or "").strip())
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, str]] = []
    for item in parsed[:n]:
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        out.append(
            {
                "id": f"c{len(out) + 1}",
                "label": str(item.get("label") or f"候选{len(out) + 1}")[:40],
                "content": content,
                "rationale": str(item.get("rationale") or "")[:200],
                "risk": str(item.get("risk") or "")[:200],
            }
        )
    return out


def word_count(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def save_draft_file(root: Path, rel: str, payload: dict) -> Path:
    """落盘草稿 JSON 并读回校验（T3）。"""
    from lib.path_safety import safe_join

    p = safe_join(root, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    p.write_text(text, encoding="utf-8", newline="\n")
    if p.read_text(encoding="utf-8") != text:
        raise RuntimeError(f"草稿写入后读回不一致：{rel}")
    return p
