from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.identity import User


DEFAULT_CATEGORY_ID = uuid.UUID("e5992bd9-28a7-5ff3-90df-08c2e3016b60")


class KnowledgeCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_categories"
    __table_args__ = (
        Index(
            "uq_knowledge_category_sibling",
            "name",
            "parent_id",
            "created_by",
            unique=True,
            postgresql_where=text("is_delete = false"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    name: Mapped[str] = mapped_column(String(80))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("knowledge_categories.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class KnowledgeCollection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_collections"
    __table_args__ = (
        CheckConstraint(
            "char_length(name) BETWEEN 1 AND 120", name="ck_knowledge_collections_name"
        ),
        CheckConstraint(
            "visibility IN ('PRIVATE', 'INTERNAL', 'PUBLIC')",
            name="ck_knowledge_collections_visibility",
        ),
        Index(
            "uq_knowledge_collection_owner_name",
            "created_by",
            "name",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
        CheckConstraint(
            "publication_status IN ('NONE','PENDING','APPROVED','REJECTED')",
            name="ck_knowledge_publication_status",
        ),
        CheckConstraint(
            "visibility <> 'PUBLIC' OR publication_status = 'APPROVED'",
            name="ck_knowledge_public_approved",
        ),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_categories.id", ondelete="RESTRICT"),
        default=DEFAULT_CATEGORY_ID,
        server_default=str(DEFAULT_CATEGORY_ID),
        index=True,
    )
    publication_status: Mapped[str] = mapped_column(
        String(16), default="NONE", server_default="NONE"
    )
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="PRIVATE")
    ever_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    creator: Mapped[User] = relationship(
        info={"historical_metadata": True}, foreign_keys=[created_by]
    )
    acl_entries: Mapped[list[KnowledgeACL]] = relationship(
        back_populates="collection", cascade="all, delete-orphan"
    )
    documents: Mapped[list[KnowledgeDocument]] = relationship(back_populates="collection")


class KnowledgePublication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_publications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED','WITHDRAWN')",
            name="ck_knowledge_publication_request_status",
        ),
        Index(
            "uq_knowledge_publication_pending",
            "collection_id",
            unique=True,
            postgresql_where=text("is_delete = false AND status = 'PENDING'"),
        ),
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_collections.id", ondelete="RESTRICT"), index=True
    )
    applicant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    reason: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    signature: Mapped[str] = mapped_column(String(64))
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeChangeRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_change_requests"
    __table_args__ = (
        CheckConstraint(
            "action IN ('DELETE_COLLECTION','DELETE_DOCUMENT','WITHDRAW_PUBLICATION')",
            name="ck_knowledge_change_action",
        ),
        CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED')", name="ck_knowledge_change_status"
        ),
        CheckConstraint("applicant_id <> approver_id", name="ck_knowledge_change_no_self_review"),
        CheckConstraint(
            "(action = 'DELETE_DOCUMENT') = (document_id IS NOT NULL)",
            name="ck_knowledge_change_document_target",
        ),
        Index(
            "uq_knowledge_change_pending",
            "collection_id",
            unique=True,
            postgresql_where=text("is_delete = false AND status = 'PENDING'"),
        ),
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_collections.id", ondelete="RESTRICT"), index=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="RESTRICT"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(32))
    applicant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    reason: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeACL(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_acl"
    __table_args__ = (
        Index(
            "uq_knowledge_acl_grant",
            "collection_id",
            "principal_type",
            "principal_id",
            "permission",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
        CheckConstraint(
            "principal_type IN ('USER', 'ROLE')", name="ck_knowledge_acl_principal_type"
        ),
        CheckConstraint(
            "permission IN ('READ', 'WRITE', 'ADMIN')", name="ck_knowledge_acl_permission"
        ),
        CheckConstraint("char_length(principal_id) > 0", name="ck_knowledge_acl_principal_id"),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_collections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    principal_type: Mapped[str] = mapped_column(String(16), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(64), nullable=False)
    permission: Mapped[str] = mapped_column(String(16), nullable=False)

    collection: Mapped[KnowledgeCollection] = relationship(back_populates="acl_entries")


class KnowledgeDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_knowledge_documents_size"),
        CheckConstraint(
            "status IN ('PENDING', 'INDEXING', 'READY', 'FAILED', 'DELETED')",
            name="ck_knowledge_documents_status",
        ),
        CheckConstraint("index_version >= 1", name="ck_knowledge_documents_index_version"),
        Index(
            "uq_knowledge_documents_active_sha",
            "collection_id",
            "sha256",
            unique=True,
            postgresql_where=text("is_delete = false AND status <> 'DELETED'"),
        ),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_collections.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING", index=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    index_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    index_settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    index_stats: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    index_stage: Mapped[str] = mapped_column(
        String(32), nullable=False, default="QUEUED", server_default="QUEUED"
    )
    index_progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    embedding_profile: Mapped[str | None] = mapped_column(String(255), nullable=True)

    collection: Mapped[KnowledgeCollection] = relationship(back_populates="documents")
    uploader: Mapped[User] = relationship(
        info={"historical_metadata": True}, foreign_keys=[uploaded_by]
    )
    chunks: Mapped[list[KnowledgeChunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="KnowledgeChunk.chunk_index",
    )


class KnowledgePageReview(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_page_reviews"
    __table_args__ = (
        Index(
            "uq_knowledge_page_review_version",
            "document_id",
            "page_number",
            "index_version",
            unique=True,
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="RESTRICT"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    index_version: Mapped[int] = mapped_column(Integer, nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    reviewed_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class KnowledgeChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        Index(
            "uq_knowledge_chunks_document_index",
            "document_id",
            "chunk_index",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
        Index(
            "uq_knowledge_chunks_vector_id",
            "vector_id",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
        CheckConstraint("chunk_index >= 0", name="ck_knowledge_chunks_index"),
        CheckConstraint("char_length(content) > 0", name="ck_knowledge_chunks_content"),
        CheckConstraint(
            "page_number IS NULL OR page_number >= 1", name="ck_knowledge_chunks_page_number"
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vector_id: Mapped[str] = mapped_column(String(64), nullable=False)

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")
