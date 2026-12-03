"""网页 AI 网关集成层：**只取后端能力，UI 用我方自己的**。

## 架构决策（2026-12-01 用户纠正后修订）

用户原话："为什么把整个 webai2api 应用都放到我们里面来？我们要有自己的设计和 UI。"

**错误做法**（第一版）：`app.mount("/webai", GW)` 把整个上游 FastAPI 应用连
它的 `/admin` 面板 + `/admin/static/*` 前端资源一起挂进来 → 等于我们的应用里
塞了另一个应用的面板，视觉/交互都不是我们的。

**正确做法**（本模块）：
1. **只从上游取"能力"**：`webai2api.adapters.*`（各平台协议实现）、
   `webai2api.store`（账号/Key/用量存储）、`webai2api.login`（登录编排）、
   `webai2api.login_webview`（内嵌浏览器登录）
2. **只挂它的一小段 API**：`create_admin_router(...)` 产出的 JSON 接口，
   路径改成我方风格的 `/api/ai-channels/*`
3. **UI 完全由我方前端实现**：`frontend/src/features/workspace/AiChannelsPanel.tsx`
4. **它的 `web/` 前端资源不参与本项目**（可以在部署时排除，减少 284KB）

## 数据落点
`storage/web_ai/gateway/`（数据库、浏览器 profile 都在这里，不污染 backend/）
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("novel.web_ai_gateway")

_STATE: dict = {"store": None, "registry": None, "mounted": False}


def _prepare_env() -> Path:
    """把上游的数据目录指到我方 storage。"""
    from lib.config import settings as cfg

    data_dir = cfg.data_path / "web_ai" / "gateway"
    data_dir.mkdir(parents=True, exist_ok=True)

    try:
        from webai2api import paths as wpaths  # type: ignore

        if not getattr(wpaths, "_novel_patched", False):
            wpaths.user_data_dir = lambda: data_dir  # type: ignore[assignment]
            wpaths._novel_patched = True  # type: ignore[attr-defined]
            log.info("webai2api 数据目录已重定向：%s", data_dir)
    except Exception as e:
        log.warning("重定向数据目录失败：%s", e)

    os.environ.setdefault("WEBAI2API_DATA_DIR", str(data_dir))
    return data_dir


def _build_core():
    """构建上游核心对象（store + registry），不构建它的 FastAPI 应用。"""
    if _STATE["store"] is not None:
        return _STATE["store"], _STATE["registry"]

    _prepare_env()
    from webai2api import paths as wpaths  # type: ignore
    from webai2api.providers import ProviderRegistry  # type: ignore
    from webai2api.store import Store  # type: ignore

    data_dir = wpaths.user_data_dir()
    store = Store(Path(data_dir) / "webai2api.db")
    registry = ProviderRegistry(store, logging.getLogger("webai2api.providers"))
    _STATE["store"] = store
    _STATE["registry"] = registry
    log.info("上游核心已构建：db=%s", store.db_path)
    return store, registry


def mount_api(app, prefix: str = "/api/ai-channels") -> bool:
    """只把我方需要的 JSON 接口挂上去（不含上游面板/静态资源）。

    **坑（实测）**：上游 `create_admin_router()` 内部 `APIRouter(prefix="/admin/api")`
    且每条 route 的 `path` 在**创建时**就带上了这个前缀（如 `/admin/api/login`），
    事后改 `router.prefix` **不会**改这些 path。

    所以这里直接在挂载前把每条 route 的 path 去掉 `/admin/api`，
    再以我方前缀 `/api/ai-channels` 挂出去，最终路径是
    `/api/ai-channels/login`、`/api/ai-channels/state` 这样干净的形式。
    """
    if _STATE["mounted"]:
        return True
    try:
        store, registry = _build_core()
        from webai2api.admin_api import create_admin_router  # type: ignore
        from webai2api.gateway import create_gateway_router  # type: ignore
        from webai2api.login import LoginManager  # type: ignore

        logger = logging.getLogger("webai2api")
        login_mgr = LoginManager(store, registry, logger)

        # ① 管理接口：上游 router 自带 /admin/api 前缀，逐条剥掉
        admin_router = create_admin_router(store, registry, login_mgr, logger)
        UPSTREAM_PREFIX = "/admin/api"
        stripped = 0
        for route in admin_router.routes:
            p = getattr(route, "path", "")
            if p.startswith(UPSTREAM_PREFIX):
                route.path = p[len(UPSTREAM_PREFIX):] or "/"
                stripped += 1
        admin_router.prefix = ""
        app.include_router(admin_router, prefix=prefix, tags=["ai-channels"])

        # ② OpenAI 兼容接口：/v1/models、/v1/chat/completions（path 本就无前缀）
        gw_router = create_gateway_router(store, registry, logger)
        gw_prefix = prefix  # /api/ai-channels → 最终 /api/ai-channels/v1/models
        app.include_router(gw_router, prefix=gw_prefix, tags=["ai-channels-openai"])

        _STATE["mounted"] = True
        _STATE["login_manager"] = login_mgr
        log.info("网页 AI 通道已挂载：管理 %s（%d 条）+ OpenAI %s/v1（已剔除上游 UI）",
                 prefix, stripped, gw_prefix)
        return True
    except Exception as e:
        log.warning("网页 AI 通道挂载失败（该通道不可用，主服务不受影响）：%s", e)
        return False


def is_mounted() -> bool:
    return bool(_STATE["mounted"])


def gateway_health() -> dict:
    """读上游数据库拿账号/KEY 统计（不发 HTTP，避免单进程自请求死锁）。"""
    if not _STATE["mounted"]:
        return {"status": "not_mounted"}
    try:
        from webai2api import __version__  # type: ignore
        from webai2api.store import Store  # type: ignore

        from lib.config import settings as cfg

        db = cfg.data_path / "web_ai" / "gateway" / "webai2api.db"
        if not db.is_file():
            return {"status": "degraded", "version": __version__, "accounts_available": 0}

        store = Store(db)
        accounts = store.list_accounts()
        # "available" = 真正有凭证、能用的账号（不是仅仅 enabled）
        n_ready = sum(1 for a in accounts if a.get("enabled")
                      and (a.get("auth_token") or a.get("cookie")))
        keys = store.list_keys() if hasattr(store, "list_keys") else []
        return {
            "status": "ok" if n_ready > 0 else "degraded",
            "version": __version__,
            "accounts_available": n_ready,
            "accounts_total": len(accounts),
            "keys_total": len(keys),
        }
    except Exception as e:
        return {"status": "unknown", "error": str(e)[:160]}


def provider_cards() -> list[dict]:
    """我方 UI 用的平台卡片：平台名 + 该平台账号数 + 是否需登录。

    这是给前端渲染用的**我方数据结构**，不是上游的面板数据。
    """
    if not _STATE["mounted"]:
        return []
    try:
        from lib.config import settings as cfg

        db = cfg.data_path / "web_ai" / "gateway" / "webai2api.db"
        if not db.is_file():
            return []
        from webai2api.store import Store  # type: ignore

        store = Store(db)
        accounts = store.list_accounts()
        by_prov: dict[str, list[dict]] = {}
        for a in accounts:
            by_prov.setdefault(a.get("provider", "?"), []).append(a)

        meta = {
            "deepseek": {"label": "DeepSeek", "need_login": True},
            "kimi": {"label": "Kimi", "need_login": True},
            "qwen": {"label": "通义千问", "need_login": True},
            "chatglm": {"label": "智谱清言", "need_login": True},
            "cantrust": {"label": "CanTrustAI", "need_login": False,
                         "note": "API 网关，只需填 ctai_ 开头的 Key"},
        }
        out = []
        for pid, m in meta.items():
            accts = by_prov.get(pid, [])
            out.append({
                "id": pid,
                "label": m["label"],
                "need_login": m["need_login"],
                "note": m.get("note", ""),
                "accounts": len(accts),
                "account_ids": [a.get("id") for a in accts if a.get("id")],
                # 实际字段是 auth_token/cookie 的值（不是 has_token/has_cookie）
                "ready": sum(1 for a in accts if a.get("enabled")
                             and (a.get("auth_token") or a.get("cookie"))),
            })
        return out
    except Exception as e:
        log.warning("provider_cards 失败：%s", e)
        return []
