"""Deliver actionable approval and procurement handoff notifications."""

import sqlalchemy as sa

from alembic import op

revision = "20261208_0026"
down_revision = "20261130_0025"
branch_labels = None
depends_on = None

LEGACY_SOURCES = (
    "(kind = 'APPROVAL_REMINDER' AND source_message_id IS NOT NULL AND decision_id IS NULL) "
    "OR (kind = 'APPROVAL_RESULT' AND source_message_id IS NULL AND decision_id IS NOT NULL)"
)
WORKFLOW_KINDS = "kind IN ('APPROVAL_PENDING', 'PROCUREMENT_HANDOFF')"
CONSTRAINT = "ck_approval_notification_source"
INDEX = "uq_approval_notification_task_recipient_kind"


def upgrade():
    op.drop_constraint(CONSTRAINT, "approval_reminders", type_="check")
    op.create_check_constraint(
        CONSTRAINT,
        "approval_reminders",
        f"{LEGACY_SOURCES} OR ({WORKFLOW_KINDS} "
        "AND source_message_id IS NULL AND decision_id IS NULL)",
    )
    op.create_index(
        INDEX,
        "approval_reminders",
        ["task_id", "recipient_id", "kind"],
        unique=True,
        postgresql_where=sa.text(WORKFLOW_KINDS),
    )


def downgrade():
    op.drop_index(INDEX, table_name="approval_reminders")
    op.drop_constraint(CONSTRAINT, "approval_reminders", type_="check")
    op.create_check_constraint(CONSTRAINT, "approval_reminders", LEGACY_SOURCES)
