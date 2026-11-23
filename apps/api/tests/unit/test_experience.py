"""Unit tests for the four experience scopes and record selection (T016)."""

from datetime import date
from uuid import UUID

import pytest
from pydantic import TypeAdapter

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, DateSpec, EvidenceSpan
from app.modules.evaluation.duration import DurationConfig, calculate_duration
from app.modules.evaluation.experience import select_records
from app.modules.evaluation.rules import assess_fact
from app.modules.vacancies.criteria import (
    Criterion,
    IndustryConfig,
    IndustrySpecificExperienceCriterion,
    RoleConfig,
    RoleRelevantExperienceCriterion,
    ScopedSkillConfig,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
)
from app.modules.vacancies.criteria import (
    DurationConfig as CriteriaDurationConfig,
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
        evidence=[EvidenceSpan(block_id="b1", start=0, end=10, excerpt=title)],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )


@pytest.mark.parametrize(
    ("strategy", "scope"),
    [
        ("total_work_experience", {}),
        ("role_relevant_experience", {"accepted_roles": ["Data Analyst"]}),
        ("industry_specific_experience", {"accepted_industries": ["Healthcare"]}),
        ("skill_specific_experience", {"skill": "dbt"}),
    ],
)
@pytest.mark.parametrize(("end_month", "state", "points"), [
    ("2023-11", "partially_supported", 50),
    ("2023-12", "supported", 100),
])
def test_duration_scoring_threshold_with_overlap_and_excluded_work(
    strategy: str, scope: dict, end_month: str, state: str, points: int
) -> None:
    criterion = TypeAdapter(Criterion).validate_python({
        "id": FIXED_CRITERION_ID, "name": "Relevant experience", "priority": "mandatory",
        "weight": 100, "evaluation_strategy": strategy,
        "evaluation_config": {
            "minimum_months": 12, "accepted_work_types": ["full_time", "part_time", "contract"],
            "duration_policy_version": "calendar_month_union_v1", **scope,
        },
    })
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
    assessed = assess_fact(criterion, records, date(2024, 1, 1))
    assert assessed.state == state
    assert assessed.points == points


def test_four_nonoverlapping_role_fixtures():
    # Four non-overlapping roles:
    # 1. Retail assistant: 24 months (2018-01 to 2019-12)
    # 2. Software development intern: 6 months (2020-01 to 2020-06)
    # 3. Junior developer: 12 months (2020-07 to 2021-06)
    # 4. Software developer: 24 months (2021-07 to 2023-06)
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

    # General experience excluding internships: 60 months
    crit_general_no_intern = TotalWorkExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="General work experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="total_work_experience",
        evaluation_config=CriteriaDurationConfig(
            minimum_months=60,
            accepted_work_types=["full_time", "part_time"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    records_gen_no_intern = select_records(attributes, crit_general_no_intern)
    config_no_intern = DurationConfig(
        minimum_months=60, accepted_work_types=("full_time", "part_time")
    )
    res_gen_no_intern = calculate_duration(records_gen_no_intern, config_no_intern, as_of)
    assert res_gen_no_intern.confirmed_months == 60

    # General experience including internships: 66 months
    crit_general_intern = TotalWorkExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="General work experience with internships",
        priority="mandatory",
        weight=100,
        evaluation_strategy="total_work_experience",
        evaluation_config=CriteriaDurationConfig(
            minimum_months=60,
            accepted_work_types=["full_time", "part_time", "internship"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    records_gen_intern = select_records(attributes, crit_general_intern)
    config_intern = DurationConfig(
        minimum_months=60, accepted_work_types=("full_time", "part_time", "internship")
    )
    res_gen_intern = calculate_duration(records_gen_intern, config_intern, as_of)
    assert res_gen_intern.confirmed_months == 66

    # Role-relevant software development excluding internships: 36 months (r3 + r4)
    crit_role_no_intern = RoleRelevantExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Software Development Experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=36,
            accepted_work_types=["full_time", "part_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["software developer"],
        ),
    )
    records_role_no_intern = select_records(attributes, crit_role_no_intern)
    res_role_no_intern = calculate_duration(records_role_no_intern, config_no_intern, as_of)
    assert res_role_no_intern.confirmed_months == 36

    # Role-relevant software development including internships: 42 months (r2 + r3 + r4)
    crit_role_intern = RoleRelevantExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Software Development Experience with internships",
        priority="mandatory",
        weight=100,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=36,
            accepted_work_types=["full_time", "part_time", "internship"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["software developer"],
        ),
    )
    records_role_intern = select_records(attributes, crit_role_intern)
    res_role_intern = calculate_duration(records_role_intern, config_intern, as_of)
    assert res_role_intern.confirmed_months == 42


def test_industry_specific_experience_scope():
    r1 = employment_attr(
        "11111111-1111-1111-1111-111111111111",
        "Trader",
        "full_time",
        "2020-01",
        "2021-12",
        industry="Financial Services",
    )
    r2 = employment_attr(
        "22222222-2222-2222-2222-222222222222",
        "DevOps Engineer",
        "full_time",
        "2022-01",
        "2022-12",
        industry="Healthcare",
    )
    crit = IndustrySpecificExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Fintech experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="industry_specific_experience",
        evaluation_config=IndustryConfig(
            minimum_months=24,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_industries=["financial services"],
        ),
    )
    records = select_records([r1, r2], crit)
    config = DurationConfig(minimum_months=24, accepted_work_types=("full_time",))
    res = calculate_duration(records, config, date(2025, 1, 1))
    assert res.confirmed_months == 24
    assert "11111111-1111-1111-1111-111111111111" in res.included_ids
    assert "22222222-2222-2222-2222-222222222222" in res.excluded_ids


def test_skill_specific_experience_scope():
    r1 = employment_attr(
        "11111111-1111-1111-1111-111111111111",
        "Backend Developer",
        "full_time",
        "2020-01",
        "2020-12",
        skills=["PostgreSQL", "Go"],
    )
    r2 = employment_attr(
        "22222222-2222-2222-2222-222222222222",
        "Frontend Developer",
        "full_time",
        "2021-01",
        "2021-12",
        skills=["React", "TypeScript"],
    )
    crit = SkillSpecificExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Postgres experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_specific_experience",
        evaluation_config=ScopedSkillConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            skill="postgres",
        ),
    )
    records = select_records([r1, r2], crit)
    config = DurationConfig(minimum_months=12, accepted_work_types=("full_time",))
    res = calculate_duration(records, config, date(2025, 1, 1))
    assert res.confirmed_months == 12
    assert "11111111-1111-1111-1111-111111111111" in res.included_ids
    assert "22222222-2222-2222-2222-222222222222" in res.excluded_ids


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
    crit = TotalWorkExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="General work",
        priority="mandatory",
        weight=100,
        evaluation_strategy="total_work_experience",
        evaluation_config=CriteriaDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    records = select_records([proj], crit)
    assert len(records) == 0


def test_work_type_none_coercion_routes_to_unresolved():
    """ISSUE-009: When facts has work_type: None, it coerces to 'unknown' and routes to unresolved_ids."""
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
    crit = TotalWorkExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="General work",
        priority="mandatory",
        weight=100,
        evaluation_strategy="total_work_experience",
        evaluation_config=CriteriaDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time", "contract"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    records = select_records([attr], crit)
    assert len(records) == 1
    assert records[0].work_type == "unknown"

    config = DurationConfig(minimum_months=12, accepted_work_types=("full_time", "contract"))
    res = calculate_duration(records, config, date(2025, 1, 1))
    assert "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa" in res.unresolved_ids
    assert "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa" not in res.excluded_ids
    assert res.reasons["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"] == "unknown_work_type"


def test_null_facts_parsing_does_not_crash():
    """ISSUE-018: Null/None values in facts dictionary should be parsed safely."""
    attr = ReviewedAttributeRead(
        id=UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
        kind="employment",
        facts={
            "title": None,
            "work_type": None,
            "role_labels": None,
            "skills": None,
            "industry": None,
            "start_date": None,
            "end_date": None,
            "ongoing": None,
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=5, excerpt="Title")],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    role_crit = RoleRelevantExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Developer role",
        priority="mandatory",
        weight=100,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["software developer"],
        ),
    )
    records = select_records([attr], role_crit)
    assert len(records) == 1
    assert records[0].relevance == "exclude"

    skill_crit = SkillSpecificExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Python experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_specific_experience",
        evaluation_config=ScopedSkillConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            skill="Python",
        ),
    )
    records_skill = select_records([attr], skill_crit)
    assert len(records_skill) == 1
    assert records_skill[0].relevance == "exclude"


def test_facts_with_none_elements_in_lists():
    """ISSUE-018: Lists containing None elements in facts should not raise TypeError."""
    attr = ReviewedAttributeRead(
        id=UUID("cccccccc-cccc-cccc-cccc-cccccccccccc"),
        kind="employment",
        facts={
            "title": "Software Developer",
            "work_type": "full_time",
            "role_labels": [None, "software developer"],
            "skills": [None, "Python"],
            "start_date": {"value": "2022-01", "precision": "month"},
            "end_date": {"value": "2022-12", "precision": "month"},
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=8, excerpt="Software")],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    role_crit = RoleRelevantExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Developer role",
        priority="mandatory",
        weight=100,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["software developer"],
        ),
    )
    records = select_records([attr], role_crit)
    assert len(records) == 1
    assert records[0].relevance == "include"

    skill_crit = SkillSpecificExperienceCriterion(
        id=FIXED_CRITERION_ID,
        name="Python experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_specific_experience",
        evaluation_config=ScopedSkillConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            skill="Python",
        ),
    )
    records_skill = select_records([attr], skill_crit)
    assert len(records_skill) == 1
    assert records_skill[0].relevance == "include"
