"""T017 evaluation request, response, and receipt schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.evaluation.scoring import CompatibilityKey

if TYPE_CHECKING:
    from app.modules.evaluation.models import Evaluation


class DurationResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    confirmed_months: int
    possible_months: int | None = None
    lower_count: int | None = None
    upper_count: int | None = None
    included_ids: list[str] = Field(default_factory=list)
    excluded_ids: list[str] = Field(default_factory=list)
    unresolved_ids: list[str] = Field(default_factory=list)
    reasons: dict[str, str] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    policy: str
    as_of_date: str
    material_conflict: bool | None = None
    material_uncertainty: bool | None = None


class CriterionResultRead(BaseModel):
    model_config = ConfigDict(extra="allow")

    criterion_id: str
    name: str
    evaluation_strategy: str
    priority: str
    weight: int
    state: str
    points: int | None
    reasons: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    facts: DurationResult | dict[str, Any] = Field(default_factory=dict)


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
    embedding_generation_id: UUID | None
    fingerprint: str
    compatibility_key: CompatibilityKey
    as_of_date: date
    current: bool
    results: dict[str, CriterionResultRead]
    metrics: EvaluationMetricsRead
    created_at: datetime

    @classmethod
    def from_model(cls, evaluation: Evaluation, *, current: bool) -> EvaluationRead:
        metrics = evaluation.metrics or {}
        return cls(
            id=evaluation.id,
            application_id=evaluation.application_id,
            profile_version_id=evaluation.profile_version_id,
            criteria_version_id=evaluation.criteria_version_id,
            embedding_generation_id=evaluation.embedding_generation_id,
            fingerprint=evaluation.fingerprint,
            compatibility_key=CompatibilityKey.model_validate(evaluation.compatibility_key),
            as_of_date=evaluation.as_of_date,
            current=current,
            results=evaluation.results,
            metrics=EvaluationMetricsRead(
                assessed_match=metrics.get("assessed_match"),
                demonstrated_match=metrics.get("demonstrated_match"),
                coverage=metrics.get("coverage", 0),
                mandatory_unresolved=metrics.get("mandatory_unresolved", False),
                coverage_review=metrics.get("coverage_review", False),
            ),
            created_at=evaluation.created_at,
        )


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
