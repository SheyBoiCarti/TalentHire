"""T017 evaluation request, response, and receipt schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.evaluation.scoring import CompatibilityKey


class EvaluationMetricsRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessed_match: str | None = None
    demonstrated_match: str | None = None
    coverage: int
    mandatory_unresolved: bool
    coverage_review: bool


class EvaluationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    application_id: UUID
    profile_version_id: UUID
    criteria_version_id: UUID
    embedding_generation_id: UUID
    fingerprint: str
    compatibility_key: CompatibilityKey
    as_of_date: date
    current: bool
    results: dict[str, Any]
    metrics: EvaluationMetricsRead
    created_at: datetime


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of_date: date | None = None


class EvaluateBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_ids: list[UUID] = Field(..., min_length=1, max_length=100)
    as_of_date: date | None = None


class EvaluateReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: UUID
    status: Literal["queued", "completed", "rejected"]
    job_id: UUID | None = None
    evaluation_id: UUID | None = None
    error: str | None = None


class EvaluateBatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receipts: list[EvaluateReceipt]
