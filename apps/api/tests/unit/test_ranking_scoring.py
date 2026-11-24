"""Automatic scoring rules preserve the distinction between contrary and unclear evidence."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.ranking_scoring import evaluate_cv
from app.modules.vacancies.criteria import CriterionSet


def _criteria():
    return CriterionSet.model_validate(
        {
            "criteria": [
                {
                    "id": str(uuid4()),
                    "name": "Automated testing",
                    "priority": "preferred",
                    "weight": 40,
                    "evaluation_strategy": "skill_context",
                    "evaluation_config": {
                        "skill": "Automated testing",
                        "evidence_terms": [["checkout"]],
                    },
                },
                {
                    "id": str(uuid4()),
                    "name": "Two years of Python",
                    "priority": "mandatory",
                    "weight": 60,
                    "evaluation_strategy": "skill_specific_experience",
                    "evaluation_config": {
                        "skill": "Python",
                        "minimum_months": 24,
                        "accepted_work_types": ["full_time"],
                        "duration_policy_version": "calendar_month_union_v1",
                    },
                },
            ]
        }
    ).criteria


def _skill(name, anchor, text, *, context="self_reported_claim"):
    return ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": name},
        evidence=[EvidenceSpan(block_id=anchor, start=0, end=len(text), excerpt=text)],
        claim_context=ClaimContext(claim_type=context),
    )


def test_undated_skill_leaves_duration_unassessed_and_cites_the_mention():
    testing = "I wrote automated tests for the checkout service."
    python = "Skills: Python."
    attrs = [
        _skill("automated testing", "pdf:p2:b1", testing, context="contextual_evidence"),
        _skill("Python", "pdf:p1:b1", python),
    ]
    breakdown, gaps, total = evaluate_cv(
        _criteria(),
        attrs,
        {"pdf:p1:b1": python, "pdf:p2:b1": testing},
        date(2026, 1, 1),
    )
    assert total == Decimal(40)
    assert [b["earned_points"] for b in breakdown] == [40, 0]
    assert breakdown[1]["state"] == "needs_review"
    assert breakdown[1]["citations"][0]["excerpt"] == python
    assert gaps == ["Two years of Python"]


def test_explicit_lack_of_experience_is_scored_zero_and_unrelated_text_stays_unassessed():
    text = "I have no experience with Python."
    matches, gaps, total = evaluate_cv(
        _criteria(),
        [_skill("Python", "pdf:p1:b1", text)],
        {"pdf:p1:b1": text},
        date(2026, 1, 1),
    )
    assert total == Decimal(0)
    assert matches[0]["citations"] == []
    assert matches[1]["state"] == "contradicted"
    assert matches[1]["citations"][0]["excerpt"] == text
    assert gaps == ["Two years of Python"]


def test_duration_uses_only_source_supported_scope_work_type_and_date_precision():
    clear = "Python Developer, Full-time, Jan 2022 – Dec 2024."
    unclear = "Developer, Python, 2022 – 2024."
    attribute = ReviewedAttributeRead(
        id=uuid4(),
        kind="employment",
        facts={
            "title": "Developer",
            "skills": ["Python"],
            "work_type": "full_time",
            "start_date": {"value": "2022-01", "precision": "month"},
            "end_date": {"value": "2024-12", "precision": "month"},
        },
    )
    for source, expected in [(clear, Decimal(60)), (unclear, None)]:
        attr = attribute.model_copy(
            update={
                "evidence": [EvidenceSpan(block_id="p1", start=0, end=len(source), excerpt=source)],
            }
        )
        matches, _, total = evaluate_cv(_criteria(), [attr], {"p1": source}, date(2026, 1, 1))
        assert total == expected
        assert matches[1]["citations"][0]["excerpt"] == source


def test_invalid_or_merely_similar_passages_never_earn_points():
    source = "Our team designed test schedules."
    unrelated = _skill("Automated testing", "p1", source, context="contextual_evidence")
    invented = _skill("Python", "p1", "Python experience")
    matches, _, total = evaluate_cv(
        _criteria(), [unrelated, invented], {"p1": source}, date(2026, 1, 1)
    )
    assert total is None
    assert all(match["earned_points"] == 0 for match in matches)
