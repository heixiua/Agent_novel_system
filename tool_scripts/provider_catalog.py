# -*- coding: utf-8 -*-
"""生成供应商目录：以 .env 的真实平台密钥为准，模型清单来自 DSH 原生配置。

2026-11-10 第二次修正（用户四条反馈）：
  1. 账号显示要用中文尾缀（主号 / 2号 / 备用企业号），不要 agnes1/2/3；
  2. 供应商 + 模型名拼接是多此一举 —— 供应商就一个名字，模型另选；
  3. AMD 只有 4 个模型 → 因我把同一个 AMD_API_KEY 拆成 4 个 key，去重后 1 个供应商、8 个模型；
  4. 会话界面能选英伟达到这里没有 → 因 NVIDIA_API_KEY 在 .env 里存在，我之前只看我们
     yaml 有没有，漏了它。现在以 .env 为账号来源。

数据源：
  - 账号（供应商 + 密钥）：C:/Users/<u>/.dsh/.env 里的 *_API_KEY 变量
  - 模型清单：profile/cordis.patch.yml 的 llm-pi-ai.providers（按 baseURL 对应）
只回传供应商显示名与模型名，**绝不回传任何密钥值**。
"""
import json
import os
import re
from pathlib import Path

import yaml

DSH_HOME = Path(os.environ.get("DSH_HOME", str(Path.home() / ".dsh")))
ENV_FILE = DSH_HOME / ".env"
DSH_PROFILE = Path(os.environ.get("DSH_NOVEL_PROFILE", r"D:\AI agent cache\dsh\profiles\desktop"))
DSH_PATCH = DSH_PROFILE / "cordis.patch.yml"

# .env 变量 → (供应商显示名, 平台标识, DSH 里对应的 baseURL)
# 只列对话用途的平台；图片/视频/OCR 类密钥不算降级链候选。
ENV_PROVIDER_MAP = [
    ("AGNES_API_KEY",        "Agnes 主号",        "agnes"),
    ("AGNES_API_KEY2",       "Agnes 2号",         "agnes"),
    ("AGNES_BACKUP_API_KEY", "Agnes 备用企业号",   "agnes"),
    ("ZHIPUAI_API_KEY",      "智谱 GLM",          "zhipu"),
    ("NVIDIA_API_KEY",       "英伟达 NIM",        "nvidia"),
    ("SILICONFLOW_API_KEY",  "硅基流动",          "siliconflow"),
    ("AMD_API_KEY",          "AMD",              "amd"),
    ("LLM_PI_AI_API_KEY",    "Agnes【炜】",       "llm-pi-ai"),
    ("WORKBUDDY_API_KEY",    "WorkBuddy",        "workbuddy"),
]


def _read_env() -> dict:
    out = {}
    if not ENV_FILE.exists():
        return out
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
        if not m:
            continue
        v = m.group(2).strip()
        if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
            v = v[1:-1]
        out[m.group(1)] = v
    return out


def _read_platform_models() -> dict:
    """DSH 配置：平台标识/provider id → (显示名, baseURL, [(modelId, modelName)])"""
    result = {}
    try:
        patch = yaml.safe_load(DSH_PATCH.read_text(encoding="utf-8")) or []
        for row in patch:
            if not isinstance(row, dict) or row.get("id") != "llm-pi-ai":
                continue
            for pid, pv in ((row.get("config") or {}).get("providers") or {}).items():
                if not isinstance(pv, dict):
                    continue
                models = []
                for m in (pv.get("models") or []):
                    if not isinstance(m, dict) or not m.get("id"):
                        continue
                    mid = str(m["id"])
                    if any(k in mid.lower() for k in ("image", "video", "diffusion", "tts", "embed")):
                        continue
                    models.append((mid, str(m.get("name") or mid)))
                result[pid] = (str(pv.get("displayName") or pid),
                               str(pv.get("baseURL") or "").lower().rstrip("/"),
                               models)
            break
    except Exception:
        pass
    # 按 baseURL 建反查：同一平台的多个 provider id 共享模型清单
    by_base = {}
    for pid, (_name, base, models) in result.items():
        if base and models and base not in by_base:
            by_base[base] = (pid, models)
    result["__by_base__"] = by_base
    return result


def read_dsh_catalog() -> dict:
    """返回供应商目录：一个供应商一行，行内是该平台全部模型。"""
    env = _read_env()
    plat = _read_platform_models()
    by_base = plat.pop("__by_base__", {})

    groups = []
    # 去重键 = 实际密钥值：同一把密钥配了多个入口（如 AMD 的 4 个 yaml key 都是
    # 同一个 AMD_API_KEY）只算一个供应商；不同密钥（Agnes 主号/2号/备用号）各自保留。
    seen_secrets = set()
    for env_name, display, pid in ENV_PROVIDER_MAP:
        key_val = env.get(env_name)
        if not key_val:
            continue
        info = plat.get(pid)
        if not info:
            continue
        _pname, base, models = info
        if not models:
            continue
        if key_val in seen_secrets:
            continue
        seen_secrets.add(key_val)
        groups.append({
            # id 必须带 env: 前缀 —— 前端会用它拼 chain 项（"id||modelId"），
            # 后端 codex_api_call 靠这个前缀识别「从 .env 取密钥」。
            # 曾经 id 只有裸变量名，导致保存时报「未知 provider AGNES_API_KEY」。
            "id": f"env:{env_name}",
            "name": display,              # 中文显示名（主号/2号/备用企业号…）
            "envKey": env_name,
            "baseURL": base,              # 供 codex_api_call 调 API（不回传前端）
            "models": [{"id": mid, "name": mname} for mid, mname in models],
        })

    # 不再追加「DSH 有但 .env 没密钥」的平台：用户要的是当前能真正调用的供应商。
    # （曾列出 configured=False 的重复平台，纯噪音 —— 平台名与上面已配的完全相同。）
    return {
        "ok": True,
        "groups": groups,
        "source": ".env 平台密钥（账号）+ DSH 原生模型配置（模型清单）",
        "note": "一个供应商一行；组内是该平台全部模型。密钥值不回传。",
    }


def resolve_api(base_or_id: str, env_getter=None) -> tuple:
    """把供应商 id（如 AGNES_API_KEY2）解析成 (baseURL, apiKey)。

    给 codex_api_call 用：chain 项写成 "env:AGNES_API_KEY2||模型名"，
    密钥从 .env 读，不再依赖 codex_api_config.yaml 里写死的 key。
    """
    if env_getter is None:
        env = _read_env()
        env_getter = env.get
    pid = base_or_id[len("env:"):] if base_or_id.startswith("env:") else base_or_id
    env = _read_env()
    key_val = env.get(pid) or env_getter(pid)
    if not key_val:
        return None, None
    # 找 pid 对应的平台 baseURL
    for env_name, _display, plat_id in ENV_PROVIDER_MAP:
        if env_name != pid:
            continue
        info = _read_platform_models().get(plat_id)
        if info:
            return info[1], key_val      # (baseURL, apiKey)
    return None, key_val


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(read_dsh_catalog(), ensure_ascii=False, indent=1))
