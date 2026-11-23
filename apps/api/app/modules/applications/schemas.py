"""T007/T018 application wire DTOs; no fabricated score or evaluation state."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.jobs.schemas import JobRead
from app.modules.evaluation.schemas import EvaluationRead


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shortlisted: bool | None = None
    note: str = Field(default="", max_length=10000)
    reason: str = Field(default="", max_length=2000)


class ReviewRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    application_id: UUID
    shortlisted: bool | None
    note: str
    reason: str
    created_at: datetime


class ReviewSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shortlisted: bool | None = None
    latest_note: str | None = None
    latest_reason: str | None = None
    updated_at: datetime | None = None


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: UUID


class ApplicationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    vacancy_id: UUID
    candidate_id: UUID
    revision: int
    desired_input_revision: int
    current_evaluation_id: UUID | None
    candidate_display_name: str
    profile_id: UUID | None = None
    profile_status: str
    indexed_evidence_count: int | None = None
    index_status: str
    current_evaluation: EvaluationRead | None = None
    latest_historical_evaluation: EvaluationRead | None = None
    latest_job: JobRead | None = None
    review_summary: ReviewSummary | None = None
    created_at: datetime


class ApplicationList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ApplicationRead]
    next_cursor: str | None
