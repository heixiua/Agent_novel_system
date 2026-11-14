# -*- coding: utf-8 -*-
"""model_config_api.py — 模型/降级链配置的读写接口（给插件 UI 用，2026-11-10）

安全边界（重要）：
  - 真相配置文件是 codex_api_config.yaml（含明文密钥、gitignored）。
  - 本模块**绝不要把 api_providers 的 key/base_url/密钥回传给前端**，
    只回 provider 的「代号 + 显示名」列表；写回时只改 agent_api_chains，
    不碰 api_providers（密钥一字不动）。

降级链机制（已存在于 codex_api_call.py，本模块不改它）：
  call_llm_with_fallback() 按 agent_api_chains[agent].chain 顺序遍历 provider，
  每个失败（429/503/timeout/连接错误/安全拒绝）自动降级到下一个，
  每个 provider 内部还有 max_retries_per_provider 次重试。
  **chain 是 list，个数不限** —— UI 里增删多少个都行。

新增：读取时自动为「代码里新增但配置里还没有」的 agent 补默认链
（复制 setting_auditor 的链），避免 get_agent_chain 抛「未知Agent」崩溃。
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

import yaml

TOOL_DIR = Path(__file__).resolve().parent
CONFIG = TOOL_DIR.parent / "codex_api_config.yaml"

# DSH 原生模型配置（与 dsh-llm-fallbacks 同源）
DSH_PROFILE = Path(os.environ.get(
    "DSH_NOVEL_PROFILE",
    str(Path.home() / ".dsh" / "profiles" / "desktop")))
DSH_PATCH = DSH_PROFILE / "cordis.patch.yml"
DSH_HOME = Path(os.environ.get("DSH_HOME", str(Path.home() / ".dsh")))
WB_CATALOG = DSH_HOME / ".workbuddy-catalog.json"

# 代码里所有 --agent 白名单别名（与 codex_api_call.py 保持一致）
KNOWN_AGENTS = [
    ("creator", "世界构建·写三版总纲"),
    ("critic", "设定评审·给总纲打分"),
    ("worldbuilder", "世界观生成·上游"),
    ("setting_auditor", "设定审计·规则回填(兼容旧名)"),
    ("router", "路由规划·卷纲/章细纲"),
    ("writer", "正文执笔"),
    ("polisher", "文笔润色"),
    ("auditor", "章节审计·追踪抽取"),
]
AGENT_LABELS = dict(KNOWN_AGENTS)


def _load() -> dict:
    if not CONFIG.exists():
        raise RuntimeError(f"配置文件不存在: {CONFIG}")
    with CONFIG.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _save(cfg: dict) -> None:
    # 原子写。写前留一份备份（含密钥的配置，误写要能回滚）；
    # 写后校验：provider 数量与所有 key 字段都还在，密钥一个都不能丢。
    backup = CONFIG.with_suffix(".yaml.bak")
    if CONFIG.exists():
        backup.write_text(CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = CONFIG.with_suffix(".yaml.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    # 校验：重新读回，比对 api_providers 的 key 集合（不比对值，避免把密钥打进日志）
    with tmp.open("r", encoding="utf-8") as f:
        check = yaml.safe_load(f) or {}
    old_keys = set((cfg.get("api_providers", {}) or {}).keys())
    new_keys = set((check.get("api_providers", {}) or {}).keys())
    if old_keys != new_keys:
        raise RuntimeError("写回后 provider 集合不一致，拒绝替换（原文件未动）")
    tmp.replace(CONFIG)


def _default_chain(cfg: dict) -> list:
    """给缺失 agent 用的默认链：优先复用 setting_auditor 的，其次所有 provider。"""
    chains = cfg.get("agent_api_chains", {}) or {}
    src = chains.get("setting_auditor", {}).get("chain") if isinstance(chains.get("setting_auditor"), dict) else None
    if src:
        return list(src)
    return list((cfg.get("api_providers", {}) or {}).keys())


def read_dsh_catalog() -> dict:
    """读「可用的模型选项」，按**账号(provider key)** 分组列出该平台全部模型。

    2026-11-10 修正（用户指出两个真问题）：
      1. 以前按 baseURL+model 交集映射，导致 3 个同名 Agnes 账号无法区分；
      2. 以前只列我们 yaml 里已配 model 的那几个，AMD 只出来 4 个——
         但同一个平台密钥能调它支持的**全部**模型（DSH 配置里 AMD 有 8 个）。

    新模型（正确抽象）：
      真正的"账号"= codex_api_config.yaml 里的 provider key（含独立密钥）；
      每个账号下可选的模型 = DSH 原生配置里**同 baseURL 平台**声明的全部模型。
      chain 项写成 "providerKey||modelId"，于是同一账号能换任意模型、账号也能区分。

    数据源：profile/cordis.patch.yml 的 llm-pi-ai.providers（平台 → 模型清单）
            + .workbuddy-catalog.json（WorkBuddy 账号模型）
    安全：只回 id/name，绝不回传 apiKey/baseURL。
    """
    # 1) DSH：平台(baseURL) → [(modelId, modelName)]
    platform_models = {}
    try:
        patch = yaml.safe_load(DSH_PATCH.read_text(encoding="utf-8")) or []
        for row in patch:
            if not isinstance(row, dict) or row.get("id") != "llm-pi-ai":
                continue
            for pid, pv in ((row.get("config") or {}).get("providers") or {}).items():
                if not isinstance(pv, dict):
                    continue
                base = str(pv.get("baseURL") or "").lower().rstrip("/")
                if not base:
                    continue
                bucket = platform_models.setdefault(base, [])
                for m in (pv.get("models") or []):
                    if not isinstance(m, dict) or not m.get("id"):
                        continue
                    mid = str(m["id"])
                    # 排除图片/视频/嵌入等非对话模型
                    if any(k in mid.lower() for k in ("image", "video", "diffusion", "tts", "embed")):
                        continue
                    if not any(x[0] == mid for x in bucket):
                        bucket.append((mid, str(m.get("name") or mid)))
            break
    except Exception:
        pass

    # 2) WorkBuddy 账号模型（单独一组，没有 baseURL 匹配）
    wb_models = []
    try:
        wb = json.loads(WB_CATALOG.read_text(encoding="utf-8"))
        for entry in (wb.get("entries") or {}).values():
            for m in (entry.get("models") or []):
                if m.get("id") and not any(x[0] == m["id"] for x in wb_models):
                    wb_models.append((m["id"], str(m.get("name") or m["id"])))
    except Exception:
        pass

    # 3) 用我们的 provider key 当「账号」：每个 key 下方列同平台全部模型
    cfg = _load()
    # 平台显示名：从 DSH 配置的 displayName 取（同 baseURL 的多个账号共用一个平台名）
    platform_name = {}
    try:
        patch = yaml.safe_load(DSH_PATCH.read_text(encoding="utf-8")) or []
        for row in patch:
            if isinstance(row, dict) and row.get("id") == "llm-pi-ai":
                for _pid, pv in ((row.get("config") or {}).get("providers") or {}).items():
                    if isinstance(pv, dict) and pv.get("baseURL"):
                        b = str(pv["baseURL"]).lower().rstrip("/")
                        platform_name.setdefault(b, str(pv.get("displayName") or _pid))
                break
    except Exception:
        pass

    groups = []
    for key, v in (cfg.get("api_providers", {}) or {}).items():
        if not isinstance(v, dict):
            continue
        base = str(v.get("base_url") or "").lower().rstrip("/")
        models = platform_models.get(base) or []
        if not models:
            # 平台没在 DSH 配置里声明模型，退回它自己配的那一个（保证不空）
            own = str(v.get("model") or "")
            models = [(own, own)] if own else []
        plat = platform_name.get(base) or str(v.get("name") or key)
        groups.append({
            "id": key,
            # 显示名 = 平台名 · 账号 key：同名账号（Agnes 主号/2号/备用号）也能区分
            "name": f"{plat} · {key}",
            "models": [{"id": mid, "name": mname, "targetKey": key} for mid, mname in models],
        })

    # WorkBuddy 若本机有可用密钥（yaml 里存在 workbuddy 之类 key）才列出
    if wb_models:
        wb_key = next((k for k, v in (cfg.get("api_providers", {}) or {}).items()
                       if isinstance(v, dict) and "workbuddy" in str(v.get("base_url", "")).lower()), None)
        if wb_key:
            groups.append({"id": wb_key, "name": f"WorkBuddy（{wb_key}）",
                           "models": [{"id": m, "name": n, "targetKey": wb_key}
                                      for m, n in wb_models]})

    return {"ok": True, "groups": groups,
            "source": "DSH 原生模型配置（cordis.patch.yml + workbuddy catalog）",
            "note": "每组=一个账号(provider key，含独立密钥)；组内模型=该平台支持的全部模型。"
                    "chain 项写 providerKey||modelId。"}


def read_config() -> dict:
    """返回给 UI 的安全视图（无密钥）。顺带补齐缺失 agent 的链并落盘。"""
    cfg = _load()
    providers = cfg.get("api_providers", {}) or {}
    chains = cfg.get("agent_api_chains", {}) or {}

    # 补齐缺失 agent（修 critic / worldbuilder 未配置导致 get_agent_chain 崩溃）
    changed = False
    for key, _label in KNOWN_AGENTS:
        if key not in chains or not isinstance(chains[key], dict):
            chains[key] = {"name": AGENT_LABELS[key], "chain": _default_chain(cfg)}
            changed = True
        elif not chains[key].get("chain"):
            chains[key]["chain"] = _default_chain(cfg)
            changed = True
    if changed:
        cfg["agent_api_chains"] = chains
        _save(cfg)

    # provider 安全视图：只给代号(id) + 显示名。字段名刻意不叫 key ——
    # 原配置里 api_providers[key] 的「key」是**密钥**，用 id 避免前端把代号误当密钥、
    # 也避免任何未来扩展不小心把密钥带出来。base_url/model/密钥一律不回传。
    plist = [{"id": k, "name": (v.get("name") or k) if isinstance(v, dict) else k}
             for k, v in providers.items()]
    # 迁移（2026-11-10 第二次）：把 yaml provider key 形式的链项换成 .env 供应商形式，
    # 这样下拉能对上、账号也能按中文名区分。映射规则：baseURL → 对应 .env 变量；
    # 同平台多账号（agnes）优先按 key 值精确匹配到具体账号。
    providers_cfg = {k: v for k, v in (cfg.get("api_providers", {}) or {}).items()
                     if isinstance(v, dict)}
    try:
        import provider_catalog as _pc
        _env = _pc._read_env()
        _plat = _pc._read_platform_models()
        _base2env = {}
        for _en, _disp, _pid in _pc.ENV_PROVIDER_MAP:
            _kv = _env.get(_en)
            if not _kv:
                continue
            _info = _plat.get(_pid)
            if not _info:
                continue
            _base2env.setdefault((_info[1], _kv), _en)   # (baseURL, 密钥) → env 变量
    except Exception:
        _base2env = {}

    def _migrate(item: str) -> str:
        s = str(item)
        if s.startswith("env:"):
            return s
        key_part, sep, model_part = s.partition("||")
        info = providers_cfg.get(key_part) or {}
        base = str(info.get("base_url") or "").lower().rstrip("/")
        secret = str(info.get("key") or "")
        envname = _base2env.get((base, secret))
        if not envname:
            # 找不到对应 .env 账号：原样保留（老 key 仍可跑，只是下拉里不出现）
            own = str(info.get("model") or "")
            return f"{key_part}||{model_part or own}" if (model_part or own) else s
        model = model_part or str(info.get("model") or "")
        return f"env:{envname}||{model}" if model else f"env:{envname}"

    migrated = False
    for key, ch in chains.items():
        if not isinstance(ch, dict):
            continue
        old = ch.get("chain") or []
        new = [_migrate(x) for x in old]
        if new != old:
            ch["chain"] = new
            migrated = True
    if migrated:
        cfg["agent_api_chains"] = chains
        _save(cfg)

    agent_list = []
    for key, label in KNOWN_AGENTS:
        ch = chains.get(key, {})
        agent_list.append({
            "key": key,
            "label": label,
            "name": ch.get("name", label),
            "chain": list(ch.get("chain", [])),
        })
    # 附带供应商目录（前端下拉用它）：供应商 = .env 平台密钥（中文账号名），
    # 每个供应商下是该平台全部模型（来自 DSH 原生配置）。绝不含密钥值。
    try:
        import provider_catalog
        catalog = provider_catalog.read_dsh_catalog()
    except Exception as e:
        catalog = {"ok": False, "groups": [], "error": str(e)}
    return {"ok": True, "providers": plist, "agents": agent_list,
            "dshCatalog": catalog, "configPath": str(CONFIG),
            "note": "chain 按顺序降级、个数不限；密钥不回传前端；供应商来自 .env，模型来自 DSH 配置"}


def write_chains(updates: dict) -> dict:
    """只更新各 agent 的 chain（list）。

    updates: {"writer": ["agnes3","glm_flash",...], "creator": [...], ...}
    - 校验：每个 chain 必须是 list、元素必须是已存在的 provider key（或空串忽略）
    - 不限制个数、不限制顺序
    - 不动 api_providers / 密钥 / temperature / 其他字段
    """
    cfg = _load()
    providers = cfg.get("api_providers", {}) or {}
    chains = cfg.get("agent_api_chains", {}) or {}
    valid = set(providers.keys())
    errors = []
    for key, chain in (updates or {}).items():
        if key not in AGENT_LABELS:
            errors.append(f"未知 agent: {key}")
            continue
        if not isinstance(chain, list):
            errors.append(f"{key}: chain 必须是列表")
            continue
        clean = []
        for p in chain:
            p = str(p).strip()
            if not p:
                continue
            # 支持 "env:VAR||modelId"（.env 供应商）与 "providerKey||modelId"（yaml 老式）
            pkey = p.split("||", 1)[0].strip()
            try:
                import provider_catalog
                valid_env = {e for e, _d, _p in provider_catalog.ENV_PROVIDER_MAP}
            except Exception:
                valid_env = set()
            # 容错：裸环境变量名（如 "AGNES_API_KEY"）也认，自动补 env: 前缀。
            # 曾因 groups.id 不带前缀导致保存全失败，这里兜住历史数据与手填。
            if pkey in valid_env and not pkey.startswith("env:"):
                p = f"env:{pkey}||{p.split('||', 1)[1]}" if "||" in p else f"env:{pkey}"
                pkey = f"env:{pkey}"
            if pkey.startswith("env:"):
                env_name = pkey[4:]
                if env_name not in valid_env:
                    errors.append(f"{key}: 未知 .env 供应商「{env_name}」")
                    continue
            elif pkey not in valid:
                errors.append(f"{key}: 未知 provider「{pkey}」")
                continue
            clean.append(p)
        if key not in chains or not isinstance(chains[key], dict):
            chains[key] = {"name": AGENT_LABELS[key], "chain": clean}
        else:
            chains[key]["chain"] = clean
    if errors:
        return {"ok": False, "error": "；".join(errors)}
    cfg["agent_api_chains"] = chains
    _save(cfg)
    # 返回完整配置（含 dshCatalog），前端保存后可直接用它刷新，不必再请求一次
    try:
        full = read_config()
    except Exception:
        full = {}
    return {"ok": True,
            "saved": {k: len(v) for k, v in updates.items() if k in AGENT_LABELS},
            "agents": full.get("agents", []),
            "dshCatalog": full.get("dshCatalog"),
            "providers": full.get("providers", [])}


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    ap = argparse.ArgumentParser(description="模型降级链配置读写")
    ap.add_argument("action", choices=["read", "write", "read-dsh-catalog"])
    ap.add_argument("--data", default="", help="write 时的 JSON 字符串")
    args = ap.parse_args()
    if args.action == "read":
        print(json.dumps(read_config(), ensure_ascii=False))
    elif args.action == "read-dsh-catalog":
        print(json.dumps(read_dsh_catalog(), ensure_ascii=False))
    else:
        try:
            payload = json.loads(args.data or "{}")
        except json.JSONDecodeError as e:
            print(json.dumps({"ok": False, "error": f"JSON 解析失败: {e}"}, ensure_ascii=False))
            sys.exit(1)
        r = write_chains(payload)
        print(json.dumps(r, ensure_ascii=False))
        sys.exit(0 if r.get("ok") else 1)
