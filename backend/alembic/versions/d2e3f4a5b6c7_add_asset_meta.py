"""asset card meta: aliases / tags / attributes

设定卡的结构化字段（马良：+别名 / +标签 / 核心属性）。
和 hidden_from_ai / reveal_volume 一样属于索引层元数据，不进正文文件，
避免污染 AI 装配时读到的正文。

Revision ID: d2e3f4a5b6c7
Revises: c1a2b3d4e5f6
Create Date: 2026-12-04
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "d2e3f4a5b6c7"
down_revision: str | None = "c1a2b3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("aliases", sa.Text(), nullable=False, server_default="[]"))
    op.add_column("assets", sa.Column("tags", sa.Text(), nullable=False, server_default="[]"))
    op.add_column("assets", sa.Column("attributes", sa.Text(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("assets") as batch:
        batch.drop_column("attributes")
        batch.drop_column("tags")
        batch.drop_column("aliases")
