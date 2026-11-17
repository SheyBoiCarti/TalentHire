"""T006 typed criteria: total weights, strict integers and scoped parameters."""

import uuid

import pytest
from pydantic import ValidationError

from app.modules.vacancies.criteria import CredentialConfig, CriterionSet, validate_criteria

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


def test_compound_and_legacy_discriminators_are_rejected():
    for strategy in ("skill_presence_and_context", "relevant_experience", "unknown_strategy"):
        with pytest.raises(ValidationError):
            CriterionSet.model_validate({"criteria": [criterion(evaluation_strategy=strategy)]})


def test_duplicate_criterion_ids_are_rejected():
    raw = {"criteria": [criterion(), criterion(id=SQL_ID)]}
    with pytest.raises(ValidationError):
        CriterionSet.model_validate(raw)


@pytest.mark.parametrize(
    "config",
    [
        duration_config(accepted_work_types=[]),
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
                        evaluation_strategy="total_work_experience",
                        evaluation_config=config,
                    )
                ]
            }
        )


def test_scoped_duration_requires_scope_values():
    for strategy, key in (
        ("role_relevant_experience", "accepted_roles"),
        ("industry_specific_experience", "accepted_industries"),
        ("skill_specific_experience", "skill"),
    ):
        with pytest.raises(ValidationError):
            CriterionSet.model_validate(
                {
                    "criteria": [
                        criterion(
                            evaluation_strategy=strategy,
                            evaluation_config=duration_config(),
                        )
                    ]
                }
            )
        config = duration_config()
        config[key] = ["Inspector"] if key != "skill" else "SQL"
        parsed = CriterionSet.model_validate(
            {"criteria": [criterion(evaluation_strategy=strategy, evaluation_config=config)]}
        )
        assert parsed.criteria[0].evaluation_strategy == strategy


@pytest.mark.parametrize("strategy", ["qualification", "certification"])
def test_credential_strategies_require_accepted_names(strategy):
    for config in ({"accepted_names": []}, {"accepted_names": [""]}, {}):
        with pytest.raises(ValidationError):
            CriterionSet.model_validate(
                {
                    "criteria": [
                        criterion(evaluation_strategy=strategy, evaluation_config=config)
                    ]
                }
            )
    parsed = CriterionSet.model_validate(
        {
            "criteria": [
                criterion(
                    evaluation_strategy=strategy,
                    evaluation_config={"accepted_names": ["AWS Certified"]},
                )
            ]
        }
    )
    config = parsed.criteria[0].evaluation_config
    assert isinstance(config, CredentialConfig)
    assert config.accepted_names == ["AWS Certified"]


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
