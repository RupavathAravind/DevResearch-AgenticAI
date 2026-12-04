"""incremental indexing columns and search indexes

Revision ID: c8d2e4f6a1b3
Revises: b7c1d2e3f4a5
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8d2e4f6a1b3"
down_revision: str | Sequence[str] | None = "b7c1d2e3f4a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Iterative index scans, used by search, need pgvector 0.8 or newer.
    op.execute("ALTER EXTENSION vector UPDATE")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.add_column("code_chunks", sa.Column("file_hash", sa.String(64)))
    op.add_column(
        "repositories",
        sa.Column(
            "index_status", sa.String(20), nullable=False, server_default="not_indexed"
        ),
    )
    op.add_column("repositories", sa.Column("index_stats", sa.JSON()))
    op.add_column("repositories", sa.Column("index_error", sa.Text()))

    op.create_index(
        "ix_code_chunks_embedding",
        "code_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "ix_code_chunks_content_trgm",
        "code_chunks",
        ["content"],
        postgresql_using="gin",
        postgresql_ops={"content": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_code_chunks_repository_file", "code_chunks", ["repository_id", "file_path"]
    )


def downgrade() -> None:
    for name in (
        "ix_code_chunks_repository_file",
        "ix_code_chunks_content_trgm",
        "ix_code_chunks_embedding",
    ):
        op.drop_index(name, table_name="code_chunks")

    for column in ("index_error", "index_stats", "index_status"):
        op.drop_column("repositories", column)

    op.drop_column("code_chunks", "file_hash")
