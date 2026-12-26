"""Personal knowledge catalog, publication review and selected retrieval scope.

Revision ID: 20261121_0012
Revises: 20261121_0011
"""

import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261121_0012"
down_revision = "20261121_0011"
branch_labels = None
depends_on = None
GENERAL = "e5992bd9-28a7-5ff3-90df-08c2e3016b60"


def columns():
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade():
    categories = op.create_table(
        "knowledge_categories",
        *columns(),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column(
            "parent_id", sa.Uuid(), sa.ForeignKey("knowledge_categories.id", ondelete="RESTRICT")
        ),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("is_system", sa.Boolean(), server_default="false", nullable=False),
        sa.UniqueConstraint(
            "name",
            "parent_id",
            "created_by",
            name="uq_knowledge_category_sibling",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_knowledge_categories_parent_id", "knowledge_categories", ["parent_id"])
    names = (
        ("research", "研发材料类", None),
        ("office", "办公用品类", None),
        ("benefits", "公司福利类", None),
        ("general", "通用资料", None),
        ("consumables", "耗材", "research"),
        ("small-equipment", "小型设备", "research"),
        ("large-equipment", "大型设备", "research"),
    )

    def identifier(key):
        return uuid.uuid5(uuid.NAMESPACE_URL, "proc-ai:knowledge-category:" + key)

    for key, name, parent in names:
        op.bulk_insert(
            categories,
            [
                {
                    "id": identifier(key),
                    "name": name,
                    "parent_id": identifier(parent) if parent else None,
                    "created_by": None,
                    "is_system": True,
                }
            ],
        )
    op.add_column(
        "knowledge_collections",
        sa.Column(
            "category_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_categories.id", ondelete="RESTRICT"),
            nullable=False,
            server_default=GENERAL,
        ),
    )
    op.create_index(
        "ix_knowledge_collections_category_id", "knowledge_collections", ["category_id"]
    )
    op.add_column(
        "knowledge_collections",
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "knowledge_collections",
        sa.Column("publication_status", sa.String(16), nullable=False, server_default="NONE"),
    )
    op.drop_constraint("knowledge_collections_name_key", "knowledge_collections", type_="unique")
    op.create_unique_constraint(
        "uq_knowledge_collection_owner_name", "knowledge_collections", ["created_by", "name"]
    )
    op.drop_constraint(
        "ck_knowledge_collections_visibility", "knowledge_collections", type_="check"
    )
    op.create_check_constraint(
        "ck_knowledge_collections_visibility",
        "knowledge_collections",
        "visibility IN ('PRIVATE','INTERNAL','PUBLIC')",
    )
    op.create_check_constraint(
        "ck_knowledge_publication_status",
        "knowledge_collections",
        "publication_status IN ('NONE','PENDING','APPROVED','REJECTED')",
    )
    op.create_check_constraint(
        "ck_knowledge_public_approved",
        "knowledge_collections",
        "visibility <> 'PUBLIC' OR publication_status = 'APPROVED'",
    )
    op.create_table(
        "knowledge_publications",
        *columns(),
        sa.Column(
            "collection_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_collections.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "applicant_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("review_comment", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED','WITHDRAWN')",
            name="ck_knowledge_publication_request_status",
        ),
    )
    op.create_index(
        "ix_knowledge_publications_collection_id", "knowledge_publications", ["collection_id"]
    )
    op.create_index(
        "uq_knowledge_publication_pending",
        "knowledge_publications",
        ["collection_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.add_column(
        "chat_sessions",
        sa.Column(
            "knowledge_category_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_categories.id", ondelete="RESTRICT"),
        ),
    )
    op.add_column(
        "chat_sessions",
        sa.Column("knowledge_collection_ids", JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "purchase_requests", sa.Column("knowledge_collection_ids", JSONB(), nullable=True)
    )


def downgrade():
    raise RuntimeError(
        "Knowledge catalog downgrade requires an explicit preservation migration; "
        "do not discard publication history or selected scopes"
    )
