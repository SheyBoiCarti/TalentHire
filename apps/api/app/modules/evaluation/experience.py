"""Experience scope filtering and record extraction (T016).

Scans full structured attribute list (never top-K) and constructs
typed WorkRecord instances for duration calculation.
Imports only standard library, Pydantic, and pure project types.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.duration import Endpoint, Precision, Relevance, WorkRecord
from app.modules.evaluation.matching import (
    canonical_skill,
    has_work_context,
    matches_industry,
    matches_role,
)
from app.modules.vacancies.criteria import (
    Criterion,
    IndustrySpecificExperienceCriterion,
    RoleRelevantExperienceCriterion,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
)


def select_records(
    attributes: Sequence[ReviewedAttributeRead], criterion: Criterion, *, require_confirmation: bool = True
) -> list[WorkRecord]:
    """Select and classify employment attributes into WorkRecords for the given criterion scope.

    Strictly ignores non-employment attributes (projects, education, achievements).
    """
    records: list[WorkRecord] = []

    for a in attributes:
        if a.kind != "employment":
            continue

        facts = a.facts or {}
        start_dict = facts.get("start_date") or {}
        end_dict = facts.get("end_date") or {}

        s_val = start_dict.get("value") if isinstance(start_dict, dict) else getattr(start_dict, "value", None)
        s_prec = start_dict.get("precision", "unknown") if isinstance(start_dict, dict) else getattr(start_dict, "precision", "unknown")
        e_val = end_dict.get("value") if isinstance(end_dict, dict) else getattr(end_dict, "value", None)
        e_prec = end_dict.get("precision", "unknown") if isinstance(end_dict, dict) else getattr(end_dict, "precision", "unknown")

        ongoing = bool(facts.get("ongoing", False))
        work_type = str(facts.get("work_type") or "unknown")

        start_endpoint = Endpoint(value=s_val, precision=cast(Precision, s_prec))
        end_endpoint = Endpoint(value=e_val, precision=cast(Precision, e_prec))

        claim_ctx = a.claim_context
        conflicting = bool(claim_ctx.negated if claim_ctx else False)

        relevance: Relevance = "include"

        # 1. Total work experience: all evidenced employment
        if isinstance(criterion, TotalWorkExperienceCriterion):
            if not a.scoreable:
                relevance = "exclude"
            elif require_confirmation and not a.confirmed:
                relevance = "unresolved"
            else:
                relevance = "include"

        # 2. Role-relevant experience: accepted exact title or approved role labels
        elif isinstance(criterion, RoleRelevantExperienceCriterion):
            matched = matches_role(criterion.evaluation_config.accepted_roles, a)
            if not matched or not a.scoreable:
                relevance = "exclude"
            elif require_confirmation and not a.confirmed:
                relevance = "unresolved"
            else:
                relevance = "include"

        # 3. Industry-specific experience: accepted industry term
        elif isinstance(criterion, IndustrySpecificExperienceCriterion):
            if matches_industry(criterion.evaluation_config.accepted_industries, a):
                if not a.scoreable:
                    relevance = "exclude"
                elif require_confirmation and not a.confirmed:
                    relevance = "unresolved"
                else:
                    relevance = "include"
            else:
                relevance = "exclude"

        # 4. Skill-specific experience: dated evidenced work linkage to skill
        elif isinstance(criterion, SkillSpecificExperienceCriterion):
            target = canonical_skill(criterion.evaluation_config.skill)
            raw_skills = facts.get("skills") or []
            skills = [canonical_skill(str(s)) for s in raw_skills if s is not None]
            skill_evidenced = target in skills or has_work_context(
                criterion.evaluation_config.skill, a
            )

            if skill_evidenced:
                if not a.scoreable:
                    relevance = "exclude"
                elif (
                    (claim_ctx and claim_ctx.responsibility in {"team", "unknown"})
                    or (require_confirmation and not a.confirmed)
                ):
                    relevance = "unresolved"
                else:
                    relevance = "include"
            else:
                relevance = "exclude"

        else:
            relevance = "exclude"

        records.append(
            WorkRecord(
                id=str(a.id),
                start=start_endpoint,
                end=end_endpoint,
                ongoing=ongoing,
                work_type=work_type,
                relevance=relevance,
                evidence_ids=(str(a.id),),
                conflicting=conflicting,
            )
        )

    return records
