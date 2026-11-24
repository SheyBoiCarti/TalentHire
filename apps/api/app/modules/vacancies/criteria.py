"""T006 typed criteria, discriminated by strategy into explicit typed configs.

Only standard library and Pydantic are imported here: rules in later phases must
be able to import this module without FastAPI, SQLAlchemy or provider code.
"""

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

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _SkillOptions(_Strict):
    skill: ShortText
    alternative_skills: list[ShortText] = Field(default_factory=list, max_length=10)

    @property
    def skill_options(self) -> tuple[str, ...]:
        return (self.skill, *self.alternative_skills)


class SkillConfig(_SkillOptions):
    pass


class SkillContextConfig(SkillConfig):
    evidence_terms: list[Annotated[list[ShortText], Field(min_length=1, max_length=8)]] = (
        Field(default_factory=list, max_length=10)
    )

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_config(cls, value: Any) -> Any:
        return value.model_dump() if type(value) is SkillConfig else value


class CredentialConfig(_Strict):
    accepted_names: Annotated[list[ShortText], Field(min_length=1, max_length=100)]


class WorkEvidenceConfig(_Strict):
    requirement: ShortText


class DurationConfig(_Strict):
    minimum_months: StrictInt = Field(ge=0, le=1200)
    accepted_work_types: Annotated[list[WorkType], Field(min_length=1, max_length=8)]
    duration_policy_version: Literal["calendar_month_union_v1"]


class RoleConfig(DurationConfig):
    accepted_roles: Annotated[list[ShortText], Field(min_length=1, max_length=100)]


class IndustryConfig(DurationConfig):
    accepted_industries: Annotated[list[ShortText], Field(min_length=1, max_length=100)]


class ScopedSkillConfig(DurationConfig, _SkillOptions):
    pass


class _CriterionBase(_Strict):
    id: UUID
    name: ShortText
    priority: Priority
    weight: StrictInt = Field(ge=0, le=100)


class SkillPresenceCriterion(_CriterionBase):
    evaluation_strategy: Literal["skill_presence"]
    evaluation_config: SkillConfig


class SkillContextCriterion(_CriterionBase):
    evaluation_strategy: Literal["skill_context"]
    evaluation_config: SkillContextConfig


class WorkEvidenceCriterion(_CriterionBase):
    evaluation_strategy: Literal["work_evidence"]
    evaluation_config: WorkEvidenceConfig


class QualificationCriterion(_CriterionBase):
    evaluation_strategy: Literal["qualification"]
    evaluation_config: CredentialConfig


class CertificationCriterion(_CriterionBase):
    evaluation_strategy: Literal["certification"]
    evaluation_config: CredentialConfig


class TotalWorkExperienceCriterion(_CriterionBase):
    evaluation_strategy: Literal["total_work_experience"]
    evaluation_config: DurationConfig


class RoleRelevantExperienceCriterion(_CriterionBase):
    evaluation_strategy: Literal["role_relevant_experience"]
    evaluation_config: RoleConfig


class IndustrySpecificExperienceCriterion(_CriterionBase):
    evaluation_strategy: Literal["industry_specific_experience"]
    evaluation_config: IndustryConfig


class SkillSpecificExperienceCriterion(_CriterionBase):
    evaluation_strategy: Literal["skill_specific_experience"]
    evaluation_config: ScopedSkillConfig


Criterion = Annotated[
    SkillPresenceCriterion
    | SkillContextCriterion
    | WorkEvidenceCriterion
    | QualificationCriterion
    | CertificationCriterion
    | TotalWorkExperienceCriterion
    | RoleRelevantExperienceCriterion
    | IndustrySpecificExperienceCriterion
    | SkillSpecificExperienceCriterion,
    Field(discriminator="evaluation_strategy"),
]


def criterion_variants(criterion: Criterion) -> tuple[Criterion, ...]:
    """Evaluate each accepted skill against the complete criterion on its own."""
    config = criterion.evaluation_config
    if not isinstance(config, _SkillOptions) or not config.alternative_skills:
        return (criterion,)
    return tuple(
        criterion.model_copy(update={
            "evaluation_config": config.model_copy(update={"skill": skill, "alternative_skills": []}),
        })
        for skill in config.skill_options
    )


class CriterionSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criteria: list[Criterion]

    @model_validator(mode="after")
    def check_weights(self) -> "CriterionSet":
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
