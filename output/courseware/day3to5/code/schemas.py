"""Schema 校验外部输入；数据库模型负责保存，两者的职责不同。"""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class PurchaseCreate(BaseModel):
    # 课堂版额外字段直接拒绝；主项目的具体字段策略应以实际 Schema 为准。
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=100)
    item_description: str = Field(min_length=1, max_length=500)
    quantity: int = Field(gt=0, le=100_000, strict=True)
    unit_price_limit: PositiveMoney
    total_budget: PositiveMoney | None = None
    purpose: str = Field(min_length=1, max_length=500)

    @field_validator("title", "category", "item_description", "purpose", mode="before")
    @classmethod
    def clean_text(cls, value):
        # 先清理再做长度校验，纯空白文本不会因原始长度大于零而通过。
        return " ".join(value.split()) if isinstance(value, str) else value

    @model_validator(mode="after")
    def calculate_budget(self):
        self.total_budget = (self.unit_price_limit * self.quantity).quantize(Decimal("0.01"))
        if self.total_budget > Decimal("999999999999.99"):
            raise ValueError("总预算超过课堂金额上限")
        return self


class PurchaseRead(BaseModel):
    id: str
    requester_id: str
    title: str
    category: str
    item_description: str
    quantity: int
    unit_price_limit: Decimal
    total_budget: Decimal
    purpose: str
    status: Literal["DRAFT"]
    version: int


class PurchasePage(BaseModel):
    items: list[PurchaseRead]
    total: int
    page: int
    page_size: int
