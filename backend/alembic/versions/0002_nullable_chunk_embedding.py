"""Allow NULL embeddings while Phase 5 extracts/chunks before Phase 6 embeds.

Revision ID: 0002_nullable_chunk_embedding
Revises: 0001_initial_schema
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_nullable_chunk_embedding"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("document_chunks", "embedding", nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM document_chunks WHERE embedding IS NULL")
    op.alter_column("document_chunks", "embedding", nullable=False)
