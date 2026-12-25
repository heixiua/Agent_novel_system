"""FastAPI 主应用。

启动方式：
    cd backend
    python -m uvicorn server.app:app --reload --port 8770
或（Windows 友好，含事件循环修正）：
    python run_dev.py
"""
from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lib.config import settings
from lib.db import close_db, get_session_factory, init_db
from server.auth import ensure_default_user, require_admin
from server.error_handlers import register_error_handlers
from server.routers import archive, assets, auth, book_assist, books, chapters, chat, health, outlines, production, system, tasks
from server.routers import entities
from server.routers import node_runs
from server.routers import deai
from server.routers import user_settings, ai_channels, usage
from server.routers import self_refine

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("novel.app")


def _guard_test_data_dir() -> None:
    """测试进程必须显式 DATA_DIR，且绝不能指向真实 %LOCALAPPDATA%\\MoAn。

    第五轮事故：PIP 直启把真实库从 DA0937… 写成 ADA33F…。这里用代码级
    拦截，不靠“跑测试的人记得”。非测试进程（正常单机版）不受影响。
    """
    test_mode = (
        os.environ.get("MOAN_TEST", "").strip() == "1"
        or bool(os.environ.get("PYTEST_CURRENT_TEST", "").strip())
    )
    if not test_mode:
        return
    raw = os.environ.get("DATA_DIR", "").strip()
    if not raw:
        raise RuntimeError(
            "拒绝启动：测试进程必须显式设置 DATA_DIR（不能落默认 storage 或真实库）。"
        )
    real = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "MoAn"
    try:
        target = Path(raw).resolve()
        real = real.resolve()
    except OSError:
        return
    if target == real or real in target.parents:
        raise RuntimeError(
            f"拒绝启动：测试 DATA_DIR 指向真实库 {real}（{target}）。"
            "请把 fixture 复制到 temp/ 后再跑；真实库零写入是硬约束。"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动初始化迁移清理，退出时关闭数据库。"""
    _guard_test_data_dir()
    # O1：日志不打印用户真实路径，只报目录名与来源
    log.info("启动：env=%s data_dir=%s", settings.env, settings.data_path.name)
    await init_db()
    factory = get_session_factory()
    async with factory() as session:
        # 第七轮 O1：老库 content_root 绝对路径 → data_dir 相对；先备份再改
        try:
            from server.services import path_migration

            rep = await path_migration.migrate_book_paths(session)
            if rep.get("changed"):
                log.info("书路径迁移完成：%s 本", rep["changed"])
        except Exception as e:  # noqa: BLE001 - 迁移失败不能让应用起不来
            log.warning("书路径迁移失败（保留旧路径）：%s", e)
        await ensure_default_user(session)
        # 老库迁移：把仍在用默认 admin 的账号标成「必须改密」
        try:
            from server.auth import ensure_legacy_password_flagged

            n = await ensure_legacy_password_flagged(session)
            if n:
                log.warning("已有 %d 个账号仍用默认密码，已强制要求改密", n)
        except Exception as e:
            log.warning("检查默认密码失败：%s", e)
        # 启动清理（豆包审查 B-P0）：stale running 不永久卡死
        try:
            from sqlalchemy import select, update

            from lib.models import Book, Task

            from server.services import idempotency_service as idem

            from lib.models import Setting

            n = idem.sweep_stale()
            if n:
                log.info("启动清理：释放 %d 个超时幂等键", n)
            # 加载用户温度设置到内存缓存（_chat 同步读取用）
            try:
                from server.services import llm_service

                temp_rows = (await session.execute(
                    select(Setting).where(Setting.key.like("temp.%"))
                )).scalars().all()
                for row in temp_rows:
                    if row.value:
                        try:
                            llm_service.set_user_temp(row.user_id, row.key[5:], float(row.value))
                        except ValueError:
                            pass
            except Exception as e:
                log.warning("加载温度缓存失败：%s", e)

            # 加载自定义模型到进程缓存——**按用户分别存**，不 merge 成一个全局列表
            # （豆包审查 ④：全局 merge 会让 A 的 api_key 被 B 的请求用掉）
            try:
                from server.services import llm_service

                cm_rows = (await session.execute(
                    select(Setting).where(Setting.key == "custom_models")
                )).scalars().all()
                total = 0
                for row in cm_rows:
                    try:
                        items = json.loads(row.value or "[]")
                        if isinstance(items, list) and items:
                            llm_service.set_custom_models(items, user_id=row.user_id)
                            total += len(items)
                    except Exception:
                        pass
                if total:
                    log.info("已加载 %d 个自定义模型（按用户隔离）", total)
            except Exception as e:
                log.warning("加载自定义模型失败：%s", e)
            # 重启即中断：本进程刚起来，不可能有任务真在跑。
            # 审查 P1（#2）：原来只清「书已不存在」的孤儿，导致杀进程后任务
            # 永远停在 running/40%，界面永远转圈。这里全量收敛，绝不留 running。
            live_books = set((await session.execute(select(Book.id))).scalars().all())
            stuck = (await session.execute(
                select(Task).where(Task.status.in_(("running", "pending")))
            )).scalars().all()
            m = 0
            for t in stuck:
                if t.book_id and t.book_id not in live_books:
                    t.status = "failed"
                    t.error = "启动时发现所属小说已不存在，标记为失败"
                else:
                    t.status = "failed"
                    t.error = "服务重启导致任务中断（未产出结果），可重新发起生成"
                m += 1
            if m:
                await session.commit()
                log.info("启动清理：%d 个未完成任务标记为失败（重启中断）", m)
        except Exception as e:
            log.warning("启动清理失败（不影响服务）：%s", e)

    # 每日自动备份（豆包审查 G-P0「没有这个不能收钱」）
    try:
        from server.services import backup_service

        backup_service.start_daily_backup()
    except Exception as e:
        log.warning("自动备份启动失败：%s", e)

    # 后台任务 worker（豆包审查 B-P0：生成请求立即返回 task_id）
    try:
        from server.routers import production as _prod
        from server.services import task_worker

        _prod._register_runners_once()
        task_worker.start_worker()
        log.info("任务 worker 就绪：%s", task_worker.status())
    except Exception as e:
        log.warning("任务 worker 启动失败：%s", e)

    # 启动对账（豆包审查 D-P1：文件是真源，DB 索引可能因崩溃/部分失败而不一致）
    try:
        from server.services import reindex_service

        rp = await reindex_service.reconcile_all()
        if rp["added"] or rp["fixed_md5"] or rp["fixed_path"] or rp["missing"]:
            log.info("启动对账：%d 本，补索引 %d，修 md5 %d，修路径 %d，**缺文件 %d**",
                     rp["books"], rp["added"], rp["fixed_md5"], rp["fixed_path"], rp["missing"])
        else:
            log.info("启动对账：%d 本，索引与文件一致", rp["books"])
    except Exception as e:
        log.warning("启动对账失败（不影响服务）：%s", e)
    yield
    await close_db()
    log.info("已关闭")


def docs_url_options() -> dict[str, str | None]:
    """文档端点开关：默认全部关闭；仅当 MOAN_DOCS_ENABLED=1 时显式开启。

    上线前门禁 B1：/docs、/redoc、/openapi.json 默认不注册，匿名请求一律 404。
    """
    enabled = os.environ.get("MOAN_DOCS_ENABLED", "").strip() == "1"
    if not enabled:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


app = FastAPI(
    title="小说创作工作台 API",
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
    **docs_url_options(),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_error_handlers(app)


@app.middleware("http")
async def password_gate_middleware(request, call_next):
    """强制改密：未完成首次改密的用户，除白名单接口外一律 403。

    豆包审查 ⑥：前端「稍后再说」只是 UX，真正的拦截必须在服务端。
    这样把服务开到局域网时，默认密码不能直接支配业务接口。
    """
    path = request.url.path
    ALLOW = ("/api/auth/", "/api/health", "/api/version", "/docs", "/openapi.json")
    if any(path.startswith(p) for p in ALLOW) or not path.startswith("/api/"):
        return await call_next(request)

    authz = request.headers.get("authorization", "")
    if not authz.lower().startswith("bearer "):
        return await call_next(request)  # 未带 token 的交给下游正常 401

    try:
        from sqlalchemy import select

        from lib.db import get_session_factory
        from lib.models import Setting, User
        from server.auth import PWD_CHANGED_KEY, decode_token

        uid = decode_token(authz.split(" ", 1)[1].strip())
        if uid:
            factory = get_session_factory()
            async with factory() as s:
                u = (await s.execute(select(User).where(User.id == uid))).scalar_one_or_none()
                if u is not None:
                    row = (await s.execute(
                        select(Setting).where(Setting.user_id == uid,
                                              Setting.key == PWD_CHANGED_KEY)
                    )).scalar_one_or_none()
                    changed = bool(row and row.value == "1")
                    # 只有「明确未改过」才拦；老库没有标记的按已改处理，避免把人锁死
                    if row is not None and not changed:
                        from fastapi.responses import JSONResponse

                        return JSONResponse(
                            status_code=403,
                            content={"detail": "首次使用请先修改初始密码"},
                        )
    except Exception as e:  # noqa: BLE001
        log.warning("改密闸门检查异常（放行）：%s", e)
    return await call_next(request)


# 路由挂载（按业务域，见 server/routers/）
app.include_router(health.router)
app.include_router(system.router)
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(book_assist.router, prefix="/api/books", tags=["book-assist"])
app.include_router(books.router, prefix="/api/books", tags=["books"])
app.include_router(chapters.router, prefix="/api/books", tags=["chapters"])
app.include_router(assets.router, prefix="/api/books", tags=["assets"])
app.include_router(outlines.router, prefix="/api/books", tags=["outlines"])
app.include_router(archive.router, prefix="/api/books", tags=["archive"])
app.include_router(production.router, prefix="/api/books", tags=["production"])
app.include_router(entities.entities_router, prefix="/api/entities", tags=["entities"])
app.include_router(entities.book_graph_router, prefix="/api/books", tags=["entities"])
app.include_router(tasks.router, prefix="/api/tasks", tags=["tasks"])
app.include_router(node_runs.router, prefix="/api", tags=["node-runs"])
app.include_router(chat.router, prefix="/api/books", tags=["chat"])
app.include_router(user_settings.router, prefix="/api/settings", tags=["settings"])
app.include_router(usage.router, prefix="/api/usage", tags=["usage"])
# 去AI味：检测 / 改写复检 / 检测历史（阶段B）
app.include_router(deai.router, prefix="/api/deai", tags=["deai"])
# 阶段Y1：可选「精修」（self-refine）端点——默认链路不调用，不写盘，人点采纳（双轨并存）
app.include_router(self_refine.router, prefix="/api/books", tags=["self-refine"])
# AI 通道（webai2api 网关：DeepSeek/Kimi/千问/智谱，同进程挂载）
# 注：豆包 DOM 通道（Playwright 驱动）已按豆包审查 C-P1 删除——实测风控拦截+登录态丢失，不可用
# 我方自己的 AI 通道接口（包装 vendored 后端能力，UI 由我方前端实现）
app.include_router(ai_channels.router, prefix="/api/ai-channels-mine", tags=["ai-channels-mine"])

# 网页 AI 通道（vendored webai2api 的**后端能力**，不含它的 UI）
# 默认启用：DeepSeek/Kimi/通义/智谱/CanTrustAI 网页版入口直接出现在设置页；
# 设 NOVEL_WEB_GATEWAY=0 可显式关闭（测试环境由 conftest 设 0）。
if os.environ.get("NOVEL_WEB_GATEWAY", "").strip().lower() not in ("0", "false", "no"):
    try:
        from server.services import web_ai_gateway

        web_ai_gateway.mount_api(
            app,
            "/api/ai-channels",
            admin_dependencies=[Depends(require_admin)],
        )
    except Exception as e:  # 网页通道是可选能力，失败不能连带主服务
        log.warning("网页 AI 通道未启用：%s", e)
