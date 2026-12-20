"""阶段H：新增 node_runs（节点运行态表，6 态状态机）。

field: node_id/kind/agent/status/attempt/reason/exit/session_id/summary/produces/task_id

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-12-20
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "e3f4a5b6c7d8"
down_revision: str | None = "d2e3f4a5b6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "node_runs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("book_id", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("task_id", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("workflow_id", sa.String(length=64), nullable=False, server_default="book_bootstrap"),
        sa.Column("node_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="agent"),
        sa.Column("agent", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="todo"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reason", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("exit", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("session_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("produces", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_node_runs_book_id", "node_runs", ["book_id"])
    op.create_index("ix_node_runs_task_id", "node_runs", ["task_id"])
    op.create_index("ix_node_runs_node_id", "node_runs", ["node_id"])
    op.create_index("ix_node_runs_status", "node_runs", ["status"])
    op.create_index("ix_node_run_task_node", "node_runs", ["task_id", "node_id"])
    op.create_index("ix_node_run_book", "node_runs", ["book_id"])


def downgrade() -> None:
    op.drop_index("ix_node_run_book", table_name="node_runs")
    op.drop_index("ix_node_run_task_node", table_name="node_runs")
    op.drop_index("ix_node_runs_status", table_name="node_runs")
    op.drop_index("ix_node_runs_node_id", table_name="node_runs")
    op.drop_index("ix_node_runs_task_id", table_name="node_runs")
    op.drop_index("ix_node_runs_book_id", table_name="node_runs")
    op.drop_table("node_runs")