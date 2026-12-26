"""Procurement deletion, withdrawal, revision and leader-reviewed voiding."""

import sqlalchemy as sa

from alembic import op

revision = "20261130_0025"
down_revision = "20261130_0024"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_purchase_requests_status", "purchase_requests", type_="check")
    op.create_check_constraint(
        "ck_purchase_requests_status",
        "purchase_requests",
        "status IN ('DRAFT','SUBMITTED','PENDING_APPROVAL','APPROVED','REJECTED',"
        "'ORDERED','RECEIVED','CLOSED','CANCELLED','VOID_PENDING','VOIDED')",
    )
    op.add_column("agent_runs", sa.Column("purchase_snapshot", sa.JSON()))
    op.add_column("approval_tasks", sa.Column("workflow_run_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_approval_tasks_workflow_run",
        "approval_tasks",
        "agent_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_approval_tasks_workflow_run_id", "approval_tasks", ["workflow_run_id"])
    op.add_column(
        "approval_tasks",
        sa.Column("kind", sa.String(16), nullable=False, server_default="PURCHASE"),
    )
    op.create_check_constraint(
        "ck_approval_tasks_kind", "approval_tasks", "kind IN ('PURCHASE','VOID')"
    )
    op.execute("""UPDATE approval_tasks AS task SET workflow_run_id = (
        SELECT run.id FROM agent_runs AS run WHERE run.request_id = task.request_id
        AND run.run_type = 'WORKFLOW' ORDER BY run.created_at DESC, run.id DESC LIMIT 1
    )""")
    op.drop_constraint("uq_approval_tasks_request_stage_assignee", "approval_tasks", type_="unique")
    op.create_index(
        "uq_approval_tasks_round_stage_assignee",
        "approval_tasks",
        ["request_id", "workflow_run_id", "stage", "assignee_id"],
        unique=True,
        postgresql_where=sa.text("is_delete = false"),
        postgresql_nulls_not_distinct=True,
    )
    op.alter_column("workflow_resume_events", "decision_id", nullable=True)


def downgrade():
    raise RuntimeError(
        "Lifecycle history must be retained; restore a backup to downgrade this migration"
    )
