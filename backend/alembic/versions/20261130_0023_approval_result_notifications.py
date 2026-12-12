"""Notify applicants of committed approval decisions in the existing inbox."""

import sqlalchemy as sa

from alembic import op

revision = "20261130_0023"
down_revision = "20261130_0022"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("approval_reminders", "source_message_id", nullable=True)
    op.add_column(
        "approval_reminders",
        sa.Column("kind", sa.String(32), nullable=False, server_default="APPROVAL_REMINDER"),
    )
    op.add_column("approval_reminders", sa.Column("decision_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_approval_notification_decision",
        "approval_reminders",
        "approval_decisions",
        ["decision_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_approval_notification_decision", "approval_reminders", ["decision_id"]
    )
    op.create_check_constraint(
        "ck_approval_notification_source",
        "approval_reminders",
        "(kind = 'APPROVAL_REMINDER' AND source_message_id IS NOT NULL AND decision_id IS NULL) "
        "OR (kind = 'APPROVAL_RESULT' AND source_message_id IS NULL AND decision_id IS NOT NULL)",
    )


def downgrade():
    # Results have no chat source and must be explicitly handled before an older schema can be used.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM approval_reminders WHERE decision_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while approval result notifications exist';
            END IF;
        END $$;
    """)
    op.drop_constraint("ck_approval_notification_source", "approval_reminders", type_="check")
    op.drop_constraint("uq_approval_notification_decision", "approval_reminders", type_="unique")
    op.drop_constraint(
        "fk_approval_notification_decision", "approval_reminders", type_="foreignkey"
    )
    op.drop_column("approval_reminders", "decision_id")
    op.drop_column("approval_reminders", "kind")
    op.alter_column("approval_reminders", "source_message_id", nullable=False)
