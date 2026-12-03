# -*- coding: utf-8 -*-
"""model_pool.py —— 统一多模型池（2026-11-27 新增）

## 为什么
此前系统只会调 agnes 一个 provider。实测发现本机还有：
- **AMD**（developer.amd.com.cn）：13 个模型，DeepSeek-V4.1-Flash / GLM-5.3-Flash /
  Qwen3.8-27B / Hy4-flash 全部可用
- **火山方舟**（ark.cn-beijing.volces.com）：48 个模型，deepseek-v4-1-flash（1.7s 最快）、
  glm-5-3-flash、doubao-seed-2-1-pro（限速）、kimi-k3-1-pro（temperature 必须=1）
- agnes（原主力）

**多 provider 的价值不只在"备用"**，更在：
1. **按任务选模型**：写正文要语感（DeepSeek），对话要快（glm-flash），
   审稿要稳（Qwen/GLM）。马良的 `writerModel` 和 `agentV2.model` 就是分开的。
2. **按角色分配**：写手 / 评审 / 档案员 / 考据员 可以用不同模型，
   避免"同一个模型自我评审"的盲区。
3. **绕开限速**：某个 provider 429 时自动切下一个。

## 已知坑（实测记录，别重踩）
- `kimi-k3-1-pro-261024`：**temperature 只允许 1**，传别的值报 400
- `doubao-seed-2-1-pro-260915`：账号级 SetLimitExceeded（429）
- 火山方舟模型名必须带日期后缀（`deepseek-v4-1-flash-261017`，不是 `deepseek-v4-1-flash`）
- AMD 的 base 是 `https://developer.amd.com.cn/radeon/api/v1`

## 用法
    from model_pool import chat, pick
    r = chat("写一段话", role="writer")        # 按角色选模型
    r = chat("这段有什么问题", role="critic")
    print(pick("writer"))
"""
from __future__ import annotations
import json, os, pathlib, sys, time, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ENG = ROOT / "novel_engine_local" / "01_引擎"
sys.path.insert(0, str(ENG))


def _env() -> dict:
    try:
        import api_client as ac
        return ac.load_env()
    except Exception:
        return dict(os.environ)


ENV = _env()

# provider 定义：(name, base_url, key_env, note)
PROVIDERS = {
    "amd": ("https://developer.amd.com.cn/radeon/api/v1", "AMD_API_KEY"),
    "ark1": ("https://ark.cn-beijing.volces.com/api/v3", "VOLCENGINE_ARK_API_KEY"),
    "ark2": ("https://ark.cn-beijing.volces.com/api/v3", "VOLCENGINE_ARK_API_KEY2"),
    "agnes": ("https://apihub.agnes-ai.com/v1", "AGNES_API_KEY"),
    "agnes2": ("https://apihub.agnes-ai.com/v1", "AGNES_API_KEY2"),
    "agnes3": ("https://apihub.agnes-ai.com/v1", "AGNES_API_KEY3"),
    "agnes4": ("https://apihub.agnes-ai.com/v1", "AGNES_API_KEY4"),
}

# 模型清单：provider/model → 特性
MODELS = {
    # AMD（实测可用）
    "amd/DeepSeek-V4.1-Flash": {"speed": "slow", "quality": "high", "note": "实测 19.8s，语感好"},
    "amd/GLM-5.3-Flash":       {"speed": "fast", "quality": "mid",  "note": "4.4s"},
    "amd/Qwen3.8-27B":         {"speed": "fast", "quality": "mid",  "note": "4.2s，答条理清楚"},
    "amd/Hy4-flash":           {"speed": "fast", "quality": "mid",  "note": "5.4s"},
    # 火山方舟（实测可用）
    "ark1/deepseek-v4-1-flash-261017": {"speed": "fastest", "quality": "high", "note": "1.7s，最快"},
    "ark1/glm-5-3-flash-260828":       {"speed": "fast",    "quality": "mid",  "note": "2.5s"},
    # agnes（原主力）
    "agnes/agnes-3.0-flash":   {"speed": "fast", "quality": "mid", "note": "原主力"},
}

# 按角色的模型优先级（照马良 writerModel / agentModel 分离的思路）
ROLE_MODEL = {
    # 写正文：要语感、要稳 —— 用 DeepSeek
    "writer":  ["ark1/deepseek-v4-1-flash-261017", "amd/DeepSeek-V4.1-Flash",
                "agnes/agnes-3.0-flash"],
    # 审稿/挑刺：换一个模型，避免自评盲区
    "critic":  ["amd/Qwen3.8-27B", "ark1/glm-5-3-flash-260828",
                "amd/GLM-5.3-Flash"],
    # 档案员/结构化：要听话、要快
    "archivist": ["ark1/glm-5-3-flash-260828", "amd/GLM-5.3-Flash",
                  "agnes/agnes-3.0-flash"],
    # 考据：要准，慢一点无妨
    "researcher": ["amd/DeepSeek-V4.1-Flash", "ark1/deepseek-v4-1-flash-261017"],
    # 通用对话
    "chat": ["amd/GLM-5.3-Flash", "ark1/glm-5-3-flash-260828", "agnes/agnes-3.0-flash"],
    "default": ["ark1/deepseek-v4-1-flash-261017", "amd/GLM-5.3-Flash",
                "agnes/agnes-3.0-flash"],
}


def pick(role: str = "default", skip: list[str] | None = None) -> str:
    """按角色挑一个模型标识 'provider/model'。"""
    skip = skip or []
    for m in ROLE_MODEL.get(role, ROLE_MODEL["default"]):
        if m in skip:
            continue
        prov = m.split("/", 1)[0]
        base, kenv = PROVIDERS.get(prov, (None, None))
        if not base or not ENV.get(kenv):
            continue
        return m
    return "agnes/agnes-3.0-flash"


def _split(mid: str):
    prov, model = mid.split("/", 1)
    base, kenv = PROVIDERS[prov]
    return base, ENV.get(kenv, ""), model


def chat(prompt: str, role: str = "default", system: str = "",
         temperature: float = 0.75, max_tokens: int = 2000,
         timeout: int = 120, retries: int = 1) -> dict:
    """按角色选模型调用；失败自动换下一个 provider。
    推理模型（deepseek-v4-1-flash）若 token 被 reasoning 吃光，自动加倍重试。"""
    tried = []
    while True:
        mid = pick(role, tried)
        if mid in tried:
            return {"ok": False, "error": f"全部模型失败：{tried}", "via": None}
        base, key, model = _split(mid)
        msgs = ([{"role": "system", "content": system}] if system else [])
        msgs.append({"role": "user", "content": prompt})
        # kimi 系列 temperature 必须 1（实测坑）
        temp = 1 if "kimi" in model else temperature

        # 推理模型需要更多 token 预算（reasoning 会吃掉一大截）
        budget = max_tokens * 3 if "deepseek-v4" in model else max_tokens
        body = json.dumps({"model": model, "messages": msgs,
                           "max_tokens": budget, "temperature": temp}).encode()
        req = urllib.request.Request(
            base.rstrip("/") + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key}"})
        t0 = time.time()
        try:
            r = urllib.request.urlopen(req, timeout=timeout)
            d = json.loads(r.read())
            ch = d.get("choices", [{}])[0]
            msg = ch.get("message", {})
            txt = (msg.get("content") or "").strip()
            reasoning = msg.get("reasoning_content", "") or ""
            usage = d.get("usage", {})
            rtk = usage.get("completion_tokens_details", {}).get("reasoning_tokens")
            truncated = (ch.get("finish_reason") == "length" and not txt and bool(reasoning))
            if truncated and budget < 12000:
                # 推理吃光了，加倍再试一次同一个模型
                budget *= 2
                body = json.dumps({"model": model, "messages": msgs,
                                   "max_tokens": budget, "temperature": temp}).encode()
                req = urllib.request.Request(
                    base.rstrip("/") + "/chat/completions", data=body,
                    headers={"Content-Type": "application/json",
                             "Authorization": f"Bearer {key}"})
                r = urllib.request.urlopen(req, timeout=timeout)
                d = json.loads(r.read())
                ch = d.get("choices", [{}])[0]
                msg = ch.get("message", {})
                txt = (msg.get("content") or "").strip()
                truncated = (ch.get("finish_reason") == "length" and not txt)
            if not txt:
                tried.append(mid)
                continue
            return {"ok": True, "text": txt, "via": mid,
                    "latency": round(time.time() - t0, 1),
                    "usage": d.get("usage", {}),
                    "reasoning_tokens": rtk}
        except urllib.error.HTTPError as e:
            err = e.read()[:200].decode("utf-8", "replace")
            tried.append(mid)
            continue
        except Exception as e:
            tried.append(mid)
            continue


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--role", default="default")
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()

    if a.list:
        print("=== 模型池 ===")
        for mid, meta in MODELS.items():
            prov = mid.split("/")[0]
            base, kenv = PROVIDERS[prov]
            has = "有key" if ENV.get(kenv) else "无key"
            print(f"  {mid:<42} {meta['speed']:<8}{meta['quality']:<6}{has}  {meta['note']}")
        print("\n=== 角色分配 ===")
        for role, ms in ROLE_MODEL.items():
            print(f"  {role:<12} → {ms[0]}（备用 {len(ms)-1}）")
        return

    if a.probe:
        print("=== 实测每个模型 ===")
        for mid in MODELS:
            base, key, model = _split(mid)
            r = chat("用一句话说什么是好文章", role="default", max_tokens=50, timeout=40)
            # 强制用指定模型
            body = json.dumps({"model": model, "messages": [{"role": "user", "content": "说一个字：好"}],
                               "max_tokens": 10,
                               "temperature": 1 if "kimi" in model else 0.7}).encode()
            req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body,
                                         headers={"Content-Type": "application/json",
                                                  "Authorization": f"Bearer {key}"})
            t0 = time.time()
            try:
                urllib.request.urlopen(req, timeout=40).read()
                print(f"  ✓ {mid:<42} {time.time()-t0:.1f}s")
            except urllib.error.HTTPError as e:
                print(f"  ✗ {mid:<42} HTTP {e.code} {e.read()[:60].decode('utf-8','replace')}")
            except Exception as e:
                print(f"  ✗ {mid:<42} {str(e)[:50]}")
        return

    mid = pick(a.role)
    print(f"角色 {a.role} → {mid}")
    r = chat("用一句话说：什么是好文章？", role=a.role, max_tokens=80)
    print(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
