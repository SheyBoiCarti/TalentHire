"""Unit tests for experience_duration scopes, record selection, and unspecified work_type."""

from datetime import date
from uuid import UUID

import pytest

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, DateSpec, EvidenceSpan
from app.modules.evaluation.duration import DurationConfig, calculate_duration
from app.modules.evaluation.experience import select_records
from app.modules.evaluation.rules import assess_fact
from app.modules.vacancies.criteria import (
    ExperienceDurationConfig,
    ExperienceDurationCriterion,
)

FIXED_CRITERION_ID = UUID("00000000-0000-0000-0000-000000000001")


def employment_attr(
    attr_id: str,
    title: str,
    work_type: str,
    start_str: str,
    end_str: str,
    precision: str = "month",
    role_labels: list[str] | None = None,
    industry: str | None = None,
    skills: list[str] | None = None,
    ongoing: bool = False,
) -> ReviewedAttributeRead:
    return ReviewedAttributeRead(
        id=UUID(attr_id),
        kind="employment",
        facts={
            "title": title,
            "work_type": work_type,
            "start_date": DateSpec(value=start_str, precision=precision).model_dump(),  # type: ignore[arg-type]
            "end_date": DateSpec(value=end_str, precision=precision).model_dump(),  # type: ignore[arg-type]
            "ongoing": ongoing,
            "role_labels": role_labels or [],
            "industry": industry,
            "skills": skills or [],
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=len(title), excerpt=title)],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )


@pytest.mark.parametrize(("end_month", "state", "points"), [
    ("2023-11", "partially_supported", 50),
    ("2023-12", "supported", 100),
])
def test_duration_scoring_threshold_with_overlap_and_excluded_work(
    end_month: str, state: str, points: int
) -> None:
    criterion = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="Relevant experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            scope_description="Data Analyst in Healthcare",
            accepted_work_types=["full_time", "part_time", "contract"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    records = [
        employment_attr(
            "11111111-1111-1111-1111-111111111111", "Data Analyst", "part_time",
            "2023-01", "2023-07", industry="Healthcare", skills=["dbt"],
        ),
        employment_attr(
            "22222222-2222-2222-2222-222222222222", "Data Analyst", "contract",
            "2023-06", end_month, industry="Healthcare", skills=["dbt"],
        ),
        employment_attr(
            "33333333-3333-3333-3333-333333333333", "Data Analyst", "internship",
            "2022-01", "2022-12", industry="Healthcare", skills=["dbt"],
        ),
    ]
    scope_matches = {
        "11111111-1111-1111-1111-111111111111": "include",
        "22222222-2222-2222-2222-222222222222": "include",
        "33333333-3333-3333-3333-333333333333": "include",
    }
    assessed = assess_fact(
        criterion, records, date(2024, 1, 1), scope_matches=scope_matches  # type: ignore[arg-type]
    )
    assert assessed.state == state
    assert assessed.points == points


def test_four_nonoverlapping_role_fixtures():
    r1 = employment_attr(
        "11111111-1111-1111-1111-111111111111",
        "Retail Assistant",
        "full_time",
        "2018-01",
        "2019-12",
        role_labels=["sales", "retail"],
        industry="Retail",
    )
    r2 = employment_attr(
        "22222222-2222-2222-2222-222222222222",
        "Software Development Intern",
        "internship",
        "2020-01",
        "2020-06",
        role_labels=["software developer", "intern"],
        industry="Technology",
        skills=["Python"],
    )
    r3 = employment_attr(
        "33333333-3333-3333-3333-333333333333",
        "Junior Developer",
        "full_time",
        "2020-07",
        "2021-06",
        role_labels=["software developer", "junior engineer"],
        industry="Technology",
        skills=["Python", "SQL"],
    )
    r4 = employment_attr(
        "44444444-4444-4444-4444-444444444444",
        "Software Developer",
        "full_time",
        "2021-07",
        "2023-06",
        role_labels=["software developer", "software engineer"],
        industry="Technology",
        skills=["Python", "SQL", "Docker"],
    )

    attributes = [r1, r2, r3, r4]
    as_of = date(2025, 1, 1)

    # Unscoped experience excluding internships: 60 months
    crit_general_no_intern = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="General work experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=60,
            accepted_work_types=["full_time", "part_time"],
        ),
    )
    records_gen_no_intern = select_records(attributes, crit_general_no_intern)
    config_no_intern = DurationConfig(
        minimum_months=60, accepted_work_types=("full_time", "part_time")
    )
    res_gen_no_intern = calculate_duration(records_gen_no_intern, config_no_intern, as_of)
    assert res_gen_no_intern.confirmed_months == 60

    # Unscoped experience including all work types (default []): 66 months
    crit_general_all = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="General work experience with all types",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=60,
            accepted_work_types=[],
        ),
    )
    records_gen_all = select_records(attributes, crit_general_all)
    res_gen_all = calculate_duration(
        records_gen_all, DurationConfig(minimum_months=60, accepted_work_types=()), as_of
    )
    assert res_gen_all.confirmed_months == 66

    # AI-scoped software development excluding internships: 36 months (r3 + r4)
    crit_role_no_intern = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="Software Development Experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=36,
            scope_description="Software development",
            accepted_work_types=["full_time", "part_time"],
        ),
    )
    scope_matches = {
        "11111111-1111-1111-1111-111111111111": "exclude",
        "22222222-2222-2222-2222-222222222222": "include",
        "33333333-3333-3333-3333-333333333333": "include",
        "44444444-4444-4444-4444-444444444444": "include",
    }
    records_role_no_intern = select_records(
        attributes, crit_role_no_intern, scope_matches=scope_matches  # type: ignore[arg-type]
    )
    res_role_no_intern = calculate_duration(records_role_no_intern, config_no_intern, as_of)
    assert res_role_no_intern.confirmed_months == 36


def test_projects_and_education_never_employment():
    proj = ReviewedAttributeRead(
        id=UUID("55555555-5555-5555-5555-555555555555"),
        kind="project",
        facts={
            "title": "Side Project",
            "start_date": {"value": "2020-01", "precision": "month"},
            "end_date": {"value": "2022-12", "precision": "month"},
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=5, excerpt="Side")],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    crit = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="General work",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(minimum_months=12),
    )
    records = select_records([proj], crit)
    assert len(records) == 0


def test_unspecified_work_type_allowed_by_default_and_unresolved_when_restricted():
    """Unspecified work_type == 'unknown' is eligible by default unless restricted."""
    attr = ReviewedAttributeRead(
        id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        kind="employment",
        facts={
            "title": "Engineer",
            "work_type": None,
            "start_date": {"value": "2022-01", "precision": "month"},
            "end_date": {"value": "2022-12", "precision": "month"},
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=8, excerpt="Engineer")],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    crit_default = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="General work",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(minimum_months=12),
    )
    assessed_default = assess_fact(crit_default, [attr], date(2025, 1, 1))
    assert assessed_default.state == "supported"
    assert assessed_default.points == 100
    assert assessed_default.facts["confirmed_months"] == 12

    crit_restricted = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="Full-time or contract work",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time", "contract"],
        ),
    )
    records = select_records([attr], crit_restricted)
    assert len(records) == 1
    assert records[0].work_type == "unknown"

    config = DurationConfig(minimum_months=12, accepted_work_types=("full_time", "contract"))
    res = calculate_duration(records, config, date(2025, 1, 1))
    assert "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa" in res.unresolved_ids
    assert res.reasons["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"] == "unknown_work_type"
    assessed_restricted = assess_fact(crit_restricted, [attr], date(2025, 1, 1))
    assert assessed_restricted.state == "needs_review"
    assert assessed_restricted.reasons == ("threshold_uncertain",)


def test_scoped_experience_duration_requires_ai_when_scope_matches_none():
    attr = employment_attr(
        "11111111-1111-1111-1111-111111111111", "Backend Developer", "full_time", "2022-01", "2023-12"
    )
    crit = ExperienceDurationCriterion(
        id=FIXED_CRITERION_ID,
        name="Backend experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            scope_description="Backend software engineering",
        ),
    )
    assessed = assess_fact(crit, [attr], date(2025, 1, 1), scope_matches=None)
    assert assessed.state == "needs_review"
    assert assessed.reasons == ("ai_provider_required",)
