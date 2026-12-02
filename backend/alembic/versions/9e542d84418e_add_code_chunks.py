"""add code chunks

Revision ID: 9e542d84418e
Revises: 3f8f56824fcc
Create Date: 2026-08-24 20:26:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

# revision identifiers, used by Alembic.
revision: str = "9e542d84418e"
down_revision: str | Sequence[str] | None = "3f8f56824fcc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "code_chunks",
        sa.Column(
            "id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "repository_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "file_path",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "language",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "file_type",
            sa.String(length=50),
            nullable=False,
        ),
        sa.Column(
            "node_type",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "name",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column(
            "start_line",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "end_line",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "content",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "embedding",
            Vector(384),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_code_chunks_id",
        "code_chunks",
        ["id"],
        unique=False,
    )

    op.create_index(
        "ix_code_chunks_repository_id",
        "code_chunks",
        ["repository_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_code_chunks_repository_id",
        table_name="code_chunks",
    )

    op.drop_index(
        "ix_code_chunks_id",
        table_name="code_chunks",
    )

    op.drop_table("code_chunks")