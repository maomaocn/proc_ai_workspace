"""Persist document splitting settings, background progress and embedding identity.

Revision ID: 20261120_0008
Revises: 20261022_0007
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261120_0008"
down_revision = "20261022_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing documents retain their old split identity and are never silently re-embedded.
    op.add_column(
        "knowledge_documents",
        sa.Column(
            "index_settings",
            JSONB(),
            nullable=False,
            server_default='{"split_mode":"legacy","chunk_size":700,"chunk_overlap":100,"semantic_threshold":0.65}',
        ),
    )
    op.alter_column("knowledge_documents", "index_settings", server_default=None)
    op.add_column(
        "knowledge_documents",
        sa.Column("index_stats", JSONB(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "knowledge_documents",
        sa.Column("index_stage", sa.String(32), nullable=False, server_default="QUEUED"),
    )
    op.add_column(
        "knowledge_documents",
        sa.Column("index_progress", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "knowledge_documents", sa.Column("embedding_profile", sa.String(255), nullable=True)
    )
    op.execute(
        "UPDATE knowledge_documents SET index_stage = status, "
        "index_progress = CASE WHEN status = 'READY' THEN 100 ELSE 0 END"
    )


def downgrade() -> None:
    for name in (
        "embedding_profile",
        "index_progress",
        "index_stage",
        "index_stats",
        "index_settings",
    ):
        op.drop_column("knowledge_documents", name)
