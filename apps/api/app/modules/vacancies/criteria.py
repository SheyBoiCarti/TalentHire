"""Typed criteria, discriminated by strategy into explicit typed configs.

Only standard library and Pydantic are imported here: rules in later phases must
be able to import this module without FastAPI, SQLAlchemy or provider code.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, model_validator

WorkType = Literal[
    "full_time",
    "part_time",
    "contract",
    "freelance",
    "self_employed",
    "internship",
    "volunteer",
    "permanent",
]
Priority = Literal["mandatory", "preferred", "optional"]
RequirementEvidenceKind = Literal["work", "credential", "general"]

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
RequirementText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=21_000)
]
OptionalScopeText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=21_000)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SkillConfig(_Strict):
    skill: ShortText
    alternative_skills: list[ShortText] = Field(default_factory=list, max_length=10)

    @property
    def skill_options(self) -> tuple[str, ...]:
        return (self.skill, *self.alternative_skills)


class RequirementEvidenceConfig(_Strict):
    requirement: RequirementText
    kind: RequirementEvidenceKind = "work"


class ExperienceDurationConfig(_Strict):
    minimum_months: StrictInt = Field(ge=0, le=1200)
    scope_description: OptionalScopeText = ""
    accepted_work_types: Annotated[list[WorkType], Field(max_length=8)] = Field(
        default_factory=list
    )
    duration_policy_version: Literal["calendar_month_union_v1"] = "calendar_month_union_v1"


class _CriterionBase(_Strict):
    id: UUID
    name: ShortText
    priority: Priority
    weight: StrictInt = Field(ge=0, le=100)


class SkillPresenceCriterion(_CriterionBase):
    evaluation_strategy: Literal["skill_presence"]
    evaluation_config: SkillConfig


class RequirementEvidenceCriterion(_CriterionBase):
    evaluation_strategy: Literal["requirement_evidence"]
    evaluation_config: RequirementEvidenceConfig


class ExperienceDurationCriterion(_CriterionBase):
    evaluation_strategy: Literal["experience_duration"]
    evaluation_config: ExperienceDurationConfig


Criterion = Annotated[
    SkillPresenceCriterion | RequirementEvidenceCriterion | ExperienceDurationCriterion,
    Field(discriminator="evaluation_strategy"),
]


def criterion_variants(criterion: Criterion) -> tuple[Criterion, ...]:
    """Evaluate each accepted skill against the complete criterion on its own."""
    config = criterion.evaluation_config
    if not isinstance(config, SkillConfig) or not config.alternative_skills:
        return (criterion,)
    return tuple(
        criterion.model_copy(
            update={
                "evaluation_config": config.model_copy(
                    update={"skill": skill, "alternative_skills": []}
                ),
            }
        )
        for skill in config.skill_options
    )


def _legacy_options(config: dict[str, Any], field: str) -> list[str]:
    return [option for option in config.get(field, []) if isinstance(option, str)]


def _legacy_scope(strategy: str, config: dict[str, Any]) -> str:
    if strategy == "skill_specific_experience":
        skills = [config["skill"], *_legacy_options(config, "alternative_skills")]
        return f"Using {' or '.join(skills)}"
    if strategy == "role_relevant_experience":
        return f"Role: {' or '.join(_legacy_options(config, 'accepted_roles'))}"
    if strategy == "industry_specific_experience":
        return f"Industry: {' or '.join(_legacy_options(config, 'accepted_industries'))}"
    return ""


def normalize_legacy_criterion(raw: Any) -> Any:
    """Translate the evaluation fields of a saved criterion or suggestion."""
    if not isinstance(raw, dict) or not isinstance(config := raw.get("evaluation_config"), dict):
        return raw
    strategy = raw.get("evaluation_strategy")
    if strategy in (
        "total_work_experience", "role_relevant_experience",
        "industry_specific_experience", "skill_specific_experience",
    ):
        return {
            **raw,
            "evaluation_strategy": "experience_duration",
            "evaluation_config": {
                "minimum_months": config["minimum_months"],
                "scope_description": _legacy_scope(strategy, config),
                "accepted_work_types": config.get("accepted_work_types", ["full_time"]),
                "duration_policy_version": config.get(
                    "duration_policy_version", "calendar_month_union_v1"
                ),
            },
        }
    if strategy == "work_evidence":
        requirement = config["requirement"]
        kind = "work"
    elif strategy == "skill_context":
        skills = [config["skill"], *_legacy_options(config, "alternative_skills")]
        requirement = f"Demonstrated experience using {' or '.join(skills)}"
        groups = [f"({' or '.join(terms)})" for terms in config.get("evidence_terms", [])]
        if groups:
            requirement += f" including {' and '.join(groups)}"
        kind = "work"
    elif strategy in ("qualification", "certification"):
        label = "Certification" if strategy == "certification" else "Qualification or degree"
        requirement = f"{label}: {' or '.join(_legacy_options(config, 'accepted_names'))}"
        kind = "credential"
    else:
        return raw
    return {
        **raw,
        "evaluation_strategy": "requirement_evidence",
        "evaluation_config": {"requirement": requirement, "kind": kind},
    }


def parse_stored_criteria(items: Sequence[Any]) -> list[Criterion]:
    """Parse persisted criteria_versions JSONB, translating legacy 9-strategy rows."""
    if not items:
        return []
    normalized = [normalize_legacy_criterion(item) for item in items]
    return list(CriterionSet.model_validate({"criteria": normalized}).criteria)


class CriterionSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criteria: list[Criterion]

    @model_validator(mode="after")
    def check_weights(self) -> CriterionSet:
        active = [c for c in self.criteria if c.priority != "optional"]
        if not active or sum(c.weight for c in active) != 100:
            raise ValueError("active weights must total 100")
        if any(c.weight != 0 for c in self.criteria if c.priority == "optional"):
            raise ValueError("optional weight must be zero")
        if any(c.weight <= 0 for c in active):
            raise ValueError("active weight must be positive")
        if len({c.id for c in self.criteria}) != len(self.criteria):
            raise ValueError("duplicate criterion id")
        return self


def validate_criteria(items: list[Criterion]) -> list[Criterion]:
    """Validate a complete criteria version and return typed criteria."""
    return list(CriterionSet(criteria=items).criteria)
