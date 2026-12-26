"""Remembered login, password recovery and delegated catalog management.

Revision ID: 20261124_0015
Revises: 20261123_0014
"""

import sqlalchemy as sa

from alembic import op

revision = "20261124_0015"
down_revision = "20261123_0014"
branch_labels = None
depends_on = None


def common_columns():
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
    op.add_column(
        "users", sa.Column("auth_version", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "users",
        sa.Column(
            "can_manage_knowledge_categories", sa.Boolean(), nullable=False, server_default="false"
        ),
    )
    op.drop_constraint("ck_user_roles_role", "user_roles", type_="check")
    op.create_check_constraint(
        "ck_user_roles_role",
        "user_roles",
        "role IN ('EMPLOYEE','APPROVER','PROCUREMENT','ADMIN','TECH_ADMIN','SUPER_ADMIN')",
    )
    op.create_table(
        "remember_sessions",
        *common_columns(),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("auth_version", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_remember_sessions_user_id", "remember_sessions", ["user_id"])
    op.create_table(
        "password_reset_requests",
        *common_columns(),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("code_hash", sa.String(64)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("review_comment", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('PENDING','ISSUED','USED','REJECTED','EXPIRED','LOCKED','CANCELLED')",
            name="ck_password_reset_status",
        ),
        sa.CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_password_reset_attempts"),
    )
    op.create_index("ix_password_reset_requests_user_id", "password_reset_requests", ["user_id"])
    op.create_index("ix_password_reset_requests_username", "password_reset_requests", ["username"])


def downgrade():
    raise RuntimeError("Preserve password recovery audit and account security versions")
