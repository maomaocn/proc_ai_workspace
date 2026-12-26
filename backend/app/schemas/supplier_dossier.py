import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class SupplierProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=160)
    credit_code: str | None = Field(default=None, pattern=r"^[A-Z0-9]{18}$")
    contact: str = Field(default="", max_length=100)
    phone: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=160)
    address: str = Field(default="", max_length=500)
    categories: list[str] = Field(default_factory=list, max_length=30)
    notes: str = Field(default="", max_length=1000)

    @field_validator("name", "contact", "phone", "email", "address", "notes")
    @classmethod
    def trim(cls, value):
        return " ".join(value.split())

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if len(value) < 2:
            raise ValueError("供应商登记名称至少需要两个字符")
        return value

    @field_validator("categories")
    @classmethod
    def trim_categories(cls, values):
        if any(not item.strip() or len(item) > 100 for item in values):
            raise ValueError("供货品类不能为空且每项不得超过100字")
        return list(dict.fromkeys(v.strip() for v in values))


class DossierQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventory_item_id: uuid.UUID
    unit_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: Literal["CNY"]
    available_qty: int = Field(ge=0, le=1_000_000, strict=True)
    specification: str = Field(min_length=1, max_length=1000)
    terms: str = Field(min_length=1, max_length=1500)
    quoted_at: AwareDatetime
    valid_until: AwareDatetime | None = None
    confirmed: bool

    @field_validator("specification", "terms")
    @classmethod
    def trim(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("请填写型号及交易条件")
        return value


class DossierConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    action: Literal["LINK", "CREATE"]
    supplier_id: uuid.UUID | None = None
    profile: SupplierProfile
    demo_data: bool
    confirmed_identity: bool
    review_comment: str = Field(min_length=2, max_length=1000)
    quote: DossierQuote | None = None

    @field_validator("review_comment")
    @classmethod
    def trim_comment(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("请填写核对依据或修正说明")
        return value


class DossierReject(BaseModel):
    version: int = Field(ge=0)
    reason: str = Field(min_length=2, max_length=1000)


class DossierSource(BaseModel):
    source_id: str
    document_id: str
    chunk_id: str
    filename: str
    page_number: int | None
    excerpt: str


class DossierRead(BaseModel):
    id: uuid.UUID
    extraction_id: uuid.UUID
    document_id: uuid.UUID
    collection_id: uuid.UUID
    filename: str
    source_index_version: int
    status: Literal["PENDING", "CONFIRMED", "REJECTED", "STALE"]
    version: int
    proposed: dict
    evidence: list[DossierSource]
    demo_data: bool
    supplier_id: uuid.UUID | None
    supplier_name: str | None
    quote_id: uuid.UUID | None
    reviewed_profile: dict | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_comment: str | None
    created_at: datetime
    updated_at: datetime


class ExtractionRead(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    source_index_version: int
    status: str
    provider: str | None
    model: str | None
    warnings: list[str]
    error_code: str | None
    finished_at: datetime | None
    drafts: list[DossierRead]
