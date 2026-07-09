from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models import PlanTier


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    email: EmailStr
    upstream_base_url: str
    plan: PlanTier = PlanTier.FREE


class TenantOut(BaseModel):
    id: str
    name: str
    slug: str
    email: str
    upstream_base_url: str
    plan: PlanTier
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class APIKeyCreate(BaseModel):
    label: str = "default"
    rate_limit_per_minute: int = Field(default=60, ge=1, le=100_000)


class APIKeyOut(BaseModel):
    id: str
    key_prefix: str
    label: str
    rate_limit_per_minute: int
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class APIKeyCreatedOut(APIKeyOut):
    """Returned only once, at creation time — the plaintext key is never stored."""

    plaintext_key: str


class UsageSummaryOut(BaseModel):
    tenant_id: str
    api_key_id: str
    bucket_minute: str
    request_count: int
    error_count: int
    avg_latency_ms: float
