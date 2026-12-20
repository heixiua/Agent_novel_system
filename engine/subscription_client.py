#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""订阅制 LLM 通道：WorkBuddy / Trae（用已登录账号的积分，不烧 API key）。

## 为什么这个模块存在

engine/api_client.py 里曾写死一条**错误结论**：
    "dsh-connect-workbuddy 只能活在 DSH 进程内，独立 Python 进程够不着"
2026-12-01 实证推翻：WorkBuddy 的凭证是**明文 JWT**，存在 vault 的 json 里；
独立 Python 进程直接读 token + `POST https://copilot.tencent.com/v2/chat/completions`
就能拿到回复（实测 deepseek-v4.1-flash 返回"收到"）。**完全不需要 DSH 进程**。

## 关键事实（源码级，见 docs/research/订阅制积分通道_WorkBuddy与Trae_20261201.md）

- 网关：CN `https://copilot.tencent.com`（白名单：copilot.tencent.com / tencentbuddy.com /
  workbuddy.cn / codebuddy.cn）；国际版走 workbuddy.ai
- 端点：`/v2/chat/completions`，**必须 stream=true**（非流式返回 11101 "Non-stream not supported"）
- 鉴权：`Authorization: Bearer <明文JWT>`
- 凭证：DSH_HOME/workbuddy-vault/cn/<accountId>.json 里的 `auth.accessToken`
- Trae：国内 `https://trae-api-cn.mchost.guru/api/agent/v3/llm_utils_chat`，
  token 在 DSH_HOME/.trae-auth.cn.json（同样明文），需要 `x-device-id`

密钥只在进程内读取，**绝不打印明文、绝不落日志**。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# DSH_HOME：环境变量优先，再退回用户主目录（不硬编码开发机盘符；
# 安装到清洁机时 D:\AI agent cache\dsh 不存在，写死只会制造“本机能跑、别人全挂”）。
_DSH_HOMES = [
    Path(os.environ.get("DSH_HOME", "")) if os.environ.get("DSH_HOME") else None,
    Path.home() / ".dsh",
]
_DSH_HOMES = [p for p in _DSH_HOMES if p is not None and p.exists()]

WB_VAULT_REL = "workbuddy-vault"
WB_CN_BASE = "https://copilot.tencent.com"
WB_CHAT_PATH = "/v2/chat/completions"

# 实测可用模型 + 精确积分倍率（来自 .workbuddy-catalog.json 的 billing.credits）
# ★ 免费档优先：hy4free / hy3 都是 x0.00，应该默认用它们，别浪费朋友扫码换来的积分
WB_MODEL_CREDITS = {
    "hy4free": 0.00, "hy3": 0.00,
    "hy3-x": 0.05, "glm-5.3-flash": 0.08, "space-bunny": 0.08,
    "minimax-m3.1-flash": 0.08, "deepseek-v4.1-flash": 0.11,
    "mimo-v2.6-pro": 0.13, "minimax-m2.7": 0.19, "hy4std": 0.29,
    "step-5-preview": 0.33, "deepseek-v4-pro": 0.51, "glm-5.3": 0.69,
    "kimi-k2.8-preview": 0.77, "kimi-k3.1-pro": 0.97, "kimi-k3-1": 1.62,
}
WB_DEFAULT_MODEL = "deepseek-v4.1-flash"  # 扫码账号实测可用（x0.11）；hy4free 免费但这批账号的网关不提供

# 兼容旧引用
WB_MODELS = tuple(WB_MODEL_CREDITS)


def _vault_files() -> list[Path]:
    out: list[Path] = []
    for home in _DSH_HOMES:
        for region in ("cn", ""):
            d = home / WB_VAULT_REL / region if region else home / WB_VAULT_REL
            if not d.exists():
                continue
            # 优先 cn 目录，避免读到 global 或根目录旧副本
            out.extend(sorted(d.glob("*.json")))
    # 去重（junction 会让同一文件出现两次）
    seen: set[str] = set()
    uniq = []
    for p in out:
        try:
            key = str(p.resolve())
        except Exception:
            key = str(p)
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def available_accounts() -> list[dict]:
    """列出可用的 WorkBuddy 账号（只返回元信息，不含 token）。"""
    out = []
    for p in _vault_files():
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
            auth = d.get("auth", {})
            token = auth.get("accessToken", "")
            exp = auth.get("expiresAt", 0) / 1000 if auth.get("expiresAt", 0) > 1e12 else auth.get("expiresAt", 0)
            if not token:
                continue
            acc = d.get("account", {})
            out.append({
                "id": d.get("accountId", p.stem),
                "name": acc.get("nickname", ""),
                "domain": auth.get("domain", ""),
                "expires_at": exp,
                "token_len": len(token),
                "path": str(p),
            })
        except Exception:
            continue
    return out


def _pick_token() -> tuple[str, str]:
    """挑一个未过期的 token，返回 (token, account_id)。不打印明文。"""
    now = time.time()
    best: tuple[str, str] = ("", "")
    for p in _vault_files():
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
            auth = d.get("auth", {})
            token = auth.get("accessToken", "")
            if not token:
                continue
            exp = auth.get("expiresAt", 0)
            if exp > 1e12:
                exp /= 1000
            # 过期 5 分钟内的也先跳过（refresh 由 DSH app 负责）
            if exp and exp < now + 300:
                continue
            return token, d.get("accountId", p.stem)
        except Exception:
            continue
    return best


def _short_account(account_id: str) -> str:
    """账号 id 的短前缀（前 8 位）——可对外/落日志，绝不暴露完整 id 或 token。"""
    return str(account_id or "")[:8]


def _rotation_file() -> Path:
    """轮转状态文件：与 wb_cooldowns.json 同目录（data_path/web_ai/），不进 git。"""
    from lib.config import settings as cfg  # type: ignore

    p = cfg.data_path / "web_ai" / "wb_rotation.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load_rotation() -> dict:
    """读 {account_id: {"last_used": ts, "calls": n}}；坏文件/缺失 → {}。"""
    try:
        d = json.loads(_rotation_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _bump_rotation(account_id: str) -> None:
    """成功拿到回复后记一笔：last_used=now、calls+1。原子写（tmp→os.replace）；失败静默。"""
    try:
        p = _rotation_file()
        d = _load_rotation()
        rec = d.get(account_id) if isinstance(d.get(account_id), dict) else {}
        try:
            calls = int(rec.get("calls") or 0)
        except Exception:
            calls = 0
        d[account_id] = {"last_used": time.time(), "calls": calls + 1}
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass


def _order_candidates(candidates: list[tuple[str, str]], rotation: dict) -> list[tuple[str, str]]:
    """阶段AC：LRU 排序——最久没用过的排前面（从未用过 last_used=0 最前）；同 last_used 按 calls 少优先；
    再按 account id 升序保证确定性。只排未冷却的候选，冷却过滤已在候选构造时完成。"""
    def _key(item: tuple[str, str]):
        aid = item[1]
        rec = rotation.get(aid) if isinstance(rotation.get(aid), dict) else {}
        try:
            last = float(rec.get("last_used") or 0)
        except Exception:
            last = 0.0
        try:
            calls = int(rec.get("calls") or 0)
        except Exception:
            calls = 0
        return (last, calls, str(aid))

    return sorted(candidates, key=_key)


def workbuddy_chat(messages: list[dict], model: str = WB_DEFAULT_MODEL,
                   timeout: int = 120, max_tokens: int = 0) -> dict:
    """用 WorkBuddy 积分发一次对话。**多账号主动均衡轮转（LRU）**，遇限流自动切下一个。

    账号朋友们扫码得来，是稀缺资源：
    - 按轮转状态排序（`wb_rotation.json`：last_used 升序 → calls 少优先 → id 升序），
      每次用最久没用的账号，避免全部积分压在排序第一的账号上
    - 冷却中的账号跳过；遇到 429 / code 6004（频率限制）就把该账号标记冷却到重置时间，立即换下一个
    - 成功拿到回复才 `_bump_rotation`（失败/限流不 bump）；全部账号都限流才返回失败
    - 返回/错误里只带账号 id 的短前缀（前 8 位），绝不打印 token 或完整 id
    """
    t0 = time.time()
    base = os.environ.get("WORKBUDDY_CN_BASE", WB_CN_BASE).rstrip("/")

    body: dict = {"model": model, "messages": messages, "stream": True}
    if max_tokens:
        body["max_tokens"] = max_tokens
    body_json = json.dumps(body, ensure_ascii=False).encode("utf-8")

    cooldowns = _load_cooldowns()
    rotation = _load_rotation()
    now = time.time()
    candidates = []
    for p in _vault_files():
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
            auth = d.get("auth", {})
            token = auth.get("accessToken", "")
            if not token:
                continue
            exp = auth.get("expiresAt", 0)
            if exp > 1e12:
                exp /= 1000
            if exp and exp < now + 300:
                continue
            aid = d.get("accountId", p.stem)
            until = cooldowns.get(aid, 0)
            if until > now:
                continue  # 冷却中，跳过
            candidates.append((token, aid))
        except Exception:
            continue

    if not candidates:
        earliest = min(cooldowns.values()) if cooldowns else 0
        hint = f"；最早重置 {datetime.fromtimestamp(earliest).strftime('%Y-%m-%d %H:%M')}" if earliest > now else ""
        return {"ok": False, "error": "所有 WorkBuddy 账号都在限流冷却中" + hint,
                "latency": round(time.time() - t0, 2)}

    # 阶段AC：发请求前按 LRU 排 —— 最久没用的账号排第一
    candidates = _order_candidates(candidates, rotation)

    errors = []
    for token, aid in candidates:
        req = urllib.request.Request(
            base + WB_CHAT_PATH, data=body_json,
            headers={"Authorization": "Bearer " + token,
                     "Content-Type": "application/json",
                     "User-Agent": "WorkBuddy/1.0"},
            method="POST",
        )
        try:
            parts: list[str] = []
            reset_at = 0
            with urllib.request.urlopen(req, timeout=timeout) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except Exception:
                        continue
                    code = chunk.get("code")
                    if code not in (None, 0):
                        msg = str(chunk.get("msg", ""))[:120]
                        errors.append(f"{aid[:8]}: code {code} {msg}")
                        # 6004 = 频率限制；解析重置时间
                        if str(code) == "6004":
                            reset_at = _parse_reset_ts(msg)
                            _set_cooldown(aid, reset_at or (now + 3600))
                        break
                    for ch in chunk.get("choices") or []:
                        c = (ch.get("delta") or {}).get("content")
                        if c:
                            parts.append(c)
            text = "".join(parts)
            if text:
                # 成功才记轮转（失败/限流不 bump，限流走 _set_cooldown）
                _bump_rotation(aid)
                short_aid = _short_account(aid)
                # 2026-12-09 注：上游（腾讯 copilot）**不返回 usage**，所以 token 恒为 0。
                        # 这里显式标 usage_available=False，让上层日志能区分
                        # 「真的 0 token」和「provider 没给」（缺口 #18 的诚实边界）。
                return {"ok": True, "text": text, "prompt_tokens": 0,
                        "completion_tokens": 0, "cached_tokens": 0,
                        "usage_available": False,
                        "latency": round(time.time() - t0, 2),
                        "account": short_aid, "used_account": short_aid, "model": model,
                        "credit": WB_MODEL_CREDITS.get(model),
                        "tried_accounts": len(errors)}
            # 有错误但没切下一个的情况（已 break）继续下一个账号
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            errors.append(f"{aid[:8]}: HTTP {e.code} {detail[:80]}")
            if e.code == 429:
                _set_cooldown(aid, now + 3600)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{aid[:8]}: {type(e).__name__}: {str(e)[:80]}")

    return {"ok": False, "error": "全部账号尝试失败：" + " | ".join(errors[:5]),
            "latency": round(time.time() - t0, 2), "tried_accounts": len(errors)}


def _cooldown_file() -> Path:
    from lib.config import settings as cfg  # type: ignore

    p = cfg.data_path / "web_ai" / "wb_cooldowns.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load_cooldowns() -> dict:
    try:
        return json.loads(_cooldown_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _set_cooldown(account_id: str, until_ts: float) -> None:
    d = _load_cooldowns()
    d[account_id] = until_ts
    try:
        _cooldown_file().write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _parse_reset_ts(msg: str) -> int:
    """从 '将在 2026-12-02 17:57:25 UTC+8 重置' 解析时间戳。"""
    import re
    from datetime import datetime, timedelta, timezone

    m = re.search(r"(20\d\d-\d\d-\d\d\s+\d\d:\d\d:\d\d)", msg)
    if not m:
        return 0
    try:
        dt = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        return int((dt.replace(tzinfo=timezone(timedelta(hours=8)))).timestamp())
    except Exception:
        return 0


if __name__ == "__main__":
    print("=== WorkBuddy 订阅通道 ===")
    accts = available_accounts()
    print(f"可用账号 {len(accts)} 个:")
    for a in accts:
        print(f"  {a['name']} id={a['id'][:12]}... domain={a['domain']} token_len={a['token_len']}")
    if "--probe" in sys.argv:
        r = workbuddy_chat([{"role": "user", "content": "只回复两个字：收到"}], max_tokens=32)
        print("探针:", {k: v for k, v in r.items() if k != "text"})
        print("输出:", r.get("text", "")[:100])
