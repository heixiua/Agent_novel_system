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
    r"D:\AI agent cache\dsh\profiles\desktop"))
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
    """读 DSH 原生已配置的模型目录（学 dsh-llm-fallbacks）。

    数据源（都是 DSH 宿主自己的配置，不是我们写死的）：
      - profile/cordis.patch.yml 的 llm-pi-ai.config.providers（模型设置页配的厂商）
      - .workbuddy-catalog.json（WorkBuddy 账号的可用模型）
    只回 provider/model 的 id + 显示名，**绝不回传 apiKey/baseURL/密钥**。

    再和 codex_api_config.yaml 的 provider key 做交集：
      - base_url 相同 + model 相同 → targetKey（我们降级链里的 key）
      - 同 baseURL+model 有多个 key（如 agnes1/2/3 三个账号）→ targetKeys 列表
      - 没有对应密钥 → usable=False（灰显，但选项仍在，像参考图的「未配置」）
    """
    groups = []
    try:
        patch = yaml.safe_load(DSH_PATCH.read_text(encoding="utf-8")) or []
        for row in patch:
            if not isinstance(row, dict) or row.get("id") != "llm-pi-ai":
                continue
            provs = ((row.get("config") or {}).get("providers") or {})
            for pid, pv in provs.items():
                if not isinstance(pv, dict):
                    continue
                models = []
                for m in (pv.get("models") or []):
                    if not isinstance(m, dict) or not m.get("id"):
                        continue
                    mid = str(m["id"])
                    # 排除图片/视频/嵌入等非对话模型
                    if any(k in mid.lower() for k in ("image", "video", "diffusion", "vision", "tts", "embed")):
                        continue
                    models.append({"id": mid, "name": str(m.get("name") or mid)})
                if models:
                    groups.append({"id": pid, "name": str(pv.get("displayName") or pid),
                                   "baseURL": str(pv.get("baseURL") or ""), "models": models})
            break
    except Exception:
        pass

    # WorkBuddy 账号模型
    try:
        wb = json.loads(WB_CATALOG.read_text(encoding="utf-8"))
        wm = []
        for entry in (wb.get("entries") or {}).values():
            for m in (entry.get("models") or []):
                if m.get("id") and not any(x["id"] == m["id"] for x in wm):
                    wm.append({"id": m["id"], "name": m.get("name") or m["id"]})
        if wm:
            groups.append({"id": "workbuddy", "name": "WorkBuddy", "baseURL": "", "models": wm})
    except Exception:
        pass

    # 交集映射：我们的 provider key（只看 name/base_url/model，绝不外泄 key 值）
    cfg = _load()
    targets = []
    for k, v in (cfg.get("api_providers", {}) or {}).items():
        if isinstance(v, dict):
            targets.append({"key": k, "base": str(v.get("base_url") or ""),
                            "model": str(v.get("model") or "")})

    def norm(s):
        return str(s or "").lower().rstrip("/")

    def nmodel(s):
        return str(s or "").lower().split("/")[-1]

    for g in groups:
        for m in g["models"]:
            hits = [t["key"] for t in targets
                    if t["base"] and norm(t["base"]) == norm(g["baseURL"])
                    and nmodel(t["model"]) == nmodel(m["id"])]
            m["targetKeys"] = hits
            m["usable"] = bool(hits)

    # 回传前去掉 baseURL（避免把内部地址带出去，虽不是密钥但也没必要）
    return {"ok": True,
            "groups": [{"id": g["id"], "name": g["name"], "models": g["models"]} for g in groups],
            "source": "DSH 原生模型配置（cordis.patch.yml + workbuddy catalog）",
            "note": "下拉来自 DSH 宿主已配置模型；targetKeys 是小说系统降级链里对应的 provider key。"}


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
    agent_list = []
    for key, label in KNOWN_AGENTS:
        ch = chains.get(key, {})
        agent_list.append({
            "key": key,
            "label": label,
            "name": ch.get("name", label),
            "chain": list(ch.get("chain", [])),
        })
    # 附带 DSH 原生模型目录（前端下拉用它，不用我们写死的模型）
    try:
        catalog = read_dsh_catalog()
    except Exception as e:
        catalog = {"ok": False, "groups": [], "error": str(e)}
    return {"ok": True, "providers": plist, "agents": agent_list,
            "dshCatalog": catalog, "configPath": str(CONFIG),
            "note": "chain 按顺序降级、个数不限；密钥不回传前端；模型下拉来自 DSH 原生配置"}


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
            if p not in valid:
                errors.append(f"{key}: 未知 provider「{p}」")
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
    return {"ok": True, "saved": {k: len(v) for k, v in updates.items() if k in AGENT_LABELS}}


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
