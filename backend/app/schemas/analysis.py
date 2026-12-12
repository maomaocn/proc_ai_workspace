import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PrivateAttr

ANALYSIS_MAX_AUTO_RETRIES = 3

AGENTS = (
    "requirements_agent",
    "supplier_agent",
    "price_agent",
    "risk_agent",
    "report_agent",
)
AGENT_LABELS = {
    "requirements_agent": "需求分析 Agent",
    "supplier_agent": "供应商背景调查 Agent",
    "price_agent": "价格分析 Agent",
    "risk_agent": "风险评估 Agent",
    "report_agent": "报告生成 Agent",
}


class AgentAssessment(BaseModel):
    """Evidence-grounded assessment. Money and approval decisions are never model outputs."""

    summary: str = Field(min_length=1, max_length=1800)
    findings: list[str] = Field(max_length=12)
    concerns: list[str] = Field(max_length=12)
    evidence_ids: list[str] = Field(min_length=1, max_length=40)
    risk_level: Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
    recommended_candidate_id: str | None = None
    _validation_retries: int = PrivateAttr(default=0)


class AnalysisStart(BaseModel):
    version: int = Field(ge=0)
    market_query: str | None = Field(default=None, max_length=200)
    market_urls: list[str] = Field(default_factory=list, max_length=3)
    supplier_names: list[str] = Field(default_factory=list, max_length=3)


class KnowledgeQuoteConfirmation(BaseModel):
    version: int = Field(ge=0)
    supplier_id: str = Field(min_length=1, max_length=160)
    source_id: str = Field(min_length=1, max_length=160)


class AnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request_id: uuid.UUID
    run_id: uuid.UUID
    source_version: int
    report_version: int
    status: Literal["PENDING", "RUNNING", "READY", "FAILED"]
    current_agent: str
    outputs: dict[str, Any]
    live_progress: dict[str, Any] = Field(default_factory=dict)
    report: dict[str, Any] | None
    error_code: str | None
    recovery_attempts: int
    max_auto_retries: int = ANALYSIS_MAX_AUTO_RETRIES
    retry_at: datetime | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class SupplierBackground(BaseModel):
    registration: str | None = Field(default=None, max_length=1000)
    operating_status: str | None = Field(default=None, min_length=1, max_length=100)
    qualifications: str | None = Field(default=None, max_length=1500)
    performance: str | None = Field(default=None, max_length=1500)
    legal_risks: str | None = Field(default=None, max_length=1500)
    source_reference: str = Field(min_length=2, max_length=500)
    checked_at: AwareDatetime
    manually_verified: bool = False
