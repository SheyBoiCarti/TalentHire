"""Deterministic evidence-backed criterion rules.

Pure module: consumes typed facts and returns immutable RuleResults.
Imports only standard library, Pydantic, and pure project types.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.duration import (
    DurationConfig,
    Relevance,
    assess_duration,
    calculate_duration,
)
from app.modules.evaluation.experience import select_records
from app.modules.evaluation.matching import (
    canonical_skill,
    is_context_specific_denial,
    matches_skill,
)
from app.modules.evaluation.types import (
    RuleResult,
    alternative_preference,
    result,
)
from app.modules.vacancies.criteria import (
    Criterion,
    ExperienceDurationCriterion,
    SkillPresenceCriterion,
    criterion_variants,
)


def assess_fact(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    as_of_date: date | None = None,
    *,
    require_confirmation: bool = True,
    scope_matches: Mapping[str, Relevance] | None = None,
) -> RuleResult:
    """Assess a single criterion, using the strongest result among accepted skills."""
    return max(
        (
            _assess_fact(
                variant,
                attributes,
                as_of_date,
                require_confirmation=require_confirmation,
                scope_matches=scope_matches,
            )
            for variant in criterion_variants(criterion)
        ),
        key=alternative_preference,
    )


def _assess_fact(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    as_of_date: date | None,
    *,
    require_confirmation: bool,
    scope_matches: Mapping[str, Relevance] | None = None,
) -> RuleResult:
    strategy = criterion.evaluation_strategy

    if isinstance(criterion, ExperienceDurationCriterion):
        cfg = criterion.evaluation_config
        if cfg.scope_description.strip() and scope_matches is None:
            return result("needs_review", "ai_provider_required")
        as_of = as_of_date or date.today()
        dur_cfg = DurationConfig(
            minimum_months=cfg.minimum_months,
            accepted_work_types=tuple(cfg.accepted_work_types),
            duration_policy_version=cfg.duration_policy_version,
        )
        records = select_records(
            attributes,
            criterion,
            require_confirmation=require_confirmation,
            scope_matches=scope_matches,
        )
        dur_res = calculate_duration(records, dur_cfg, as_of)
        return assess_duration(dur_res, cfg.minimum_months)

    # 1. Collect all matching structured facts
    semantic = [a for a in attributes if (a.facts or {}).get("semantic_only") and a.scoreable]
    structured = [a for a in attributes if not (a.facts or {}).get("semantic_only")]
    matching: list[ReviewedAttributeRead] = []
    if isinstance(criterion, SkillPresenceCriterion):
        target = str(criterion.evaluation_config.skill)
        for a in structured:
            if matches_skill(target, a) and not (
                a.claim_context.negated and is_context_specific_denial(target, a)
            ):
                matching.append(a)
    else:
        raise TypeError(f"Unknown or non-deterministic evaluation strategy: {strategy}")

    if semantic and not matching:
        return result(
            "needs_review",
            "semantic_only",
            evidence_ids=[str(a.id) for a in semantic],
            facts={"semantic_only_count": len(semantic)},
        )
    if not matching:
        return result("not_demonstrated", "no_evidence")

    # 2. Check scoreability (valid anchor/evidence)
    scoreable: list[ReviewedAttributeRead] = [a for a in matching if a.scoreable]
    unscoreable: list[ReviewedAttributeRead] = [a for a in matching if not a.scoreable]

    if not scoreable:
        return result(
            "not_demonstrated",
            "unscoreable",
            evidence_ids=[str(a.id) for a in unscoreable],
            facts={"unscoreable_count": len(unscoreable)},
        )

    # 3. Apply the caller's confirmation policy.
    eligible = [a for a in scoreable if a.confirmed or not require_confirmation]

    if not eligible:
        return result(
            "needs_review",
            "unconfirmed_evidence",
            evidence_ids=[str(a.id) for a in scoreable],
            facts={"unconfirmed_count": len(scoreable)},
        )

    # 4. Partition eligible facts by polarity and ambiguity.
    positives: list[ReviewedAttributeRead] = []
    negatives: list[ReviewedAttributeRead] = []

    for a in eligible:
        ctx = a.claim_context
        negated = ctx.negated if ctx else False
        if negated:
            negatives.append(a)
        else:
            positives.append(a)

    # 4a. Confirmed positive AND explicit contrary -> conflicting_evidence
    if positives and negatives:
        return result(
            "conflicting_evidence",
            "conflicting_claims",
            evidence_ids=[str(a.id) for a in positives + negatives],
            facts={"positive_count": len(positives), "negative_count": len(negatives)},
        )

    # 4b. Confirmed explicit contrary ONLY -> contradicted
    if negatives:
        return result(
            "contradicted",
            "explicit_contrary",
            evidence_ids=[str(a.id) for a in negatives],
            facts={"negative_count": len(negatives)},
        )

    # 4c. Positive claims evaluation
    return result(
        "supported",
        "explicit_presence",
        evidence_ids=[str(a.id) for a in positives],
        facts={"matched_skills": [canonical_skill(criterion.evaluation_config.skill)]},
    )
