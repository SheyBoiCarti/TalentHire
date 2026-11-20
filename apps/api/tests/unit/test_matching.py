"""Unit tests for consolidated evaluation matching utilities (DUP-003)."""

from uuid import UUID

import pytest

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.matching import (
    canonical_skill,
    matches_certification,
    matches_industry,
    matches_qualification,
    matches_role,
    matches_skill,
)

FIXED_ID = UUID("11111111-1111-1111-1111-111111111111")


def make_attr(kind: str, facts: dict) -> ReviewedAttributeRead:
    return ReviewedAttributeRead(
        id=FIXED_ID,
        kind=kind,  # type: ignore[arg-type]
        facts=facts,
        evidence=[EvidenceSpan(block_id="b1", start=0, end=5, excerpt="test")],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )


@pytest.mark.parametrize(
    "input_skill,expected",
    [
        ("postgres", "postgresql"),
        ("postgresql", "postgresql"),
        ("PostgreSQL", "postgresql"),
        ("  POSTGRES  ", "postgresql"),
        ("js", "javascript"),
        ("javascript", "javascript"),
        ("java", "java"),
        ("sql", "sql"),
        ("Python", "python"),
        ("  Docker  ", "docker"),
        ("", ""),
        ("   ", ""),
    ],
)
def test_canonical_skill(input_skill: str, expected: str):
    assert canonical_skill(input_skill) == expected


def test_matches_skill_exact_and_alias():
    attr_pg = make_attr("skill", {"name": "Postgres"})
    assert matches_skill("postgresql", attr_pg)
    assert matches_skill("postgres", attr_pg)
    assert not matches_skill("python", attr_pg)


def test_matches_skill_canonical_name_fallback():
    attr_canon = make_attr("skill", {"canonical_name": "javascript"})
    assert matches_skill("js", attr_canon)
    assert matches_skill("javascript", attr_canon)


def test_matches_skill_semantic_only_allows_match():
    """ISSUE-016: Semantic-only hits return True regardless of skill name difference."""
    attr_semantic = make_attr("skill", {"name": "Relational DBs", "semantic_only": True})
    assert matches_skill("sql", attr_semantic)
    assert matches_skill("python", attr_semantic)


def test_matches_skill_rejects_non_skill_without_semantic():
    attr_emp = make_attr("employment", {"title": "Software Engineer"})
    assert not matches_skill("software engineer", attr_emp)


def test_matches_qualification():
    attr_degree = make_attr("education", {"degree": "B.Sc.", "field_of_study": "Computer Science"})
    assert matches_qualification(["computer science", "software engineering"], attr_degree)
    assert not matches_qualification(["mathematics"], attr_degree)

    attr_cert = make_attr("certification", {"name": "AWS Certified Solutions Architect"})
    assert matches_qualification(["aws certified solutions architect"], attr_cert)

    attr_other = make_attr("project", {"name": "Computer Science Capstone"})
    assert not matches_qualification(["computer science"], attr_other)


def test_matches_certification():
    attr_cert = make_attr("certification", {"name": "CKA: Certified Kubernetes Administrator"})
    assert matches_certification(["cka: certified kubernetes administrator"], attr_cert)
    assert not matches_certification(["aws certified"], attr_cert)

    attr_edu = make_attr("education", {"name": "CKA"})
    assert not matches_certification(["cka"], attr_edu)


def test_matches_role():
    attr_title = make_attr("employment", {"title": "Senior Backend Developer"})
    assert matches_role(["senior backend developer", "backend engineer"], attr_title)

    attr_label = make_attr("employment", {"title": "Tech Lead", "role_labels": ["software developer", "team lead"]})
    assert matches_role(["software developer"], attr_label)

    # Safe handling of null in role_labels
    attr_null_labels = make_attr("employment", {"title": "Dev", "role_labels": [None, "backend engineer"]})
    assert matches_role(["backend engineer"], attr_null_labels)

    # Non-employment rejected
    attr_proj = make_attr("project", {"title": "Developer"})
    assert not matches_role(["developer"], attr_proj)


def test_matches_industry():
    attr_tech = make_attr("employment", {"industry": "Financial Technology"})
    assert matches_industry(["financial technology", "banking"], attr_tech)
    assert not matches_industry(["healthcare"], attr_tech)

    attr_non_emp = make_attr("education", {"industry": "Education"})
    assert not matches_industry(["education"], attr_non_emp)
