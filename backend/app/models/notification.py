import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class ApprovalReminder(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Shared approval inbox; retain the original table name for existing reminders."""

    __tablename__ = "approval_reminders"
    __table_args__ = (
        UniqueConstraint("source_message_id", "task_id", name="uq_approval_reminder_message_task"),
        UniqueConstraint("decision_id", name="uq_approval_notification_decision"),
        CheckConstraint(
            "(kind = 'APPROVAL_REMINDER' AND source_message_id IS NOT NULL "
            "AND decision_id IS NULL) OR (kind = 'APPROVAL_RESULT' "
            "AND source_message_id IS NULL AND decision_id IS NOT NULL) "
            "OR (kind IN ('APPROVAL_PENDING', 'PROCUREMENT_HANDOFF') "
            "AND source_message_id IS NULL AND decision_id IS NULL)",
            name="ck_approval_notification_source",
        ),
        Index(
            "uq_approval_notification_task_recipient_kind",
            "task_id",
            "recipient_id",
            "kind",
            unique=True,
            postgresql_where=text("kind IN ('APPROVAL_PENDING', 'PROCUREMENT_HANDOFF')"),
        ),
        Index("ix_approval_reminders_recipient_created", "recipient_id", "created_at"),
    )

    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="APPROVAL_REMINDER", server_default="APPROVAL_REMINDER"
    )
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approval_decisions.id", ondelete="RESTRICT")
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("approval_tasks.id", ondelete="RESTRICT"), nullable=False
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
