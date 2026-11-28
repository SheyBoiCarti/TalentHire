"""Recruiter-facing ranking and evidence responses."""

from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from app.modules.documents.schema import EvidenceSpan
from app.modules.documents.schemas import SourceBlockDTO

RankingState = Literal[
    "ranked",
    "insufficient",
    "processing",
    "needs_file",
    "extraction_failed",
    "awaiting_criteria",
    "no_cv",
]
CriterionState = Literal[
    "supported",
    "partially_supported",
    "contradicted",
    "not_demonstrated",
    "needs_review",
    "conflicting_evidence",
]


class RankingCounts(BaseModel):
    ranked: int = 0
    insufficient: int = 0
    processing: int = 0
    needs_file: int = 0
    extraction_failed: int = 0
    awaiting_criteria: int = 0
    no_cv: int = 0


class RankedApplicant(BaseModel):
    application_id: UUID
    candidate_id: UUID
    name: str
    rank: int | None
    score: float | None
    required_gaps: list[str]
    state: RankingState
    shortlisted: bool
    latest_note: str | None
    filename: str | None
    error: str | None
    job_id: UUID | None


class RejectedUpload(BaseModel):
    batch_id: UUID
    ordinal: int
    filename: str
    error: str | None


class RankingPage(BaseModel):
    applicants: list[RankedApplicant]
    rejected_uploads: list[RejectedUpload]
    counts: RankingCounts
    active_criteria: int | None
    displayed_criteria: int | None
    scoring_version: str | None
    in_progress: bool
    total_matching: int


class RankedCriterion(BaseModel):
    criterion_id: UUID
    name: str
    priority: str
    maximum_points: int
    earned_points: float
    state: CriterionState
    reason: str
    reason_code: str
    facts: dict[str, Any]
    citations: list[EvidenceSpan]


class MatchDocument(BaseModel):
    id: UUID
    filename: str
    media_type: str
    blocks: list[SourceBlockDTO]


class MatchDetail(BaseModel):
    application_id: UUID
    candidate_id: UUID
    name: str
    shortlisted: bool
    profile_id: UUID | None
    correction_profile_id: UUID | None
    criteria_version: int | None
    scoring_version: str | None
    as_of_date: date | None
    score: float | None
    criteria: list[RankedCriterion]
    document: MatchDocument | None


class MatchStatus(BaseModel):
    profile_id: UUID | None
    correction_profile_id: UUID | None
    criteria_version: int | None
    scoring_version: str | None
    shortlisted: bool
    review_count: int
    pending: bool
