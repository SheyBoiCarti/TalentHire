"""Unit tests for ReviewedAttributeRead.from_model and profile schemas."""

import uuid
from dataclasses import dataclass
from typing import Any

from app.modules.candidates.profile_schemas import (
    ReviewedAttributeRead,
    _is_facts_valid,
)
from app.modules.documents.schema import ClaimContext, EvidenceSpan


@dataclass
class DummyAttribute:
    id: uuid.UUID
    kind: str
    facts: dict[str, Any]
    evidence: list[Any]
    claim_context: Any
    confirmed: bool
    scoreable: bool
    unscoreable_reason: str | None = None


def test_from_model_scoreable_attribute():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="skill",
        facts={"name": "Python"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=10, excerpt="Python dev")],
        claim_context=ClaimContext(claim_type="contextual_evidence"),
        confirmed=True,
        scoreable=True,
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert result.id == attr_id
    assert result.kind == "skill"
    assert result.facts == {"name": "Python"}
    assert len(result.evidence) == 1
    assert result.evidence[0].block_id == "b1"
    assert result.claim_context.claim_type == "contextual_evidence"
    assert result.confirmed is True
    assert result.scoreable is True
    assert result.unscoreable_reason is None


def test_from_model_unscoreable_missing_evidence():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="skill",
        facts={"name": "Kubernetes"},
        evidence=[],
        claim_context=ClaimContext(),
        confirmed=True,
        scoreable=False,
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert result.scoreable is False
    assert result.unscoreable_reason == "missing_evidence"


def test_from_model_unscoreable_ambiguous_claim():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="skill",
        facts={"name": "AWS"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=5, excerpt="cloud")],
        claim_context=ClaimContext(claim_type="ambiguous"),
        confirmed=False,
        scoreable=False,
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert result.scoreable is False
    assert result.unscoreable_reason == "ambiguous_claim"


def test_from_model_unscoreable_invalid_facts():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="skill",
        facts={},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=5, excerpt="test")],
        claim_context=ClaimContext(claim_type="contextual_evidence"),
        confirmed=False,
        scoreable=False,
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert result.scoreable is False
    assert result.unscoreable_reason == "unsupported_facts"


def test_from_model_explicit_unscoreable_reason_override():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="skill",
        facts={"name": "Go"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=5, excerpt="test")],
        claim_context=ClaimContext(),
        confirmed=True,
        scoreable=False,
    )
    result = ReviewedAttributeRead.from_model(dummy, unscoreable_reason="custom_reason")
    assert result.scoreable is False
    assert result.unscoreable_reason == "custom_reason"


def test_from_model_with_dict_payloads():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="employment",
        facts={"title": "Backend Engineer", "employer": "Tech Corp"},
        evidence=[{"block_id": "b2", "start": 10, "end": 30, "excerpt": "Backend Engineer at Tech Corp"}],
        claim_context={"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
        confirmed=True,
        scoreable=True,
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert result.id == attr_id
    assert result.kind == "employment"
    assert result.evidence[0].block_id == "b2"
    assert result.claim_context.responsibility == "individual"
    assert result.scoreable is True


def test_is_facts_valid():
    assert _is_facts_valid("skill", {"name": "Python"}) is True
    assert _is_facts_valid("skill", {"name": ""}) is False
    assert _is_facts_valid("skill", {}) is False
    assert _is_facts_valid("skill", None) is False

    assert _is_facts_valid("employment", {"title": "Dev"}) is True
    assert _is_facts_valid("employment", {"employer": "Company"}) is True
    assert _is_facts_valid("employment", {"skills": ["Python"]}) is True
    assert _is_facts_valid("employment", {}) is False

    assert _is_facts_valid("education", {"institution": "MIT"}) is True
    assert _is_facts_valid("education", {"degree": "BSc"}) is True
    assert _is_facts_valid("education", {"field_of_study": "CS"}) is True
    assert _is_facts_valid("education", {}) is False

    assert _is_facts_valid("certification", {"name": "CKA"}) is True
    assert _is_facts_valid("certification", {}) is False

    assert _is_facts_valid("project", {"name": "TalentVector"}) is True
    assert _is_facts_valid("project", {}) is False

    assert _is_facts_valid("achievement", {"title": "Best Paper"}) is True
    assert _is_facts_valid("achievement", {"description": "Won award"}) is True
    assert _is_facts_valid("achievement", {}) is False
    assert _is_facts_valid("unknown_kind", {"key": "val"}) is False


def test_from_model_plain_dict_scoreable():
    raw_uuid = str(uuid.uuid4())
    attr_dict = {
        "id": raw_uuid,
        "kind": "skill",
        "facts": {"name": "Python"},
        "evidence": [{"block_id": "b1", "start": 0, "end": 10, "excerpt": "Python dev"}],
        "claim_context": {"claim_type": "contextual_evidence"},
        "confirmed": True,
        "scoreable": True,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert isinstance(result.id, uuid.UUID)
    assert result.id == uuid.UUID(raw_uuid)
    assert result.kind == "skill"
    assert result.facts == {"name": "Python"}
    assert len(result.evidence) == 1
    assert isinstance(result.evidence[0], EvidenceSpan)
    assert result.evidence[0].block_id == "b1"
    assert isinstance(result.claim_context, ClaimContext)
    assert result.claim_context.claim_type == "contextual_evidence"
    assert result.confirmed is True
    assert result.scoreable is True
    assert result.unscoreable_reason is None


def test_from_model_plain_dict_with_uuid_instance():
    attr_id = uuid.uuid4()
    attr_dict = {
        "id": attr_id,
        "kind": "skill",
        "facts": {"name": "TypeScript"},
        "evidence": [EvidenceSpan(block_id="b1", start=0, end=10, excerpt="TS")],
        "confirmed": False,
        "scoreable": True,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.id == attr_id
    assert result.scoreable is True
    assert result.unscoreable_reason is None


def test_from_model_plain_dict_unscoreable_missing_evidence():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "Kubernetes"},
        "evidence": [],
        "scoreable": False,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "missing_evidence"


def test_from_model_plain_dict_unscoreable_missing_evidence_key():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "Kubernetes"},
        "scoreable": False,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "missing_evidence"


def test_from_model_plain_dict_unscoreable_invalid_facts():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {},
        "evidence": [{"block_id": "b1", "start": 0, "end": 5, "excerpt": "test"}],
        "scoreable": False,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "unsupported_facts"


def test_from_model_plain_dict_unscoreable_ambiguous_claim():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "AWS"},
        "evidence": [{"block_id": "b1", "start": 0, "end": 5, "excerpt": "cloud"}],
        "claim_context": {"claim_type": "ambiguous"},
        "scoreable": False,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "ambiguous_claim"


def test_from_model_plain_dict_unscoreable_unsupported_claim():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "AWS"},
        "evidence": [{"block_id": "b1", "start": 0, "end": 5, "excerpt": "cloud"}],
        "claim_context": {"claim_type": "self_reported_claim"},
        "scoreable": False,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "unsupported_claim"


def test_from_model_plain_dict_unscoreable_with_dict_reason():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "AWS"},
        "evidence": [{"block_id": "b1", "start": 0, "end": 5, "excerpt": "cloud"}],
        "scoreable": False,
        "unscoreable_reason": "flagged_by_reviewer",
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "flagged_by_reviewer"


def test_from_model_plain_dict_unscoreable_parameter_override():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "AWS"},
        "evidence": [],
        "scoreable": False,
        "unscoreable_reason": "dict_reason",
    }
    result = ReviewedAttributeRead.from_model(attr_dict, unscoreable_reason="override_reason")
    assert result.scoreable is False
    assert result.unscoreable_reason == "override_reason"


def test_from_model_plain_dict_unscoreable_none_in_dict():
    attr_dict = {
        "id": str(uuid.uuid4()),
        "kind": "skill",
        "facts": {"name": "AWS"},
        "evidence": [],
        "scoreable": False,
        "unscoreable_reason": None,
    }
    result = ReviewedAttributeRead.from_model(attr_dict)
    assert result.scoreable is False
    assert result.unscoreable_reason == "missing_evidence"


def test_from_model_object_with_str_uuid():
    raw_uuid = str(uuid.uuid4())
    dummy = DummyAttribute(
        id=raw_uuid,  # type: ignore[arg-type]
        kind="skill",
        facts={"name": "Docker"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=6, excerpt="Docker")],
        claim_context=ClaimContext(),
        confirmed=True,
        scoreable=True,
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert isinstance(result.id, uuid.UUID)
    assert result.id == uuid.UUID(raw_uuid)


def test_from_model_object_with_attr_unscoreable_reason():
    attr_id = uuid.uuid4()
    dummy = DummyAttribute(
        id=attr_id,
        kind="skill",
        facts={"name": "Go"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=2, excerpt="Go")],
        claim_context=ClaimContext(),
        confirmed=False,
        scoreable=False,
        unscoreable_reason="object_custom_reason",
    )
    result = ReviewedAttributeRead.from_model(dummy)
    assert result.scoreable is False
    assert result.unscoreable_reason == "object_custom_reason"
