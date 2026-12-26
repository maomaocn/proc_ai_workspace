"""User-confirmed in-app approval reminders."""

import sqlalchemy as sa

from alembic import op

revision = "20261130_0022"
down_revision = "20261125_0021"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "approval_reminders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "source_message_id",
            sa.Uuid(),
            sa.ForeignKey("chat_messages.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Uuid(),
            sa.ForeignKey("approval_tasks.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sender_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "recipient_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("is_delete", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint(
            "source_message_id", "task_id", name="uq_approval_reminder_message_task"
        ),
    )
    op.create_index(
        "ix_approval_reminders_recipient_created",
        "approval_reminders",
        ["recipient_id", "created_at"],
    )


def downgrade():
    op.drop_table("approval_reminders")
