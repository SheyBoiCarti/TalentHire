"""Automatic scoring rules preserve the distinction between contrary and unclear evidence."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.ranking_scoring import evaluate_cv
from app.modules.vacancies.criteria import CriterionSet


def _skill(name, anchor, text, *, context="self_reported_claim"):
    return ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": name},
        evidence=[EvidenceSpan(block_id=anchor, start=0, end=len(text), excerpt=text)],
        claim_context=ClaimContext(claim_type=context),
    )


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
    criteria = CriterionSet.model_validate({"criteria": [{
        "id": str(uuid4()), "name": "Python development", "priority": "mandatory", "weight": 100,
        "evaluation_strategy": "experience_duration",
        "evaluation_config": {
            "minimum_months": 36, "scope_description": "Python development",
            "accepted_work_types": ["full_time"],
        },
    }]}).criteria
    for source, expected in [(clear, Decimal(100)), (unclear, None)]:
        attr = attribute.model_copy(
            update={
                "evidence": [EvidenceSpan(block_id="p1", start=0, end=len(source), excerpt=source)],
            }
        )
        matches, _, total = evaluate_cv(
            criteria, [attr], {"p1": source}, date(2026, 1, 1),
            experience_scopes={str(criteria[0].id): {str(attr.id): "include"}},
        )
        assert total == expected
        assert matches[0]["citations"][0]["excerpt"] == source
        assert matches[0]["facts"]["confirmed_months"] == (36 if expected else 0)


def _frontend_criterion(strategy, **config):
    return CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "Frontend development",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": strategy,
            "evaluation_config": {"skill": "React", "alternative_skills": ["Angular"], **config},
        }],
    }).criteria


@pytest.mark.parametrize("react_text", ["I have no experience with React.", "Skills: React."])
def test_skill_alternatives_share_one_score(react_text):
    blocks = {"p1": react_text, "p2": "Skills: Angular."}
    attrs = [_skill("React", "p1", blocks["p1"]), _skill("Angular", "p2", blocks["p2"])]

    breakdown, gaps, total = evaluate_cv(
        _frontend_criterion("skill_presence"), attrs, blocks, date(2026, 1, 1)
    )

    assert total == Decimal(100)
    assert gaps == []
    assert len(breakdown) == 1
    assert breakdown[0]["earned_points"] == 100
    if react_text.startswith("I have no experience"):
        assert breakdown[0]["facts"]["matched_skills"] == ["angular"]
        assert breakdown[0]["citations"][0]["excerpt"] == blocks["p2"]
