"""Unit tests for skill aliasing and attribute rendering."""

import json
import uuid
from typing import Any

import pytest

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.retrieval.aliases import canonical_skill
from app.modules.retrieval.render import render_attribute


def test_registry_does_not_conflate_related_languages():
    assert canonical_skill(" PostgreSQL ") == canonical_skill("postgres")
    assert canonical_skill("Java") != canonical_skill("JavaScript")
    assert canonical_skill("postgres") == "postgresql"
    assert canonical_skill("PostgreSQL") == "postgresql"
    assert canonical_skill("js") == "javascript"
    assert canonical_skill("JavaScript") == "javascript"
    assert canonical_skill("sql") == "sql"
    assert canonical_skill("SQL") == "sql"


def test_canonical_skill_unknown_names():
    assert canonical_skill(" Python ") == "python"
    assert canonical_skill("React Native") == "react native"
    assert canonical_skill("Go") == "go"


def test_render_attribute_deterministic_json():
    attr = ReviewedAttributeRead(
        id=uuid.uuid4(),
        kind="skill",
        facts={"name": "PostgreSQL", "proficiency": "expert", "years_of_experience": 5.0},
        evidence=[
            EvidenceSpan(
                block_id="b1",
                start=0,
                end=20,
                excerpt="5 years of PostgreSQL experience",
            )
        ],
        claim_context=ClaimContext(
            claim_type="contextual_evidence",
            responsibility="individual",
            negated=False,
        ),
        confirmed=True,
        scoreable=True,
    )

    rendered1 = render_attribute(attr)
    rendered2 = render_attribute(attr)

    assert rendered1 == rendered2

    parsed = json.loads(rendered1)
    assert list(parsed.keys()) == ["context", "facts", "kind", "name"]
    assert parsed["kind"] == "skill"
    assert parsed["name"] == "postgresql"
    assert parsed["facts"]["canonical_name"] == "postgresql"
    assert parsed["facts"]["name"] == "PostgreSQL"
    assert parsed["facts"]["proficiency"] == "expert"
    assert parsed["facts"]["years_of_experience"] == 5.0
    assert parsed["context"] == {
        "claim_type": "contextual_evidence",
        "negated": False,
        "responsibility": "individual",
    }


def test_render_attribute_filters_identity_and_evidence():
    # Attribute containing forbidden fields in facts or extra data
    attr_dict = {
        "id": uuid.uuid4(),
        "kind": "employment",
        "facts": {
            "title": "Senior Engineer",
            "employer": "Acme Corp",
            "candidate_name": "John Doe",
            "email": "john@example.com",
            "phone": "+1234567890",
            "filename": "john_cv.pdf",
            "cv_text": "Complete CV text here...",
            "location": "New York",
        },
        "evidence": [
            {
                "block_id": "b1",
                "start": 0,
                "end": 50,
                "excerpt": "John Doe worked at Acme Corp",
            }
        ],
        "claim_context": {
            "claim_type": "contextual_evidence",
            "responsibility": "individual",
            "negated": False,
        },
        "scoreable": True,
    }

    rendered = render_attribute(attr_dict)
    parsed = json.loads(rendered)

    # Check that forbidden fields are excluded
    assert "candidate_name" not in parsed["facts"]
    assert "email" not in parsed["facts"]
    assert "phone" not in parsed["facts"]
    assert "filename" not in parsed["facts"]
    assert "cv_text" not in parsed["facts"]

    # Check allowed facts are preserved
    assert parsed["facts"]["title"] == "Senior Engineer"
    assert parsed["facts"]["employer"] == "Acme Corp"
    assert parsed["facts"]["location"] == "New York"
    assert parsed["kind"] == "employment"
    assert parsed["name"] == "Senior Engineer"

    # Raw string shouldn't contain the sensitive values
    assert "John Doe" not in rendered
    assert "john@example.com" not in rendered
    assert "john_cv.pdf" not in rendered


def test_render_attribute_requires_scoreable():
    attr = ReviewedAttributeRead(
        id=uuid.uuid4(),
        kind="skill",
        facts={"name": "PostgreSQL"},
        evidence=[],
        claim_context=ClaimContext(),
        confirmed=False,
        scoreable=False,
    )

    with pytest.raises(ValueError, match="Cannot render unscoreable attribute"):
        render_attribute(attr)


@pytest.mark.parametrize(
    ("kind", "facts", "expected_name"),
    [
        (
            "skill",
            {"name": "Python", "category": None, "proficiency": None, "years_of_experience": None},
            "python",
        ),
        (
            "employment",
            {
                "title": "Backend Engineer",
                "employer": "Acme",
                "work_type": None,
                "start_date": None,
                "end_date": None,
                "ongoing": None,
                "industry": None,
                "role_labels": None,
                "skills": None,
                "location": None,
                "description": None,
            },
            "Backend Engineer",
        ),
        (
            "education",
            {
                "institution": "MIT",
                "degree": "BSc",
                "field_of_study": None,
                "start_date": None,
                "end_date": None,
                "grade": None,
            },
            "BSc",
        ),
        (
            "certification",
            {
                "name": "AWS Solutions Architect",
                "issuer": None,
                "issue_date": None,
                "expiry_date": None,
                "credential_id": None,
            },
            "AWS Solutions Architect",
        ),
        (
            "project",
            {
                "name": "TalentHire",
                "description": None,
                "role": None,
                "start_date": None,
                "end_date": None,
                "skills": None,
            },
            "TalentHire",
        ),
        (
            "achievement",
            {
                "title": "Top Performer",
                "description": None,
                "date": None,
                "issuer": None,
            },
            "Top Performer",
        ),
    ],
)
def test_render_attribute_with_null_context_and_null_facts(
    kind: str, facts: dict[str, Any], expected_name: str
) -> None:
    attr = {
        "id": uuid.uuid4(),
        "kind": kind,
        "facts": facts,
        "evidence": [],
        "claim_context": {"claim_type": None, "responsibility": None, "negated": None},
        "scoreable": True,
        "confirmed": True,
    }

    rendered = render_attribute(attr)
    assert "None" not in rendered

    parsed = json.loads(rendered)
    assert parsed["kind"] == kind
    assert parsed["name"] == expected_name
    assert parsed["context"] == {
        "claim_type": "self_reported_claim",
        "negated": False,
        "responsibility": "individual",
    }
    for v in parsed["facts"].values():
        assert v is not None
        assert v != "None"


@pytest.mark.parametrize(
    ("kind", "facts"),
    [
        ("skill", {"name": None, "category": None}),
        ("employment", {"title": None, "employer": None, "role": None}),
        ("education", {"degree": None, "field_of_study": None, "institution": None}),
        ("certification", {"name": None, "issuer": None}),
        ("project", {"name": None, "description": None}),
        ("achievement", {"title": None, "description": None}),
    ],
)
def test_render_attribute_with_all_null_facts(kind: str, facts: dict[str, Any]) -> None:
    attr = {
        "id": uuid.uuid4(),
        "kind": kind,
        "facts": facts,
        "evidence": [],
        "claim_context": {"claim_type": None, "responsibility": None},
        "scoreable": True,
        "confirmed": True,
    }

    rendered = render_attribute(attr)
    assert "None" not in rendered

    parsed = json.loads(rendered)
    assert parsed["context"]["claim_type"] == "self_reported_claim"
    assert parsed["context"]["responsibility"] == "individual"
    assert parsed["context"]["negated"] is False
    assert parsed["name"] == ""

