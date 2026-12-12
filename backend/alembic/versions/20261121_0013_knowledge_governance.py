"""Department approval for withdrawing and deleting published knowledge.

Revision ID: 20261121_0013
Revises: 20261121_0012
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261121_0013"
down_revision = "20261121_0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "knowledge_collections",
        sa.Column("ever_public", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "knowledge_collections", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("""UPDATE knowledge_collections SET ever_public = true
        WHERE visibility = 'PUBLIC' OR id IN (
            SELECT collection_id FROM knowledge_publications WHERE status = 'APPROVED'
        )""")
    op.drop_constraint(
        "uq_knowledge_collection_owner_name", "knowledge_collections", type_="unique"
    )
    op.create_index(
        "uq_knowledge_collection_owner_name",
        "knowledge_collections",
        ["created_by", "name"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "knowledge_change_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "collection_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_collections.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "document_id", sa.Uuid(), sa.ForeignKey("knowledge_documents.id", ondelete="RESTRICT")
        ),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column(
            "applicant_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "approver_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("review_comment", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "action IN ('DELETE_COLLECTION','DELETE_DOCUMENT','WITHDRAW_PUBLICATION')",
            name="ck_knowledge_change_action",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED')", name="ck_knowledge_change_status"
        ),
        sa.CheckConstraint(
            "applicant_id <> approver_id", name="ck_knowledge_change_no_self_review"
        ),
        sa.CheckConstraint(
            "(action = 'DELETE_DOCUMENT') = (document_id IS NOT NULL)",
            name="ck_knowledge_change_document_target",
        ),
    )
    op.create_index(
        "ix_knowledge_change_requests_collection_id", "knowledge_change_requests", ["collection_id"]
    )
    op.create_index(
        "uq_knowledge_change_pending",
        "knowledge_change_requests",
        ["collection_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade():
    raise RuntimeError("Preserve knowledge deletion and withdrawal approval history")
