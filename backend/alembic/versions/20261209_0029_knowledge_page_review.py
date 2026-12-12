"""Retain page text revisions and their provenance."""

import sqlalchemy as sa

from alembic import op

revision = "20261209_0029"
down_revision = "20261208_0028"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_page_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("is_delete", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_documents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("index_version", sa.Integer(), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("reviewed_text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column(
            "reviewed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
    )
    op.create_index(
        "uq_knowledge_page_review_version",
        "knowledge_page_reviews",
        ["document_id", "page_number", "index_version"],
        unique=True,
    )


def downgrade():
    op.drop_table("knowledge_page_reviews")
