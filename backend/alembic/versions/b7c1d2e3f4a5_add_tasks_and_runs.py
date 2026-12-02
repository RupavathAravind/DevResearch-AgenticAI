"""add tasks, agent runs and agent events

Revision ID: b7c1d2e3f4a5
Revises: 9e542d84418e
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1d2e3f4a5"
down_revision: str | Sequence[str] | None = "9e542d84418e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _parent(column: str, target: str) -> sa.Column:
    return sa.Column(
        column,
        sa.Integer(),
        sa.ForeignKey(f"{target}.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        _parent("project_id", "projects"),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        _now("created_at"),
    )
    op.create_index("ix_tasks_project_id", "tasks", ["project_id"])

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        _parent("task_id", "tasks"),
        sa.Column("status", sa.String(50), nullable=False),
        _now("started_at"),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("iterations", sa.Integer(), nullable=False),
        sa.Column("branch", sa.String(255)),
        sa.Column("base_commit", sa.String(64)),
        sa.Column("workspace_path", sa.Text()),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.Text()),
        sa.Column("pr_url", sa.Text()),
    )
    op.create_index("ix_agent_runs_task_id", "agent_runs", ["task_id"])

    op.create_table(
        "agent_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        _parent("run_id", "agent_runs"),
        sa.Column("agent", sa.String(50), nullable=False),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        _now("timestamp"),
    )
    op.create_index("ix_agent_events_run_id", "agent_events", ["run_id"])


def downgrade() -> None:
    op.drop_table("agent_events")
    op.drop_table("agent_runs")
    op.drop_table("tasks")
