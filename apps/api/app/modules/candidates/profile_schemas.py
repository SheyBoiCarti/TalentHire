"""T011 profile correction, review, and approval schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.documents.schema import AttributeKind, ClaimContext, EvidenceSpan


class ReviewedAttributeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: AttributeKind
    facts: dict[str, Any]
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    claim_context: ClaimContext = Field(default_factory=ClaimContext)
    confirmed: bool = False


class ReviewedAttributeRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: AttributeKind
    facts: dict[str, Any]
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    claim_context: ClaimContext = Field(default_factory=ClaimContext)
    confirmed: bool = False
    scoreable: bool = False
    unscoreable_reason: str | None = None


class ProfileCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int
    reason: str = Field(..., min_length=1, max_length=2000)
    attributes: list[ReviewedAttributeInput]
    display_name: str | None = Field(default=None, max_length=200)


class ProfileApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int


class ProfileRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    candidate_id: UUID
    document_id: UUID
    ordinal: int
    revision: int
    status: Literal["draft", "approved"]
    index_state: Literal["not_configured", "pending", "ready", "failed"] = "not_configured"
    base_candidate_revision: int
    base_approved_profile_id: UUID | None = None
    pending_display_name: str | None = None
    provenance: dict[str, Any]
    created_at: datetime
    attributes: list[ReviewedAttributeRead] = Field(default_factory=list)
