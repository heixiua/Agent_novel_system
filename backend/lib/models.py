"""ORM 模型：只存索引/状态/用户/任务，不存正文（正文在文件）。

表设计对齐现有能力：
- users               用户（多用户隔离的根）
- books              小说（含 owner_id；内容真源在文件，这里存元数据与索引）
- chapters           章节索引（文件路径 + md5 + 字数）
- assets             资产索引（设定/角色/悬念，文件路径 + 类型）
- tasks              任务（对应现有 workbench/tasks，含 step 级 checkpoint）
- task_events        任务事件流
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lib.db import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(64), default="")
    is_admin: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=_now)

    books: Mapped[list[Book]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Book(Base):
    __tablename__ = "books"
    __table_args__ = (UniqueConstraint("owner_id", "slug", name="uq_book_owner_slug"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(128))  # 目录名
    name: Mapped[str] = mapped_column(String(200))
    genre: Mapped[str] = mapped_column(String(64), default="")
    # P2-02：作品风格标签（可选，空串=未设）；目标总字数（0=未设，不许负数）
    style: Mapped[str] = mapped_column(String(128), default="")
    target_words: Mapped[int] = mapped_column(default=0)
    phase: Mapped[str] = mapped_column(String(32), default="drafting")  # 对应 ainovel 的 Phase
    flow: Mapped[str] = mapped_column(String(32), default="idle")  # 对应 ainovel 的 Flow
    # 第七轮 O1：物理列仍叫 content_root，存**相对 data_dir** 的 <owner>/<slug>；
    # 外部书才存绝对路径并置 external。ORM 属性 content_root 由 resolver 给出
    # 当前 data_dir 下的绝对路径，既有 Path(book.content_root) 无需逐个改。
    content_root_rel: Mapped[str] = mapped_column("content_root", String(500), default="")
    content_root_external: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)

    owner: Mapped[User] = relationship(back_populates="books")
    chapters: Mapped[list[Chapter]] = relationship(back_populates="book", cascade="all, delete-orphan")

    @property
    def content_root(self) -> str:
        """当前 data_dir 下的绝对路径（外部书为原绝对路径）。"""
        from lib.book_paths import resolve_book_root

        return str(
            resolve_book_root(
                self.content_root_rel,
                self.owner_id,
                self.slug,
                self.content_root_external,
            )
        )

    @content_root.setter
    def content_root(self, value: str) -> None:
        """兼容旧代码 Book(content_root=...)；自动规范存储值。"""
        from lib.book_paths import normalize_book_root

        stored, external = normalize_book_root(value, self.owner_id, self.slug)
        self.content_root_rel = stored
        self.content_root_external = external


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (UniqueConstraint("book_id", "number", name="uq_chapter_book_number"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    rel_path: Mapped[str] = mapped_column(String(500))  # 相对 content_root
    md5: Mapped[str] = mapped_column(String(32), default="")
    word_count: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(32), default="draft")  # draft|review|sealed
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)

    book: Mapped[Book] = relationship(back_populates="chapters")


class Asset(Base):
    """资产索引：设定/角色/悬念等。内容在文件，这里只索引。"""

    __tablename__ = "assets"
    __table_args__ = (Index("ix_asset_book_kind", "book_id", "kind"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # setting|character|suspense|outline
    name: Mapped[str] = mapped_column(String(200))
    rel_path: Mapped[str] = mapped_column(String(500), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    hidden_from_ai: Mapped[bool] = mapped_column(default=False)  # C89 语义
    reveal_volume: Mapped[int] = mapped_column(default=0)  # 按卷渐进开放，0=不限制
    # 设定卡结构化字段（旧稿：+别名 / +标签 / 核心属性）。JSON 文本，只进索引不进正文。
    aliases: Mapped[str] = mapped_column(Text, default="[]")      # ["老陈", ...]
    tags: Mapped[str] = mapped_column(Text, default="[]")         # ["主角", ...]
    attributes: Mapped[str] = mapped_column(Text, default="[]")   # [{"k": "年龄", "v": "42"}]
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class Task(Base):
    """任务：含 step 级 checkpoint（学到 ainovel-cli）。"""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    kind: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    # pending|running|succeeded|failed|cancelled
    step: Mapped[str] = mapped_column(String(64), default="")  # plan|draft|check|commit
    progress: Mapped[int] = mapped_column(default=0)  # 0-100
    payload: Mapped[str] = mapped_column(Text, default="{}")  # 输入参数 JSON
    result: Mapped[str] = mapped_column(Text, default="")  # 结果引用
    error: Mapped[str] = mapped_column(Text, default="")
    checkpoint: Mapped[str] = mapped_column(Text, default="{}")  # step 级快照 JSON
    created_at: Mapped[datetime] = mapped_column(default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class TaskEvent(Base):
    __tablename__ = "task_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(default=_now)
    level: Mapped[str] = mapped_column(String(16), default="info")
    message: Mapped[str] = mapped_column(Text, default="")


class NodeRun(Base):
    """节点运行态（阶段H 数据层）：一个任务里每个工作流节点的 6 态状态机。

    6 态对齐既有手册：todo / before / running / waiting / done / skipped。
    status 的合法值与流转校验在 server.services.node_contract（单一来源），
    这里只存状态；不存正文。
    """

    __tablename__ = "node_runs"
    __table_args__ = (
        Index("ix_node_run_task_node", "task_id", "node_id"),
        Index("ix_node_run_book", "book_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    task_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    workflow_id: Mapped[str] = mapped_column(String(64), default="book_bootstrap")
    node_id: Mapped[str] = mapped_column(String(64), index=True, default="")
    kind: Mapped[str] = mapped_column(String(32), default="agent")
    agent: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="todo", index=True)
    attempt: Mapped[int] = mapped_column(default=1)
    reason: Mapped[str] = mapped_column(String(64), default="")
    exit: Mapped[str] = mapped_column(String(64), default="")
    session_id: Mapped[str] = mapped_column(String(64), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    produces: Mapped[str] = mapped_column(Text, default="[]")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class Setting(Base):
    """用户设置（每个用户一份，按 key 存取；只存配置，不存内容）。

    key 形如 `model.writer` / `model.qc` / `model.assistant`（不同 agent 用不同模型）。
    """
    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_setting_user_key"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(128), index=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class ChatSession(Base):
    """统一 AI 会话容器（参考旧稿 session：多次 run + 可撤销 + 材料挂载）。

    一次 session 含多条 message；每次 assistant 回复可关联一个 Task(run)。
    正文真源仍在文件，这里只存会话元数据。
    """
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    book_id: Mapped[str] = mapped_column(String(32), ForeignKey("books.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="新会话")
    model: Mapped[str] = mapped_column(String(64), default="")
    persona: Mapped[str] = mapped_column(String(64), default="默认智能体")
    # 挂载材料：{"chapter":1,"outline":"...","assets":[...]}，注入时确定性装配
    materials: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class ChatMessage(Base):
    """会话消息：user / assistant / tool。proposed 存待人工确认的写操作。"""
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(32), ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), index=True)  # user|assistant|tool
    content: Mapped[str] = mapped_column(Text, default="")
    run_id: Mapped[str] = mapped_column(String(32), default="")  # 关联 tasks.id（一次执行）
    # 待确认写操作：[{"op":"write_chapter","target":"chapters/第01章.md","content":"...","backup":"..."}]
    proposed: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(default=_now, index=True)


class ChatRevert(Base):
    """撤销留痕（旧稿 reverts/undone_runs）：谁在什么时候撤销了哪次写操作。"""
    __tablename__ = "chat_reverts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(32), ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[str] = mapped_column(String(32), default="")
    target_path: Mapped[str] = mapped_column(Text, default="")  # 被改的文件（相对 content_root）
    backup_path: Mapped[str] = mapped_column(Text, default="")  # 备份文件（相对 content_root）
    # 写入前目标是否存在：False = 本次新建，撤销要删文件，不能拿空备份覆盖回去
    existed_before: Mapped[bool | None] = mapped_column(nullable=True, default=None)
    # 备份内容 hash，撤销前校验，防止备份缺失/损坏时静默写空
    backup_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(default=_now, index=True)


class AssetRelation(Base):
    """资产之间的关系边（对应旧稿设定卡的「关系」tab）。

    from/to 存 Asset.id；label 是关系名（如 师徒/父子/敌对/隶属）；
    note 是补充说明。双向关系存两条，或由前端按 symmetric 处理。
    """

    __tablename__ = "asset_relations"
    __table_args__ = (
        UniqueConstraint("book_id", "from_id", "to_id", "label", name="uq_relation_edge"),
        Index("ix_relation_book", "book_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    from_id: Mapped[str] = mapped_column(String(32), index=True)
    to_id: Mapped[str] = mapped_column(String(32), index=True)
    label: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    symmetric: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=_now)
