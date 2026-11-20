"""T010 typed facts and extraction schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Precision = Literal["day", "month", "year", "unknown"]
WorkType = Literal[
    "full_time",
    "part_time",
    "contract",
    "internship",
    "freelance",
    "self_employed",
    "volunteer",
    "permanent",
    "unknown",
]
ClaimType = Literal["self_reported_claim", "contextual_evidence", "ambiguous"]
Responsibility = Literal["individual", "team", "unknown"]
AttributeKind = Literal["skill", "employment", "education", "certification", "project", "achievement"]


class DateSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str | None = None
    precision: Precision = "unknown"

    @model_validator(mode="after")
    def validate_date(self) -> Self:
        if self.precision == "unknown":
            return self
        if self.value is None or not self.value.strip():
            self.value = None
            self.precision = "unknown"
            return self
        val = self.value.strip()
        if self.precision == "year":
            if not re.match(r"^\d{4}$", val):
                self.value = None
                self.precision = "unknown"
        elif self.precision == "month":
            if not re.match(r"^\d{4}-(?:0[1-9]|1[0-2])$", val):
                self.value = None
                self.precision = "unknown"
        elif self.precision == "day":
            valid = False
            if re.match(r"^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$", val):
                try:
                    datetime.strptime(val, "%Y-%m-%d")
                    valid = True
                except ValueError:
                    valid = False
            if not valid:
                self.value = None
                self.precision = "unknown"
        return self


class EvidenceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str
    start: int
    end: int
    excerpt: str


class ClaimContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_type: ClaimType = "self_reported_claim"
    responsibility: Responsibility = "individual"
    negated: bool = False


class SkillFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    category: str | None = None
    proficiency: str | None = None
    years_of_experience: float | None = None


class EmploymentFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    employer: str | None = None
    work_type: WorkType | None = None
    start_date: DateSpec | None = None
    end_date: DateSpec | None = None
    ongoing: bool = False
    industry: str | None = None
    role_labels: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    location: str | None = None
    description: str | None = None


class EducationFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    institution: str | None = None
    degree: str | None = None
    field_of_study: str | None = None
    start_date: DateSpec | None = None
    end_date: DateSpec | None = None
    grade: str | None = None


class CertificationFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    issuer: str | None = None
    issue_date: DateSpec | None = None
    expiry_date: DateSpec | None = None
    credential_id: str | None = None
    url: str | None = None


class ProjectFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str | None = None
    role: str | None = None
    start_date: DateSpec | None = None
    end_date: DateSpec | None = None
    skills: list[str] = Field(default_factory=list)
    url: str | None = None


class AchievementFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    description: str | None = None
    date: DateSpec | None = None
    issuer: str | None = None


FACTS_MAP: dict[str, type[BaseModel]] = {
    "skill": SkillFacts,
    "employment": EmploymentFacts,
    "education": EducationFacts,
    "certification": CertificationFacts,
    "project": ProjectFacts,
    "achievement": AchievementFacts,
}

FactsUnion = SkillFacts | EmploymentFacts | EducationFacts | CertificationFacts | ProjectFacts | AchievementFacts


class ExtractedAttribute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: AttributeKind
    facts: FactsUnion
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    claim_context: ClaimContext = Field(default_factory=ClaimContext)
    confirmed: bool = False
    scoreable: bool = False

    @model_validator(mode="before")
    @classmethod
    def parse_facts(cls, data: Any) -> Any:
        if isinstance(data, dict):
            kind = data.get("kind")
            facts = data.get("facts")
            if kind in FACTS_MAP and isinstance(facts, dict):
                model_cls = FACTS_MAP[kind]
                data["facts"] = model_cls.model_validate(facts)
        return data

    @model_validator(mode="after")
    def validate_facts_type(self) -> Self:
        expected_cls = FACTS_MAP.get(self.kind)
        if expected_cls and not isinstance(self.facts, expected_cls):
            if isinstance(self.facts, dict):
                object.__setattr__(self, "facts", expected_cls.model_validate(self.facts))
            elif isinstance(self.facts, BaseModel):
                object.__setattr__(
                    self, "facts", expected_cls.model_validate(self.facts.model_dump())
                )
            else:
                raise ValueError(
                    f"Facts for kind '{self.kind}' must be an instance of {expected_cls.__name__}"
                )
        return self


class ExtractedProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggested_display_name: str | None = None
    attributes: list[ExtractedAttribute] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
