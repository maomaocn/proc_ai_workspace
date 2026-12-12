import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KnowledgePermission = Literal["READ", "WRITE", "ADMIN"]
DocumentStatus = Literal["PENDING", "INDEXING", "READY", "FAILED", "DELETED"]


class IndexSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    split_mode: Literal["recursive", "fixed", "overlap", "paragraph", "semantic", "legacy"] = (
        "recursive"
    )
    chunk_size: int = Field(default=700, ge=100, le=4000)
    chunk_overlap: int = Field(default=100, ge=0, le=1000)
    semantic_threshold: float = Field(default=0.65, ge=0, le=1)

    @model_validator(mode="after")
    def valid_overlap(self) -> "IndexSettings":
        if self.split_mode in {"fixed", "paragraph", "semantic"}:
            self.chunk_overlap = 0
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("重叠长度必须小于片段长度")
        return self


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    category_id: uuid.UUID | None = None
    visibility: Literal["PRIVATE", "INTERNAL"] = "PRIVATE"
    readable_by_roles: list[
        Literal["EMPLOYEE", "APPROVER", "PROCUREMENT", "ADMIN", "TECH_ADMIN"]
    ] = Field(default_factory=list, max_length=5)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return " ".join(value.split())


class CollectionRead(BaseModel):
    is_delete: bool = False
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str = ""
    created_by: uuid.UUID
    creator_name: str
    category_id: uuid.UUID
    category_path: list[str] = Field(default_factory=list)
    publication_status: str = "NONE"
    latest_publication_id: uuid.UUID | None = None
    ever_public: bool = False
    is_shared: bool = False
    pending_change_action: str | None = None
    pending_change_id: uuid.UUID | None = None
    visibility: str
    effective_permission: KnowledgePermission
    document_count: int = 0
    created_at: datetime
    updated_at: datetime


class CollectionUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    category_id: uuid.UUID


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    parent_id: uuid.UUID | None = None
    scope: Literal["PERSONAL", "SHARED"] = "PERSONAL"


class CategoryRead(BaseModel):
    is_delete: bool = False
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    created_by: uuid.UUID | None
    is_system: bool


class PublicationCreate(BaseModel):
    reason: str = Field(min_length=2, max_length=1000)

    @field_validator("reason", mode="before")
    @classmethod
    def strip_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class PublicationDecision(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    comment: str = Field(min_length=2, max_length=1000)

    @field_validator("comment", mode="before")
    @classmethod
    def strip_comment(cls, value):
        return value.strip() if isinstance(value, str) else value


class PublicationRead(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    collection_name: str
    applicant_id: uuid.UUID
    applicant_name: str
    status: str
    decision_status: str | None = None
    withdrawn_at: datetime | None = None
    reason: str
    snapshot: dict[str, Any]
    review_comment: str | None
    reviewer_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime


class KnowledgeChangeCreate(PublicationCreate):
    action: Literal["DELETE_COLLECTION", "DELETE_DOCUMENT", "WITHDRAW_PUBLICATION"]
    document_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def valid_target(self):
        if (self.action == "DELETE_DOCUMENT") != (self.document_id is not None):
            raise ValueError("删除文档必须指定文档，其他操作不能指定文档")
        return self


class KnowledgeChangeRead(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    document_id: uuid.UUID | None
    collection_name: str
    action: str
    applicant_id: uuid.UUID
    applicant_name: str
    approver_id: uuid.UUID
    approver_name: str
    status: str
    reason: str
    snapshot: dict[str, Any]
    review_comment: str | None
    reviewed_at: datetime | None
    created_at: datetime


class UploaderSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str


class DocumentRead(BaseModel):
    is_delete: bool = False
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    collection_id: uuid.UUID
    filename: str
    sha256: str
    mime_type: str
    size_bytes: int
    status: DocumentStatus
    uploaded_by: uuid.UUID
    uploader: UploaderSummary
    index_version: int
    error_code: str | None
    chunk_count: int = 0
    index_settings: IndexSettings
    index_stage: str
    index_progress: int
    index_stats: dict[str, Any]
    embedding_profile: str | None
    requires_reindex: bool = False
    created_at: datetime
    updated_at: datetime


class ChunkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    content: str
    page_number: int | None


class DocumentDetail(DocumentRead):
    effective_permission: KnowledgePermission = "READ"
    collection_locked: bool = False
    chunks: list[ChunkRead]


class DocumentPageText(BaseModel):
    page_number: int
    index_version: int
    source: Literal["PDF", "OCR"]
    original_text: str
    reviewed_text: str | None = None
    reviewed_at: datetime | None = None


class DocumentPageReviewWrite(BaseModel):
    index_version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=60_000)


class DocumentGuideEntry(BaseModel):
    title: str
    level: int
    page_number: int | None
    chunk_id: uuid.UUID
    chunk_index: int
    excerpt: str


class DocumentGuide(BaseModel):
    document_id: uuid.UUID
    filename: str
    index_version: int
    mode: Literal["HEADINGS", "EXCERPTS"]
    overview: str
    entries: list[DocumentGuideEntry]
    total_entries: int
    truncated: bool
    source: Literal["INDEXED_TEXT"] = "INDEXED_TEXT"


class SearchRequest(BaseModel):
    collection_id: uuid.UUID
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=10)

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        return " ".join(value.split())


class SearchHit(BaseModel):
    collection_id: uuid.UUID | None = None
    document_id: uuid.UUID
    filename: str
    chunk_id: uuid.UUID
    page_number: int | None
    snippet: str
    score: float = Field(ge=0.0, le=1.0)
    excerpt_start: int | None = Field(default=None, ge=0)
    excerpt_end: int | None = Field(default=None, ge=0)


class SearchResponse(BaseModel):
    hits: list[SearchHit]
    answer: str
    source: Literal["MOCK", "OLLAMA"]
    has_sufficient_evidence: bool


class UploadResult(BaseModel):
    filename: str
    document: DocumentRead | None = None
    error_code: str | None = None
    message: str | None = None


class BatchUploadResponse(BaseModel):
    items: list[UploadResult]
    accepted: int
    rejected: int
