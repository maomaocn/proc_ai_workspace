"""Document extraction queue and human-confirmed supplier provenance.

Revision ID: 20261124_0016
Revises: 20261124_0015
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261124_0016"
down_revision = "20261124_0015"
branch_labels = None
depends_on = None


def timestamps():
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def upgrade():
    op.add_column("suppliers", sa.Column("credit_code", sa.String(18), nullable=True))
    op.add_column(
        "suppliers", sa.Column("profile", postgresql.JSONB(), nullable=False, server_default="{}")
    )
    op.create_index(
        "uq_suppliers_credit_code",
        "suppliers",
        ["credit_code"],
        unique=True,
        postgresql_where=sa.text("credit_code IS NOT NULL"),
    )
    op.create_table(
        "supplier_extractions",
        *timestamps(),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_documents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_index_version", sa.Integer(), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("provider", sa.String(32), nullable=True),
        sa.Column("model", sa.String(160), nullable=True),
        sa.Column("warnings", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "document_id", "source_index_version", name="uq_supplier_extraction_document_version"
        ),
        sa.CheckConstraint("source_index_version >= 1", name="ck_supplier_extraction_version"),
        sa.CheckConstraint(
            "status IN ('PENDING','RUNNING','READY','FAILED','STALE')",
            name="ck_supplier_extraction_status",
        ),
    )
    op.create_index("ix_supplier_extractions_document_id", "supplier_extractions", ["document_id"])
    op.create_index("ix_supplier_extractions_status", "supplier_extractions", ["status"])
    op.create_table(
        "supplier_dossier_drafts",
        *timestamps(),
        sa.Column(
            "extraction_id",
            sa.Uuid(),
            sa.ForeignKey("supplier_extractions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("company_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("proposed", postgresql.JSONB(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column("demo_data", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "supplier_id",
            sa.Uuid(),
            sa.ForeignKey("suppliers.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "quote_id",
            sa.Uuid(),
            sa.ForeignKey("supplier_quotes.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("reviewed_profile", postgresql.JSONB(), nullable=True),
        sa.Column(
            "reviewed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("confirmation_hash", sa.String(64), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING','CONFIRMED','REJECTED')", name="ck_supplier_dossier_status"
        ),
        sa.CheckConstraint("version >= 0", name="ck_supplier_dossier_version"),
        sa.UniqueConstraint(
            "extraction_id", "company_key", name="uq_supplier_dossier_extraction_company"
        ),
    )
    op.create_index(
        "ix_supplier_dossier_drafts_extraction_id", "supplier_dossier_drafts", ["extraction_id"]
    )
    op.create_index("ix_supplier_dossier_drafts_status", "supplier_dossier_drafts", ["status"])
    op.create_index(
        "ix_supplier_dossier_drafts_supplier_id", "supplier_dossier_drafts", ["supplier_id"]
    )


def downgrade():
    raise RuntimeError("Preserve supplier extraction evidence and human review history")
