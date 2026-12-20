"""上下文装配配置（阶段 A，2026-12-20 新增）。

把 ContextPanel 从「只读快照」升级为「写前可配」：
- 配置按书存放在 `<book.content_root>/context_config.json`（= storage/<user>/<book>/）；
- 文件不存在 / 字段非法 → 回落默认值（19 块全开、故事线取本章前后各 2 章），
  与旧行为完全一致，向后兼容；
- 只影响 prompt 装配内容，不碰正文/章纲/canon 真源。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# token 估算口径：bytes / 1.6（单一来源，前后端同一口径）
TOKENS_PER_BYTE_DIVISOR = 1.6
# 默认 token 上限（写手单次装配建议值；所选模型上限另算）
DEFAULT_TOKEN_BUDGET = 60000

CONFIG_FILENAME = "context_config.json"

MODES = ("full", "name_only")
OUTLINE_SCOPES = ("near", "volume", "recent", "specified")

# 四个可配维度 + 章纲范围
DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "setting": "full",        # 设定（世界观设定块）: full | name_only
    "characters": "full",     # 角色（出场人物声纹块）: full | name_only
    "suspense": "full",       # 悬念（信息悬念地图块）: full | name_only
    "outline_scope": "near",  # 章纲/故事线范围: near | volume | recent | specified
    "recent_n": 3,            # outline_scope=recent 时取最近 N 章
    "from_chapter": 1,        # outline_scope=specified 的起始章
    "to_chapter": 1,          # outline_scope=specified 的结束章
}


def default_config() -> dict[str, Any]:
    """返回默认配置副本（不暴露模块级可变对象）。"""
    return dict(DEFAULT_CONFIG)


def _as_int(v: Any, lo: int, hi: int, fallback: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, n))


def normalize_config(raw: Any) -> dict[str, Any]:
    """校验并规范化配置；任何非法值都回落默认值（不抛错，保证装配不因配置坏掉）。"""
    out = default_config()
    if not isinstance(raw, dict):
        return out
    for key in ("setting", "characters", "suspense"):
        v = raw.get(key)
        if isinstance(v, str) and v in MODES:
            out[key] = v
    scope = raw.get("outline_scope")
    if isinstance(scope, str) and scope in OUTLINE_SCOPES:
        out["outline_scope"] = scope
    out["recent_n"] = _as_int(raw.get("recent_n"), 1, 50, out["recent_n"])
    out["from_chapter"] = _as_int(raw.get("from_chapter"), 1, 9999, out["from_chapter"])
    out["to_chapter"] = _as_int(raw.get("to_chapter"), 1, 9999, out["to_chapter"])
    if out["to_chapter"] < out["from_chapter"]:
        out["to_chapter"] = out["from_chapter"]
    out["version"] = 1
    return out


def config_file(root: Path) -> Path:
    """返回书内上下文配置文件路径。"""
    return root / CONFIG_FILENAME


def load_config(root: Path) -> dict[str, Any]:
    """读书级配置；文件缺失/损坏 → 默认配置（全开，向后兼容）。"""
    p = config_file(root)
    if not p.is_file():
        return default_config()
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default_config()
    return normalize_config(data)


def save_config(root: Path, raw: Any) -> dict[str, Any]:
    """规范化后原子写入并读回验证（T3：落盘必须读回）。"""
    cfg = normalize_config(raw)
    root.mkdir(parents=True, exist_ok=True)
    p = config_file(root)
    tmp = root / (CONFIG_FILENAME + ".tmp")
    text = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    back = json.loads(p.read_text(encoding="utf-8"))
    if back != cfg:
        raise RuntimeError("context_config.json 写入后读回不一致")
    return cfg


def estimate_tokens(byte_count: int) -> int:
    """bytes → token 粗估：bytes / 1.6（四舍五入）。"""
    if byte_count <= 0:
        return 0
    return int(byte_count / TOKENS_PER_BYTE_DIVISOR + 0.5)


def model_token_limit(model_name: str, config_dir: Path | None = None) -> int:
    """按模型名从 engine/config/providers.json 查上下文上限（token）。

    查不到（空模型名 / 文件缺失 / 模型未登记）→ 回落 DEFAULT_TOKEN_BUDGET。
    """
    if not model_name:
        return DEFAULT_TOKEN_BUDGET
    if config_dir is None:
        try:
            from lib.config import settings

            config_dir = settings.config_path
        except Exception:  # noqa: BLE001
            return DEFAULT_TOKEN_BUDGET
    p = Path(config_dir) / "providers.json"
    if not p.is_file():
        return DEFAULT_TOKEN_BUDGET
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_TOKEN_BUDGET

    def _match(entry: dict, name: str) -> int:
        models = entry.get("models") or []
        if entry.get("model") == name or name in models:
            ctx = entry.get("context")
            if isinstance(ctx, (int, float)) and ctx > 0:
                return int(ctx)
        return 0

    for prov in (data.get("providers") or {}).values():
        if not isinstance(prov, dict):
            continue
        hit = _match(prov, model_name)
        if hit:
            return hit
        for surface in (prov.get("surface") or {}).values():
            if not isinstance(surface, dict):
                continue
            if model_name in (surface.get("models") or []):
                ctx = surface.get("context")
                if isinstance(ctx, (int, float)) and ctx > 0:
                    return int(ctx)
    # model_labels 只登记了名字没登记上限 → 回落默认
    return DEFAULT_TOKEN_BUDGET