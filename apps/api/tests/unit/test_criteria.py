"""Typed criteria: 3 consolidated strategies, total weights, strict integers, and legacy translation."""

import uuid

import pytest
from pydantic import ValidationError

from app.modules.vacancies.criteria import (
    CriterionSet,
    ExperienceDurationConfig,
    RequirementEvidenceConfig,
    parse_stored_criteria,
    validate_criteria,
)

SQL_ID = "00000000-0000-0000-0000-000000000001"


def criterion(**overrides):
    value = {
        "id": SQL_ID,
        "name": "SQL",
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "SQL"},
        "priority": "mandatory",
        "weight": 100,
    }
    value.update(overrides)
    return value


def duration_config(**overrides):
    value = {
        "minimum_months": 36,
        "scope_description": "",
        "accepted_work_types": ["full_time", "part_time", "contract"],
        "duration_policy_version": "calendar_month_union_v1",
    }
    value.update(overrides)
    return value


def test_valid_manual_single_skill_weight_100_passes():
    parsed = CriterionSet.model_validate({"criteria": [criterion()]}).criteria
    validated = validate_criteria(parsed)
    assert len(validated) == 1
    assert validated[0].weight == 100
    assert validated[0].evaluation_strategy == "skill_presence"


def test_optional_weight_and_total_are_enforced():
    raw = {
        "criteria": [
            criterion(priority="optional", weight=100),
        ]
    }
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(raw)


@pytest.mark.parametrize("weights", [[], [50], [50, 49], [50, 51], [60, 60]])
def test_wrong_active_totals_are_rejected(weights):
    criteria = [
        criterion(id=str(uuid.uuid4()), weight=weight) for weight in weights
    ]
    with pytest.raises(ValidationError):
        CriterionSet.model_validate({"criteria": criteria})


@pytest.mark.parametrize("weight", [True, 100.0, 99.5, -100])
def test_bool_and_float_weights_are_rejected(weight):
    with pytest.raises(ValidationError):
        CriterionSet.model_validate({"criteria": [criterion(weight=weight)]})


def test_zero_weight_mandatory_is_rejected():
    raw = {
        "criteria": [
            criterion(weight=0),
            criterion(id=str(uuid.uuid4()), weight=100),
        ]
    }
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(raw)


def test_optional_must_have_zero_weight():
    raw = {
        "criteria": [
            criterion(),
            criterion(id=str(uuid.uuid4()), priority="optional", weight=10),
        ]
    }
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(raw)


def test_compound_and_legacy_discriminators_are_rejected_on_write():
    for strategy in (
        "skill_presence_and_context",
        "relevant_experience",
        "unknown_strategy",
        "skill_context",
        "work_evidence",
        "qualification",
        "certification",
        "total_work_experience",
        "role_relevant_experience",
        "industry_specific_experience",
        "skill_specific_experience",
    ):
        with pytest.raises(ValidationError):
            CriterionSet.model_validate({"criteria": [criterion(evaluation_strategy=strategy)]})


def test_duplicate_criterion_ids_are_rejected():
    raw = {"criteria": [criterion(), criterion(id=SQL_ID)]}
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(raw)


@pytest.mark.parametrize(
    "config",
    [
        duration_config(accepted_work_types=["unknown"]),
        duration_config(accepted_work_types=["full_time", "unpaid_trial"]),
        duration_config(minimum_months=-1),
        duration_config(minimum_months=36.5),
        duration_config(minimum_months=True),
        duration_config(minimum_months=36.0),
        duration_config(duration_policy_version="years_v1"),
    ],
)
def test_duration_config_is_typed(config):
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(
            {
                "criteria": [
                    criterion(
                        evaluation_strategy="experience_duration",
                        evaluation_config=config,
                    )
                ]
            }
        )


def test_experience_duration_defaults_to_all_work_types_and_optional_scope():
    parsed = CriterionSet.model_validate(
        {
            "criteria": [
                criterion(
                    evaluation_strategy="experience_duration",
                    evaluation_config={"minimum_months": 24},
                )
            ]
        }
    )
    cfg = parsed.criteria[0].evaluation_config
    assert isinstance(cfg, ExperienceDurationConfig)
    assert cfg.minimum_months == 24
    assert cfg.scope_description == ""
    assert cfg.accepted_work_types == []
    assert cfg.duration_policy_version == "calendar_month_union_v1"


@pytest.mark.parametrize("kind", ["work", "credential", "general"])
def test_requirement_evidence_supports_intents_and_requires_non_empty_text(kind):
    for bad in ({}, {"requirement": ""}, {"requirement": "   "}, {"requirement": "OK", "kind": "other"}):
        with pytest.raises(ValidationError):
            CriterionSet.model_validate(
                {
                    "criteria": [
                        criterion(evaluation_strategy="requirement_evidence", evaluation_config=bad)
                    ]
                }
            )
    parsed = CriterionSet.model_validate(
        {
            "criteria": [
                criterion(
                    evaluation_strategy="requirement_evidence",
                    evaluation_config={
                        "requirement": "Bachelor's degree in Computer Science",
                        "kind": kind,
                    },
                )
            ]
        }
    )
    cfg = parsed.criteria[0].evaluation_config
    assert isinstance(cfg, RequirementEvidenceConfig)
    assert cfg.kind == kind


def test_parse_stored_criteria_translates_all_legacy_nine_strategies():
    legacy = [
        {
            "id": str(uuid.uuid4()),
            "name": "SQL",
            "priority": "mandatory",
            "weight": 10,
            "evaluation_strategy": "skill_presence",
            "evaluation_config": {"skill": "SQL"},
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Python context",
            "priority": "mandatory",
            "weight": 15,
            "evaluation_strategy": "skill_context",
            "evaluation_config": {"skill": "Python", "evidence_terms": [["production"]]},
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Backend APIs",
            "priority": "mandatory",
            "weight": 15,
            "evaluation_strategy": "work_evidence",
            "evaluation_config": {"requirement": "Built backend APIs"},
        },
        {
            "id": str(uuid.uuid4()),
            "name": "CS Degree",
            "priority": "mandatory",
            "weight": 10,
            "evaluation_strategy": "qualification",
            "evaluation_config": {"accepted_names": ["Computer Science"]},
        },
        {
            "id": str(uuid.uuid4()),
            "name": "AWS Cert",
            "priority": "preferred",
            "weight": 10,
            "evaluation_strategy": "certification",
            "evaluation_config": {"accepted_names": ["AWS Certified"]},
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Total exp",
            "priority": "preferred",
            "weight": 10,
            "evaluation_strategy": "total_work_experience",
            "evaluation_config": {
                "minimum_months": 24,
                "accepted_work_types": ["full_time"],
                "duration_policy_version": "calendar_month_union_v1",
            },
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Role exp",
            "priority": "preferred",
            "weight": 10,
            "evaluation_strategy": "role_relevant_experience",
            "evaluation_config": {
                "minimum_months": 24,
                "accepted_work_types": ["full_time"],
                "duration_policy_version": "calendar_month_union_v1",
                "accepted_roles": ["Backend Engineer"],
            },
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Industry exp",
            "priority": "preferred",
            "weight": 10,
            "evaluation_strategy": "industry_specific_experience",
            "evaluation_config": {
                "minimum_months": 12,
                "accepted_work_types": ["full_time"],
                "duration_policy_version": "calendar_month_union_v1",
                "accepted_industries": ["FinTech"],
            },
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Skill exp",
            "priority": "preferred",
            "weight": 10,
            "evaluation_strategy": "skill_specific_experience",
            "evaluation_config": {
                "minimum_months": 12,
                "accepted_work_types": ["full_time"],
                "duration_policy_version": "calendar_month_union_v1",
                "skill": "Python",
            },
        },
    ]
    translated = parse_stored_criteria(legacy)
    assert [c.evaluation_strategy for c in translated] == [
        "skill_presence",
        "requirement_evidence",
        "requirement_evidence",
        "requirement_evidence",
        "requirement_evidence",
        "experience_duration",
        "experience_duration",
        "experience_duration",
        "experience_duration",
    ]
    assert translated[1].evaluation_config.kind == "work"  # type: ignore[union-attr]
    assert translated[3].evaluation_config.kind == "credential"  # type: ignore[union-attr]
    assert translated[4].evaluation_config.kind == "credential"  # type: ignore[union-attr]
    assert translated[5].evaluation_config.scope_description == ""  # type: ignore[union-attr]
    assert "Backend Engineer" in translated[6].evaluation_config.scope_description  # type: ignore[union-attr]
    assert "FinTech" in translated[7].evaluation_config.scope_description  # type: ignore[union-attr]
    assert "Python" in translated[8].evaluation_config.scope_description  # type: ignore[union-attr]


def test_config_rejects_extra_fields():
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(
            {
                "criteria": [
                    criterion(
                        evaluation_config={"skill": "SQL", "untyped": "hidden weight"}
                    )
                ]
            }
        )
