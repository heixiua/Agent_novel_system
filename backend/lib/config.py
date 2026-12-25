"""配置层：所有配置唯一出口（对应 AGENTS.md E2 一个事实只放一处）。

优先级：环境变量 > .env > 默认值。
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field

# 项目根（backend 的上一级 = 工作区根）
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_ROOT / ".env", PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 运行环境
    env: str = "dev"  # dev | prod
    debug: bool = False  # 仅关闭调试页与 reloader；/docs 等由 app.py 显式禁用（MOAN_DOCS_ENABLED=1 才开）

    # 服务
    host: str = "127.0.0.1"
    port: int = 8770
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    # 存储
    data_dir: str = ""  # 空则用 PROJECT_ROOT/storage
    db_url: str = ""  # 空则用 sqlite+aiosqlite:///<data_dir>/app.db

    # 鉴权
    jwt_secret: str = ""  # 生产必须设置，dev 自动生成
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7
    # 开源单机版默认免登录：无 token 时 get_current_user 自动落到本机 admin，
    # 前端不显示登录页/改密门/退出按钮；设 MOAN_NO_LOGIN=0 可恢复多用户登录体系。
    no_login: bool = Field(
        default=True,
        validation_alias=AliasChoices("MOAN_NO_LOGIN", "NO_LOGIN"),
    )
    # 审查 P2（#5）：注册默认关闭。单机内测没有公开注册的必要，
    # 开放等于任何人都能在局域网里建号。需要时设 MOAN_ALLOW_REGISTER=1。
    allow_register: bool = False

    # 用量配额（商业化地基）。默认关闭：只记用量，不拦人。
    # 打开后每账号每自然月可用 free_monthly_tokens 个 token（0=不限）。
    quota_enabled: bool = False
    free_monthly_tokens: int = 0

    # 内容真源（沿用现有的文件即真源目录）
    novel_engine_dir: str = ""
    novel_config_dir: str = ""  # engine/config 覆盖（打包外壳时指向 _MEIPASS/engine/config）

    # SceneSim 跨章记忆：每个在场角色从上一章 scene_第NN章_memory.json 最多注入几条（阶段X）
    scene_prev_memory_max_items: int = 8

    # 阶段AE：节点级重试次数单一来源（开书各节点/拆场/回合失败后带 correction 只重调本节点，最多重试 N 次）
    bootstrap_node_retries: int = 2

    # 阶段AJ：C1 读感统稿（草稿生成后调 refine_chapter rounds=1，通读自己写的稿子修重复/道具/称呼/规则代价）。
    # 默认开；关闭时生成链与旧版逐字一致（不调统稿、不写 unify 审计文件）。测试 conftest 关掉避免污染旧用例。
    chapter_unify_enabled: bool = True

    # 阶段AP：AMD OpenAI 兼容通道（可选实验档，默认关；仅 MOAN_ENABLE_AMD=1 启用）。
    # Key 只从环境 / .env / DSH credentials 读，绝不写死、不进 git、不打日志。
    amd_api_key: str = ""
    amd_api_url: str = "https://developer.amd.com.cn/radeon/api/v1"

    @property
    def data_path(self) -> Path:
        """返回数据目录路径并确保目录存在。"""
        p = Path(self.data_dir) if self.data_dir else (PROJECT_ROOT / "storage")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def database_url(self) -> str:
        """返回数据库连接串，未配置时用数据目录下 SQLite。"""
        if self.db_url:
            return self.db_url
        return f"sqlite+aiosqlite:///{(self.data_path / 'app.db').as_posix()}"

    @property
    def engine_path(self) -> Path:
        """引擎（角色/闸门/工具）。2026-11-30 目录重排：novel_engine_local → engine/"""
        if self.novel_engine_dir:
            return Path(self.novel_engine_dir)
        return PROJECT_ROOT / "engine"

    @property
    def library_path(self) -> Path:
        """书库（内容真源）。2026-11-30 目录重排：novel_engine_local/02_书库 → library/"""
        return PROJECT_ROOT / "library"

    @property
    def corpus_path(self) -> Path:
        """研究语料与资料（原 engine/07_资料，124MB，2026-11-30 移出代码目录）。"""
        return PROJECT_ROOT / "corpus"

    @property
    def config_path(self) -> Path:
        """配置真源（books.json 等）。2026-11-30 目录重排：03_配置 → engine/config/"""
        if self.novel_config_dir:
            return Path(self.novel_config_dir)
        return PROJECT_ROOT / "engine" / "config"

    @property
    def cors_list(self) -> list[str]:
        """把逗号分隔的 CORS 配置拆成列表。"""
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

    @property
    def secret(self) -> str:
        """JWT 密钥。

        优先级：环境变量 JWT_SECRET > 用户目录随机生成的持久密钥 > prod 直接报错。
        单机版首次启动自动生成 32 字节随机密钥并落盘（data_dir/jwt_secret），
        不再用固定字符串——豆包审查 F-P1：固定 secret 等于任何人都能伪造 token。
        """
        if self.jwt_secret:
            return self.jwt_secret
        if self.env == "prod":
            raise RuntimeError("生产环境必须设置 JWT_SECRET 环境变量")
        # dev/单机：随机生成并持久化（第一次启动写，之后读回）
        p = self.data_path / "jwt_secret"
        try:
            if p.is_file():
                v = p.read_text(encoding="utf-8").strip()
                if len(v) >= 32:
                    return v
            import secrets as _secrets

            v = _secrets.token_urlsafe(48)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(v, encoding="utf-8", newline="\n")
            try:
                os.chmod(p, 0o600)  # Windows 上为 no-op，POSIX 有效
            except Exception:
                pass
            return v
        except Exception:
            # 极端情况（磁盘只读）：退回进程内随机（重启后 token 失效，但不可预测）
            import secrets as _secrets

            return _secrets.token_urlsafe(48)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """构造并返回配置对象。"""
    return Settings()


settings = get_settings()
