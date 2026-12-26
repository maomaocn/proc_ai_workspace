import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class SupplierExtraction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "supplier_extractions"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "source_index_version", name="uq_supplier_extraction_document_version"
        ),
        CheckConstraint("source_index_version >= 1", name="ck_supplier_extraction_version"),
        CheckConstraint(
            "status IN ('PENDING','RUNNING','READY','FAILED','STALE')",
            name="ck_supplier_extraction_status",
        ),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="RESTRICT"), index=True
    )
    source_index_version: Mapped[int] = mapped_column(Integer)
    source_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        String(16), default="PENDING", server_default="PENDING", index=True
    )
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(160), nullable=True)
    warnings: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupplierDossierDraft(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "supplier_dossier_drafts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','CONFIRMED','REJECTED')", name="ck_supplier_dossier_status"
        ),
        CheckConstraint("version >= 0", name="ck_supplier_dossier_version"),
        UniqueConstraint(
            "extraction_id", "company_key", name="uq_supplier_dossier_extraction_company"
        ),
    )
    extraction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("supplier_extractions.id", ondelete="RESTRICT"), index=True
    )
    company_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        String(16), default="PENDING", server_default="PENDING", index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    proposed: Mapped[dict[str, Any]] = mapped_column(JSONB)
    evidence: Mapped[list] = mapped_column(JSONB)
    demo_data: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    quote_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("supplier_quotes.id", ondelete="RESTRICT"), nullable=True
    )
    reviewed_profile: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmation_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
