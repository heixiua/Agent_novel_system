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


def _is_loopback(host: str) -> bool:
    """判断主机名/IP 是否本机回环；测试客户端虚拟主机名仅在 pytest 下放行。"""
    import ipaddress

    h = (host or "").strip().lower()
    if h in ("localhost",):
        return True
    if h in ("testclient", "testserver") and os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


async def require_local_request(request) -> None:
    """单机限定：AI 通道网关只允许 127.0.0.1 本机访问（拒绝代理/非回环来源）。"""
    from fastapi import HTTPException

    proxy = any(request.headers.get(k) for k in (
        "cf-connecting-ip", "cf-ray", "x-forwarded-for", "x-real-ip", "forwarded"))
    client = request.client.host if request.client else ""
    host_hdr = (request.headers.get("host") or "").strip().lower()
    host_name = host_hdr.rsplit(":", 1)[0] if "@" not in host_hdr else ""
    if proxy or not _is_loopback(client) or not _is_loopback(host_name):
        raise HTTPException(
            status_code=403,
            detail="AI 通道网关仅允许本机 127.0.0.1 访问；单机自用，多用户/公网请勿共用网关",
        )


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


def mount_api(app, prefix: str = "/api/ai-channels", admin_dependencies: list | None = None) -> bool:
    """只把我方需要的 JSON 接口挂上去（不含上游面板/静态资源）。

    admin_dependencies：管理路由统一挂的 FastAPI 依赖（本系统要求登录 + 管理员）。
    2026-12-08 外测前补：此前 admin 路由裸挂，匿名/普通账号可直接读写全局通道。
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
        from fastapi import Depends

        store, registry = _build_core()
        log.warning(
            "AI 通道网关单机限定 127.0.0.1：账号 auth_token/cookie 明文存 SQLite（%s）；"
            "属已知风险，仅单机自用，请勿多用户/公网共享", store.db_path)
        from webai2api.admin_api import create_admin_router  # type: ignore
        from webai2api.gateway import create_gateway_router  # type: ignore
        from webai2api.login import LoginManager  # type: ignore

        logger = logging.getLogger("webai2api")
        login_mgr = LoginManager(store, registry, logger)
        # 上游 admin 的 /accounts/check-all 依赖 app.state.health_monitor；
        # 我们只挂 JSON 路由时没人设它，第五轮点“检查”永远返回“健康检查未启动”。
        # 这里只建 monitor，不启动周期线程；由 UI 手动触发时才真发请求。
        try:
            from webai2api.health import HealthMonitor  # type: ignore

            monitor = HealthMonitor(store, logger)
            app.state.health_monitor = monitor
            _STATE["health_monitor"] = monitor
        except Exception as e:
            log.warning("健康检查器初始化失败（不影响通道挂载）：%s", e)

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
        app.include_router(
            admin_router,
            prefix=prefix,
            dependencies=list(admin_dependencies or []) + [Depends(require_local_request)],
            tags=["ai-channels"],
        )

        # ② OpenAI 兼容接口：/v1/models、/v1/chat/completions（path 本就无前缀）
        gw_router = create_gateway_router(store, registry, logger)
        gw_prefix = prefix  # /api/ai-channels → 最终 /api/ai-channels/v1/models
        app.include_router(
            gw_router, prefix=gw_prefix,
            dependencies=[Depends(require_local_request)],
            tags=["ai-channels-openai"],
        )

        _STATE["mounted"] = True
        _STATE["login_manager"] = login_mgr
        log.info("网页 AI 通道已挂载：管理 %s（%d 条）+ OpenAI %s/v1（已剔除上游 UI）",
                 prefix, stripped, gw_prefix)
        return True
    except Exception as e:
        log.warning("网页 AI 通道挂载失败（该通道不可用，主服务不受影响）：%s", e)
        return False


def is_mounted() -> bool:
    """返回 web AI 网关是否已挂载。"""
    return bool(_STATE["mounted"])


def _account_state(a: dict) -> tuple[str, str]:
    """账号三态：未登录 / 已登录未验证 / 已验证可用。

    有 cookie/token ≠ 可用：只有 health=ok 且真的检查过（checked_at>0）
    才算已验证；expired 明确提示重登。
    """
    if not a.get("enabled"):
        return "未登录", "账号已停用"
    has_cred = bool(a.get("auth_token") or a.get("cookie"))
    if not has_cred:
        return "未登录", "没有登录凭证"
    health = str(a.get("health") or "")
    checked = float(a.get("checked_at") or 0)
    if health == "ok" and checked > 0:
        return "已验证可用", ""
    if health == "expired":
        return "未登录", "登录已失效，请重新登录"
    return "已登录未验证", "凭证已保存，尚未探活"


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
        states = [_account_state(a) for a in accounts]
        n_ready = sum(1 for s, _ in states if s == "已验证可用")
        n_logged = sum(1 for a in accounts if a.get("enabled")
                       and (a.get("auth_token") or a.get("cookie")))
        keys = store.list_keys() if hasattr(store, "list_keys") else []
        return {
            "status": "ok" if n_ready > 0 else "degraded",
            "version": __version__,
            "accounts_available": n_ready,
            "accounts_logged_in": n_logged,
            "accounts_unverified": max(0, n_logged - n_ready),
            "accounts_total": len(accounts),
            "keys_total": len(keys),
        }
    except Exception as e:
        return {"status": "unknown", "error": str(e)[:160]}


def provider_cards() -> list[dict]:
    """我方 UI 用的平台卡片：平台名 + 该平台账号数 + 三态。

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
            pairs = [_account_state(a) for a in accts]
            verified = sum(1 for s, _ in pairs if s == "已验证可用")
            logged = sum(1 for a in accts if a.get("enabled")
                         and (a.get("auth_token") or a.get("cookie")))
            if verified:
                state, why = "已验证可用", ""
            elif logged:
                state, why = "已登录未验证", "凭证已保存，尚未探活"
            else:
                state, why = "未登录", ""
            expired = next((w for s, w in pairs if s == "未登录" and w), "")
            if expired:
                why = expired
            out.append({
                "id": pid,
                "label": m["label"],
                "need_login": m["need_login"],
                "note": m.get("note", ""),
                "accounts": len(accts),
                "account_ids": [a.get("id") for a in accts if a.get("id")],
                "ready": verified,
                "logged_in": logged,
                "unverified": max(0, logged - verified),
                "state": state,
                "why": why,
            })
        return out
    except Exception as e:
        log.warning("provider_cards 失败：%s", e)
        return []


_MODEL_PROVIDER_PREFIX = (
    ("deepseek", "deepseek"),
    ("kimi", "kimi"),
    ("qwen", "qwen"),
    ("GLM", "chatglm"),
    ("ct-", "cantrust"),
)


def provider_for_model(model: str) -> str:
    """按模型名前缀匹配所属 provider，未匹配返回空串。"""
    m = str(model or "")
    for prefix, pid in _MODEL_PROVIDER_PREFIX:
        if m == prefix or m.startswith(prefix):
            return pid
    return ""


def model_state(model: str) -> dict:
    """网页模型的三态；readiness / 生成前检查共用，避免“有 cookie 就算 ready”。"""
    pid = provider_for_model(model)
    if not pid:
        return {"ready": False, "state": "未登录", "why": "未知网页模型"}
    card = next((c for c in provider_cards() if c.get("id") == pid), None)
    if not card:
        return {"ready": False, "state": "未登录", "why": "通道未挂载"}
    return {
        "ready": card.get("state") == "已验证可用" and int(card.get("ready") or 0) > 0,
        "state": card.get("state") or "未登录",
        "why": card.get("why") or "",
    }
