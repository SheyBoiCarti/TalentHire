"""T011 profile correction, review, and approval schemas."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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


def _is_facts_valid(kind: str, facts: Any) -> bool:
    if facts is None:
        return False
    if kind == "skill":
        name = getattr(facts, "name", None) or (
            facts.get("name") if isinstance(facts, dict) else None
        )
        return bool(name and str(name).strip())
    elif kind == "employment":
        title = getattr(facts, "title", None) or (
            facts.get("title") if isinstance(facts, dict) else None
        )
        employer = getattr(facts, "employer", None) or (
            facts.get("employer") if isinstance(facts, dict) else None
        )
        desc = getattr(facts, "description", None) or (
            facts.get("description") if isinstance(facts, dict) else None
        )
        skills = getattr(facts, "skills", None) or (
            facts.get("skills") if isinstance(facts, dict) else None
        )
        return bool(title or employer or desc or skills)
    elif kind == "education":
        inst = getattr(facts, "institution", None) or (
            facts.get("institution") if isinstance(facts, dict) else None
        )
        deg = getattr(facts, "degree", None) or (
            facts.get("degree") if isinstance(facts, dict) else None
        )
        field = getattr(facts, "field_of_study", None) or (
            facts.get("field_of_study") if isinstance(facts, dict) else None
        )
        return bool(inst or deg or field)
    elif kind in ("certification", "project"):
        name = getattr(facts, "name", None) or (
            facts.get("name") if isinstance(facts, dict) else None
        )
        return bool(name and str(name).strip())
    elif kind == "achievement":
        title = getattr(facts, "title", None) or (
            facts.get("title") if isinstance(facts, dict) else None
        )
        desc = getattr(facts, "description", None) or (
            facts.get("description") if isinstance(facts, dict) else None
        )
        return bool(title or desc)
    return False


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
    extraction_gaps: list[str] = Field(default_factory=list)

    @classmethod
    def from_model(
        cls,
        attr: Any,
        unscoreable_reason: str | None = None,
        extraction_gaps: Sequence[str] | None = None,
    ) -> ReviewedAttributeRead:
        raw_id = attr.get("id") if isinstance(attr, Mapping) else getattr(attr, "id", None)
        if isinstance(raw_id, str):
            try:
                attr_id: Any = UUID(raw_id)
            except ValueError:
                attr_id = raw_id
        else:
            attr_id = raw_id

        raw_kind: Any = attr.get("kind") if isinstance(attr, Mapping) else getattr(attr, "kind", None)
        kind: Any = getattr(raw_kind, "value", raw_kind)

        raw_facts = attr.get("facts") if isinstance(attr, Mapping) else getattr(attr, "facts", None)
        if isinstance(raw_facts, BaseModel):
            facts: dict[str, Any] = raw_facts.model_dump()
        elif isinstance(raw_facts, dict):
            facts = raw_facts
        elif isinstance(raw_facts, Mapping):
            facts = dict(raw_facts)
        elif raw_facts is None:
            facts = {}
        else:
            facts = raw_facts

        evidence_raw = (
            attr.get("evidence")
            if isinstance(attr, Mapping)
            else getattr(attr, "evidence", None)
        ) or []
        evidence_spans = [
            EvidenceSpan.model_validate(e) if isinstance(e, (dict, Mapping)) else e
            for e in evidence_raw
            if e is not None
        ]

        raw_ctx = (
            attr.get("claim_context")
            if isinstance(attr, Mapping)
            else getattr(attr, "claim_context", None)
        )
        if isinstance(raw_ctx, ClaimContext):
            claim_ctx = raw_ctx
        elif isinstance(raw_ctx, (dict, Mapping)):
            claim_ctx = ClaimContext.model_validate(
                {k: v for k, v in raw_ctx.items() if v is not None}
            )
        elif isinstance(raw_ctx, BaseModel):
            claim_ctx = ClaimContext.model_validate(raw_ctx.model_dump(exclude_none=True))
        elif raw_ctx is not None:
            claim_ctx = raw_ctx
        else:
            claim_ctx = ClaimContext()

        raw_confirmed = (
            attr.get("confirmed")
            if isinstance(attr, Mapping)
            else getattr(attr, "confirmed", False)
        )
        confirmed = bool(raw_confirmed)

        raw_scoreable = (
            attr.get("scoreable")
            if isinstance(attr, Mapping)
            else getattr(attr, "scoreable", False)
        )
        scoreable = bool(raw_scoreable)

        attr_reason = (
            attr.get("unscoreable_reason")
            if isinstance(attr, Mapping)
            else getattr(attr, "unscoreable_reason", None)
        )

        if scoreable:
            reason = None
        elif unscoreable_reason is not None:
            reason = unscoreable_reason
        elif attr_reason is not None:
            reason = attr_reason
        else:
            claim_type = (
                getattr(claim_ctx, "claim_type", None)
                or (claim_ctx.get("claim_type") if isinstance(claim_ctx, Mapping) else None)
            )
            if not evidence_spans:
                reason = "missing_evidence"
            elif not _is_facts_valid(str(kind or ""), facts):
                reason = "unsupported_facts"
            elif claim_type == "ambiguous":
                reason = "ambiguous_claim"
            else:
                reason = "unsupported_claim"

        attr_gaps = (
            attr.get("extraction_gaps")
            if isinstance(attr, Mapping)
            else getattr(attr, "extraction_gaps", None)
        )
        gaps = (
            [str(g) for g in extraction_gaps if g]
            if extraction_gaps is not None
            else ([str(g) for g in attr_gaps if g] if isinstance(attr_gaps, Sequence) and not isinstance(attr_gaps, (str, bytes)) else [])
        )

        return cls(
            id=attr_id,
            kind=kind,
            facts=facts,
            evidence=evidence_spans,
            claim_context=claim_ctx,
            confirmed=confirmed,
            scoreable=scoreable,
            unscoreable_reason=reason,
            extraction_gaps=gaps,
        )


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
