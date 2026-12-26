"""Versioned multi-agent analysis reports and supplier evidence.

Revision ID: 20261121_0009
Revises: 20261120_0008
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261121_0009"
down_revision = "20261120_0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("suppliers", sa.Column("background", JSONB(), nullable=True))
    op.add_column("purchase_requests", sa.Column("submitted_report", JSONB(), nullable=True))
    op.drop_constraint("ck_agent_runs_run_type", "agent_runs", type_="check")
    op.create_check_constraint(
        "ck_agent_runs_run_type",
        "agent_runs",
        "run_type IN ('WORKFLOW','HARNESS','CHAT','ANALYSIS')",
    )
    op.create_table(
        "procurement_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("purchase_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("agent_runs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("report_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("current_agent", sa.String(64), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("outputs", JSONB(), nullable=False),
        sa.Column("report", JSONB(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("request_id", "report_version", name="uq_analysis_request_version"),
        sa.CheckConstraint(
            "status IN ('PENDING','RUNNING','READY','FAILED')", name="ck_analysis_status"
        ),
    )
    op.create_index("ix_procurement_analyses_request_id", "procurement_analyses", ["request_id"])
    op.create_index("ix_analysis_queue", "procurement_analyses", ["status", "created_at"])


def downgrade():
    op.drop_table("procurement_analyses")
    op.drop_column("purchase_requests", "submitted_report")
    op.drop_column("suppliers", "background")
    # Existing analysis traces remain valid historical records; do not delete them on downgrade.
