"""Request and response schemas (Pydantic v2)."""
import uuid
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# Auth and users
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=200)
    sender_name: str = Field(default="", max_length=200)
    sender_title: str = Field(default="", max_length=200)
    sender_company: str = Field(default="", max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=500)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=500)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    sender_name: str
    sender_title: str
    sender_company: str
    created_at: datetime


class AuthResponse(BaseModel):
    user: UserOut
    tokens: TokenPair


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    sender_name: str | None = Field(default=None, max_length=200)
    sender_title: str | None = Field(default=None, max_length=200)
    sender_company: str | None = Field(default=None, max_length=200)


# ---------------------------------------------------------------------------
# Companies, leads, scores
# ---------------------------------------------------------------------------

class CompanyOut(ORMModel):
    id: uuid.UUID
    name: str
    website: str | None = None
    domain: str | None = None
    industry: str | None = None
    company_size: str | None = None
    country: str | None = None
    description: str | None = None
    employee_count: int | None = None
    needs_review: bool = False
    created_at: datetime
    updated_at: datetime


class CompanyUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    website: str | None = Field(default=None, max_length=500)
    industry: str | None = Field(default=None, max_length=150)
    company_size: str | None = Field(default=None, max_length=50)
    country: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=4000)
    employee_count: int | None = Field(default=None, ge=0, le=10_000_000)
    needs_review: bool | None = None


class ScoreOut(ORMModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    score: int
    priority: str
    profile_name: str
    profile_version: int
    breakdown: dict[str, Any]
    created_at: datetime


class LeadOut(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    contact_name: str
    contact_email: str | None = None
    job_title: str | None = None
    linkedin_url: str | None = None
    source: str | None = None
    needs_review: bool = False
    created_at: datetime
    updated_at: datetime
    company: CompanyOut
    latest_score: ScoreOut | None = None
    latest_draft_status: str | None = None


class LeadDetail(LeadOut):
    original_data: dict[str, Any] | None = None
    score_history: list[ScoreOut] = []
    drafts: list[dict[str, Any]] = []
    enrichment: list[dict[str, Any]] = []


class LeadUpdate(BaseModel):
    contact_name: str | None = Field(default=None, max_length=300)
    contact_email: str | None = Field(default=None, max_length=320)
    job_title: str | None = Field(default=None, max_length=200)
    linkedin_url: str | None = Field(default=None, max_length=500)
    needs_review: bool | None = None


class EnrichmentRecordOut(ORMModel):
    id: uuid.UUID
    company_id: uuid.UUID
    provider: str
    provider_type: str
    status: str
    data: dict[str, Any] | None = None
    fields_updated: list[str] | None = None
    error: str | None = None
    duration_ms: int | None = None
    created_at: datetime
    completed_at: datetime | None = None


# ---------------------------------------------------------------------------
# Import jobs
# ---------------------------------------------------------------------------

class ImportJobOut(ORMModel):
    id: uuid.UUID
    filename: str
    status: str
    total_rows: int
    valid_rows: int
    invalid_rows: int
    duplicate_rows: int
    created_rows: int
    updated_rows: int
    skipped_rows: int
    report: dict[str, Any] | None = None
    error: str | None = None
    workflow_execution_id: uuid.UUID | None = None
    created_at: datetime
    completed_at: datetime | None = None


class ImportUploadResponse(BaseModel):
    import_job: ImportJobOut
    workflow_execution_id: uuid.UUID


# ---------------------------------------------------------------------------
# Scoring profiles
# ---------------------------------------------------------------------------

class ScoringProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(default="", max_length=1000)
    weights: dict[str, float]
    criteria: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False

    @field_validator("weights")
    @classmethod
    def check_weights(cls, v: dict[str, float]) -> dict[str, float]:
        allowed = {"job_title", "company_fit", "industry_fit", "data_completeness", "contactability"}
        if not v:
            raise ValueError("weights must not be empty")
        for key, value in v.items():
            if key not in allowed:
                raise ValueError(f"unknown weight '{key}'")
            if value < 0 or value > 100:
                raise ValueError("weights must be between 0 and 100")
        if sum(v.values()) <= 0:
            raise ValueError("at least one weight must be positive")
        return v

    @field_validator("criteria")
    @classmethod
    def check_criteria(cls, v: dict[str, Any]) -> dict[str, Any]:
        if "target_industries" in v and not isinstance(v["target_industries"], list):
            raise ValueError("criteria.target_industries must be a list")
        return v


class ScoringProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    weights: dict[str, float] | None = None
    criteria: dict[str, Any] | None = None


class ScoringProfileOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    weights: dict[str, float]
    criteria: dict[str, Any]
    version: int
    is_default: bool
    created_at: datetime
    updated_at: datetime


class RescoreRequest(BaseModel):
    profile_id: uuid.UUID | None = None


class RescoreResponse(BaseModel):
    scored: int
    profile_id: uuid.UUID
    profile_version: int


# ---------------------------------------------------------------------------
# Campaigns and drafts
# ---------------------------------------------------------------------------

class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    objective: str = Field(default="", max_length=2000)
    tone: Literal["professional", "friendly", "direct", "consultative"] = "professional"
    email_length: Literal["short", "medium"] = "medium"
    scoring_profile_id: uuid.UUID | None = None
    sender_name: str = Field(default="", max_length=200)
    sender_title: str = Field(default="", max_length=200)


class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    objective: str | None = Field(default=None, max_length=2000)
    tone: Literal["professional", "friendly", "direct", "consultative"] | None = None
    email_length: Literal["short", "medium"] | None = None
    sender_name: str | None = Field(default=None, max_length=200)
    sender_title: str | None = Field(default=None, max_length=200)
    status: Literal["active", "paused", "archived"] | None = None


class CampaignOut(ORMModel):
    id: uuid.UUID
    name: str
    objective: str
    tone: str
    email_length: str
    scoring_profile_id: uuid.UUID | None = None
    sender_name: str
    sender_title: str
    status: str
    created_at: datetime
    updated_at: datetime


class DraftVersionOut(ORMModel):
    id: uuid.UUID
    version: int
    subject: str
    body: str
    cta: str
    generation_method: str
    note: str | None = None
    created_at: datetime


class DeliveryOut(ORMModel):
    id: uuid.UUID
    draft_id: uuid.UUID
    provider: str
    provider_message_id: str | None = None
    recipient: str
    approved_version: int
    attempt: int
    status: str
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class DraftOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    campaign_id: uuid.UUID
    subject: str
    body: str
    cta: str
    status: str
    generation_method: str
    generation_metadata: dict[str, Any] | None = None
    version: int
    approved_version: int | None = None
    approved_subject: str | None = None
    approved_body: str | None = None
    approved_cta: str | None = None
    approved_at: datetime | None = None
    rejected_at: datetime | None = None
    sent_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    lead_name: str = ""
    lead_email: str | None = None
    lead_title: str | None = None
    company_name: str = ""
    score: int | None = None
    priority: str | None = None
    versions: list[DraftVersionOut] = []
    deliveries: list[DeliveryOut] = []


class DraftUpdate(BaseModel):
    subject: str | None = Field(default=None, min_length=1, max_length=500)
    body: str | None = Field(default=None, min_length=1, max_length=10000)
    cta: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def at_least_one(self) -> "DraftUpdate":
        if self.subject is None and self.body is None and self.cta is None:
            raise ValueError("Provide at least one field to update")
        return self


class RejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class BulkApproveRequest(BaseModel):
    draft_ids: list[uuid.UUID] | None = None
    all_pending: bool = False
    campaign_id: uuid.UUID | None = None


class BulkApproveResponse(BaseModel):
    approved: int
    skipped: int
    pending_remaining: int


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------

class WorkflowStepOut(ORMModel):
    id: uuid.UUID
    name: str
    status: str
    attempt: int
    max_attempts: int
    input_metadata: dict[str, Any] | None = None
    output_metadata: dict[str, Any] | None = None
    retry_history: list[Any] | None = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None


class WorkflowOut(ORMModel):
    id: uuid.UUID
    workflow_type: str
    status: str
    current_step: str | None = None
    idempotency_key: str | None = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None
    created_at: datetime
    steps: list[WorkflowStepOut] = []


class WorkflowSummaryOut(ORMModel):
    id: uuid.UUID
    workflow_type: str
    status: str
    current_step: str | None = None
    idempotency_key: str | None = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# Analytics, integrations, audit
# ---------------------------------------------------------------------------

class LabelCount(BaseModel):
    label: str
    count: int


class AnalyticsSummary(BaseModel):
    total_leads: int
    total_companies: int
    enriched_companies: int
    unscored_leads: int
    average_score: float | None
    priority_distribution: list[LabelCount]
    draft_status_counts: list[LabelCount]
    delivery_status_counts: list[LabelCount]
    workflow_status_counts: list[LabelCount]
    industry_distribution: list[LabelCount]
    country_distribution: list[LabelCount]
    score_histogram: list[LabelCount]
    funnel: dict[str, int]


class IntegrationStatus(BaseModel):
    category: str
    provider: str
    mode: str
    configured: bool
    status: str
    last_checked_at: datetime | None = None
    note: str = ""


class AuditLogOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID | None = None
    action: str
    entity_type: str
    entity_id: str | None = None
    details: dict[str, Any] | None = None
    created_at: datetime
