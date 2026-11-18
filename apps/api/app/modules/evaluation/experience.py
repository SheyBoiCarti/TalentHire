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
from app.modules.evaluation.types import canonical_skill
from app.modules.vacancies.criteria import (
    Criterion,
    IndustrySpecificExperienceCriterion,
    RoleRelevantExperienceCriterion,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
)


def select_records(
    attributes: Sequence[ReviewedAttributeRead], criterion: Criterion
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
        work_type = str(facts.get("work_type", "unknown"))

        start_endpoint = Endpoint(value=s_val, precision=cast(Precision, s_prec))
        end_endpoint = Endpoint(value=e_val, precision=cast(Precision, e_prec))

        claim_ctx = getattr(a, "claim_context", None)
        conflicting = bool(getattr(claim_ctx, "negated", False))

        relevance: Relevance = "include"

        # 1. Total work experience: all evidenced employment
        if isinstance(criterion, TotalWorkExperienceCriterion):
            if not getattr(a, "scoreable", False):
                relevance = "exclude"
            elif not getattr(a, "confirmed", False):
                relevance = "unresolved"
            else:
                relevance = "include"

        # 2. Role-relevant experience: accepted exact title or approved role labels
        elif isinstance(criterion, RoleRelevantExperienceCriterion):
            accepted_roles = {r.strip().casefold() for r in criterion.evaluation_config.accepted_roles}
            title = str(facts.get("title", "")).strip().casefold()
            role_labels = [str(lbl).strip().casefold() for lbl in facts.get("role_labels", [])]

            matched = (title in accepted_roles) or any(lbl in accepted_roles for lbl in role_labels)
            if not matched or not getattr(a, "scoreable", False):
                relevance = "exclude"
            elif not getattr(a, "confirmed", False):
                relevance = "unresolved"
            else:
                relevance = "include"

        # 3. Industry-specific experience: accepted industry term
        elif isinstance(criterion, IndustrySpecificExperienceCriterion):
            accepted_ind = {i.strip().casefold() for i in criterion.evaluation_config.accepted_industries}
            ind = str(facts.get("industry", "")).strip().casefold()

            if ind in accepted_ind:
                if not getattr(a, "scoreable", False):
                    relevance = "exclude"
                elif not getattr(a, "confirmed", False):
                    relevance = "unresolved"
                else:
                    relevance = "include"
            else:
                relevance = "exclude"

        # 4. Skill-specific experience: dated evidenced work linkage to skill
        elif isinstance(criterion, SkillSpecificExperienceCriterion):
            target = canonical_skill(criterion.evaluation_config.skill)
            raw_skills = facts.get("skills", [])
            skills = [canonical_skill(str(s)) for s in raw_skills]

            if target in skills:
                if not getattr(a, "scoreable", False):
                    relevance = "exclude"
                elif not getattr(a, "confirmed", False):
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
