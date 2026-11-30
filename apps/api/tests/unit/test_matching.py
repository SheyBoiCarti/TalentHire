"""Unit tests for consolidated evaluation matching utilities (DUP-003)."""

from uuid import UUID

import pytest

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.matching import (
    canonical_skill,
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


def test_matches_skill_excludes_semantic_only_hit():
    attr_semantic = make_attr("skill", {"name": "Relational DBs", "semantic_only": True})
    assert not matches_skill("sql", attr_semantic)
    assert not matches_skill("Relational DBs", attr_semantic)


def test_matches_skill_rejects_non_skill_without_semantic():
    attr_emp = make_attr("employment", {"title": "Software Engineer"})
    assert not matches_skill("software engineer", attr_emp)
