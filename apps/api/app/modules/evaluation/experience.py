"""Experience scope filtering and record extraction.

Scans full structured attribute list (never top-K) and constructs
typed WorkRecord instances for duration calculation.
Imports only standard library, Pydantic, and pure project types.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.duration import Endpoint, Precision, Relevance, WorkRecord
from app.modules.vacancies.criteria import Criterion, ExperienceDurationCriterion


def select_records(
    attributes: Sequence[ReviewedAttributeRead],
    criterion: Criterion,
    *,
    require_confirmation: bool = True,
    scope_matches: Mapping[str, Relevance] | None = None,
) -> list[WorkRecord]:
    """Select and classify employment attributes into WorkRecords for the given criterion scope.

    Strictly ignores non-employment attributes (projects, education, achievements).
    """
    if not isinstance(criterion, ExperienceDurationCriterion):
        return []

    scoped = bool(criterion.evaluation_config.scope_description.strip())
    records: list[WorkRecord] = []

    for a in attributes:
        if a.kind != "employment":
            continue

        facts = a.facts or {}
        start_dict = facts.get("start_date") or {}
        end_dict = facts.get("end_date") or {}

        s_val = (
            start_dict.get("value")
            if isinstance(start_dict, dict)
            else getattr(start_dict, "value", None)
        )
        s_prec = (
            start_dict.get("precision", "unknown")
            if isinstance(start_dict, dict)
            else getattr(start_dict, "precision", "unknown")
        )
        e_val = (
            end_dict.get("value")
            if isinstance(end_dict, dict)
            else getattr(end_dict, "value", None)
        )
        e_prec = (
            end_dict.get("precision", "unknown")
            if isinstance(end_dict, dict)
            else getattr(end_dict, "precision", "unknown")
        )

        ongoing = bool(facts.get("ongoing", False))
        work_type = str(facts.get("work_type") or "unknown")

        start_endpoint = Endpoint(value=s_val, precision=cast(Precision, s_prec))
        end_endpoint = Endpoint(value=e_val, precision=cast(Precision, e_prec))

        claim_ctx = a.claim_context
        conflicting = bool(claim_ctx.negated if claim_ctx else False)

        relevance: Relevance = "include"

        if not a.scoreable:
            relevance = "exclude"
        elif scoped:
            if scope_matches is None:
                relevance = "unresolved"
            else:
                matched = scope_matches.get(str(a.id), "exclude")
                if matched == "exclude":
                    relevance = "exclude"
                elif (
                    matched == "unresolved"
                    or (claim_ctx and claim_ctx.responsibility in {"team", "unknown"})
                    or (require_confirmation and not a.confirmed)
                ):
                    relevance = "unresolved"
                else:
                    relevance = "include"
        elif require_confirmation and not a.confirmed:
            relevance = "unresolved"
        else:
            relevance = "include"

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
