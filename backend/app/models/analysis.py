import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class ProcurementAnalysis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "procurement_analyses"
    __table_args__ = (
        UniqueConstraint("request_id", "report_version", name="uq_analysis_request_version"),
        CheckConstraint(
            "status IN ('PENDING','RUNNING','READY','FAILED')", name="ck_analysis_status"
        ),
        CheckConstraint("recovery_attempts BETWEEN 0 AND 3", name="ck_analysis_recovery_attempts"),
        Index("ix_analysis_queue", "status", "created_at"),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("purchase_requests.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), unique=True
    )
    source_version: Mapped[int] = mapped_column(Integer)
    report_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="PENDING")
    current_agent: Mapped[str] = mapped_column(String(64), default="QUEUED")
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    research_options: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    outputs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    live_progress: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
