"""T012 typed description suggestion schemas and source validation."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.errors import AppError
from app.modules.documents.evidence import exact_span
from app.modules.vacancies.criteria import (
    CredentialConfig,
    DurationConfig,
    IndustryConfig,
    Priority,
    RoleConfig,
    ScopedSkillConfig,
    ShortText,
    SkillConfig,
    SkillContextConfig,
    WorkEvidenceConfig,
)

SUGGESTION_PROMPT_REVISION = "draft_v5"

Strategy = Literal[
    "skill_presence",
    "skill_context",
    "work_evidence",
    "qualification",
    "certification",
    "total_work_experience",
    "role_relevant_experience",
    "industry_specific_experience",
    "skill_specific_experience",
]

STRATEGY_CONFIG_MAP: dict[str, type[BaseModel]] = {
    "skill_presence": SkillConfig,
    "skill_context": SkillContextConfig,
    "work_evidence": WorkEvidenceConfig,
    "qualification": CredentialConfig,
    "certification": CredentialConfig,
    "total_work_experience": DurationConfig,
    "role_relevant_experience": RoleConfig,
    "industry_specific_experience": IndustryConfig,
    "skill_specific_experience": ScopedSkillConfig,
}

EvaluationConfig = (
    RoleConfig
    | IndustryConfig
    | ScopedSkillConfig
    | DurationConfig
    | SkillContextConfig
    | SkillConfig
    | WorkEvidenceConfig
    | CredentialConfig
)


class SourceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    excerpt: str


class ProposedCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ShortText
    evaluation_strategy: Strategy
    evaluation_config: EvaluationConfig
    source: SourceSpan
    clarifications: list[str] = Field(default_factory=list)
    priority: Priority | None = None
    weight: StrictInt | None = None
    id: UUID = Field(default_factory=uuid.uuid4)

    @model_validator(mode="before")
    @classmethod
    def parse_config_by_strategy(cls, data: Any) -> Any:
        if isinstance(data, dict):
            strategy = str(data.get("evaluation_strategy") or "")
            cfg = data.get("evaluation_config")
            target_cls = STRATEGY_CONFIG_MAP.get(strategy)
            if target_cls and isinstance(cfg, dict):
                data = dict(data)
                cfg_copy = dict(cfg)
                if issubclass(target_cls, DurationConfig):
                    if "duration_policy_version" not in cfg_copy:
                        cfg_copy["duration_policy_version"] = "calendar_month_union_v1"
                    if "accepted_work_types" not in cfg_copy:
                        cfg_copy["accepted_work_types"] = ["full_time"]
                data["evaluation_config"] = target_cls.model_validate(cfg_copy)
        return data

    @model_validator(mode="after")
    def validate_strategy_matches_config(self) -> ProposedCriterion:
        expected_type = STRATEGY_CONFIG_MAP.get(self.evaluation_strategy)
        if expected_type is not None and not isinstance(self.evaluation_config, expected_type):
            if isinstance(self.evaluation_config, BaseModel):
                object.__setattr__(
                    self,
                    "evaluation_config",
                    cast(EvaluationConfig, expected_type.model_validate(self.evaluation_config.model_dump())),
                )
            elif isinstance(self.evaluation_config, dict):
                object.__setattr__(
                    self,
                    "evaluation_config",
                    cast(EvaluationConfig, expected_type.model_validate(self.evaluation_config)),
                )
            else:
                raise ValueError(
                    f"evaluation_config for {self.evaluation_strategy} must be {expected_type.__name__}"
                )
        return self


class SuggestionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposals: list[ProposedCriterion] = Field(default_factory=list)
    requirements_to_review: list[SourceSpan] = Field(default_factory=list)


class SuggestionRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    vacancy_id: UUID
    description_revision: int
    llm_revision: int
    provenance: dict[str, Any]
    job_id: UUID
    draft: SuggestionDraft
    stale: bool
    created_at: datetime


def _listed_requirements(description: str, block_id: str) -> list[tuple[SourceSpan, Priority | None]]:
    headings: dict[str, Priority | None] = {
        "requirements": None,
        "qualifications": None,
        "required qualifications": "mandatory",
        "minimum qualifications": "mandatory",
        "mandatory qualifications": "mandatory",
        "mandatory requirements": "mandatory",
        "required skills": "mandatory",
        "required": "mandatory",
        "preferred qualifications": "preferred",
        "preferred": "preferred",
        "nice to have": "optional",
        "nice to haves": "optional",
        "optional": "optional",
    }
    requirements: list[tuple[SourceSpan, Priority | None]] = []
    in_section = False
    priority: Priority | None = None
    for line in re.finditer(r"[^\r\n]+", description):
        heading = line.group().strip(" \t#*:").casefold().replace("-", " ")
        bullet = re.fullmatch(r"\s*(?:[-*+•]|\d+[.)])\s+(.+?)\s*", line.group())
        if in_section and bullet:
            requirements.append((SourceSpan(
                block_id=block_id, start=line.start() + bullet.start(1),
                end=line.start() + bullet.end(1), excerpt=bullet.group(1),
            ), priority))
        else:
            in_section = heading in headings
            priority = headings.get(heading)
    return requirements


def validate_suggestion_sources(
    draft: SuggestionDraft, description: str, description_revision: int, *, repair_offsets: bool = False
) -> SuggestionDraft:
    block_id = f"description:{description_revision}"
    blocks = {block_id: description}

    def validated(span: SourceSpan) -> SourceSpan:
        if span.excerpt.strip() and exact_span(blocks, span.block_id, span.start, span.end, span.excerpt):
            return span
        start = -1
        if repair_offsets and span.block_id == block_id and span.excerpt.strip():
            start = description.find(span.excerpt)
        if start < 0 or description.find(span.excerpt, start + 1) >= 0:
            raise AppError("invalid_output", 422, "Suggestion source did not match")
        return span.model_copy(update={"start": start, "end": start + len(span.excerpt)})

    listed = _listed_requirements(description, block_id)
    review = [validated(span) for span in draft.requirements_to_review]
    proposals: list[ProposedCriterion] = []
    for proposal in draft.proposals:
        proposal.source = validated(proposal.source)
        if proposal.evaluation_strategy == "skill_context" and (
            not isinstance(proposal.evaluation_config, SkillContextConfig)
            or not proposal.evaluation_config.evidence_terms
        ):
            review.append(proposal.source)
            continue
        for span, priority in listed:
            if span.start <= proposal.source.start < span.end:
                if proposal.priority is None:
                    proposal.priority = priority
                break
        if proposal.evaluation_strategy == "skill_presence":
            clarification = "A skill listing can satisfy this strategy. Choose Skill in context if the job requires examples of using it."
            if clarification not in proposal.clarifications:
                proposal.clarifications.append(clarification)
        if proposal.priority is None:
            clarification = "Confirm whether the description makes this requirement mandatory, preferred, or optional."
            if clarification not in proposal.clarifications:
                proposal.clarifications.append(clarification)
        proposal.weight = None
        proposals.append(proposal)
    draft.proposals = proposals
    for span, _ in listed:
        if any(span.start <= proposal.source.start < span.end for proposal in draft.proposals):
            continue
        if any(
            candidate.start < span.end and span.start < candidate.end for candidate in review
        ):
            continue
        review.append(span)
    draft.requirements_to_review = sorted(
        {(span.start, span.end): span for span in review}.values(), key=lambda span: span.start
    )
    return draft
