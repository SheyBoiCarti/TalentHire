"""Deterministic evidence-backed criterion rules (T015 & T016).

Pure module: consumes approved typed facts and returns immutable RuleResults.
Imports only standard library, Pydantic, and pure project types.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.duration import DurationConfig, assess_duration, calculate_duration
from app.modules.evaluation.experience import select_records
from app.modules.evaluation.types import (
    RuleResult,
    canonical_skill,
    result,
)
from app.modules.vacancies.criteria import (
    CertificationCriterion,
    Criterion,
    IndustrySpecificExperienceCriterion,
    QualificationCriterion,
    RoleRelevantExperienceCriterion,
    SkillContextCriterion,
    SkillPresenceCriterion,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
)


def _matches_skill(criterion_skill: str, attr: ReviewedAttributeRead) -> bool:
    if attr.kind != "skill":
        return False
    target = canonical_skill(criterion_skill)
    attr_name = attr.facts.get("name") or attr.facts.get("canonical_name") or ""
    return canonical_skill(str(attr_name)) == target


def _matches_qualification(accepted_names: list[str], attr: ReviewedAttributeRead) -> bool:
    if attr.kind not in ("education", "certification"):
        return False
    accepted = {n.strip().casefold() for n in accepted_names}
    names = [
        str(attr.facts.get("name", "")).strip().casefold(),
        str(attr.facts.get("degree", "")).strip().casefold(),
        str(attr.facts.get("field_of_study", "")).strip().casefold(),
    ]
    return any(n in accepted for n in names if n)


def _matches_certification(accepted_names: list[str], attr: ReviewedAttributeRead) -> bool:
    if attr.kind != "certification":
        return False
    accepted = {n.strip().casefold() for n in accepted_names}
    name = str(attr.facts.get("name", "")).strip().casefold()
    return bool(name and name in accepted)


def assess_fact(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    as_of_date: date | None = None,
) -> RuleResult:
    """Assess a single criterion against candidate attributes with deterministic precedence.

    Evaluates: skill_presence, skill_context, qualification, certification,
    and duration strategies (total_work_experience, role_relevant_experience,
    industry_specific_experience, skill_specific_experience).
    """
    strategy = criterion.evaluation_strategy

    if isinstance(
        criterion,
        (
            TotalWorkExperienceCriterion,
            RoleRelevantExperienceCriterion,
            IndustrySpecificExperienceCriterion,
            SkillSpecificExperienceCriterion,
        ),
    ):
        as_of = as_of_date or date.today()
        cfg = criterion.evaluation_config
        dur_cfg = DurationConfig(
            minimum_months=cfg.minimum_months,
            accepted_work_types=tuple(cfg.accepted_work_types),
            duration_policy_version=cfg.duration_policy_version,
        )
        records = select_records(attributes, criterion)
        dur_res = calculate_duration(records, dur_cfg, as_of)
        return assess_duration(dur_res, cfg.minimum_months)

    # 1. Collect all matching structured facts
    matching: list[ReviewedAttributeRead] = []
    if isinstance(criterion, (SkillPresenceCriterion, SkillContextCriterion)):
        target = str(criterion.evaluation_config.skill)
        for a in attributes:
            if _matches_skill(target, a):
                matching.append(a)
    elif isinstance(criterion, QualificationCriterion):
        for a in attributes:
            if _matches_qualification(criterion.evaluation_config.accepted_names, a):
                matching.append(a)
    elif isinstance(criterion, CertificationCriterion):
        for a in attributes:
            if _matches_certification(criterion.evaluation_config.accepted_names, a):
                matching.append(a)
    else:
        raise TypeError(f"Unknown evaluation strategy: {strategy}")

    if not matching:
        return result("not_demonstrated", "no_evidence")

    # 2. Check scoreability (valid anchor/evidence)
    scoreable: list[ReviewedAttributeRead] = [a for a in matching if getattr(a, "scoreable", False)]
    unscoreable: list[ReviewedAttributeRead] = [a for a in matching if not getattr(a, "scoreable", False)]

    if not scoreable:
        return result(
            "not_demonstrated",
            "unscoreable",
            evidence_ids=[str(a.id) for a in unscoreable],
            facts={"unscoreable_count": len(unscoreable)},
        )

    # 3. Check confirmation
    confirmed: list[ReviewedAttributeRead] = [a for a in scoreable if getattr(a, "confirmed", False)]
    unconfirmed: list[ReviewedAttributeRead] = [a for a in scoreable if not getattr(a, "confirmed", False)]

    if not confirmed:
        return result(
            "needs_review",
            "unconfirmed_evidence",
            evidence_ids=[str(a.id) for a in unconfirmed],
            facts={"unconfirmed_count": len(unconfirmed)},
        )

    # 4. Partition confirmed facts by polarity and ambiguity
    positives: list[ReviewedAttributeRead] = []
    negatives: list[ReviewedAttributeRead] = []

    for a in confirmed:
        ctx = getattr(a, "claim_context", None)
        negated = getattr(ctx, "negated", False) if ctx else False
        if negated:
            negatives.append(a)
        else:
            positives.append(a)

    # Deterministic Precedence:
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
    if strategy == "skill_presence":
        return result(
            "supported",
            "explicit_presence",
            evidence_ids=[str(a.id) for a in positives],
            facts={"matched_skills": [a.facts.get("name") for a in positives]},
        )

    if strategy == "skill_context":
        contextual_individual = [
            a
            for a in positives
            if getattr(a.claim_context, "claim_type", None) == "contextual_evidence"
            and getattr(a.claim_context, "responsibility", None) == "individual"
        ]
        if contextual_individual:
            return result(
                "supported",
                "individual_contribution",
                evidence_ids=[str(a.id) for a in contextual_individual],
                facts={"contextual_evidence_count": len(contextual_individual)},
            )

        bare_self_reports = [
            a
            for a in positives
            if getattr(a.claim_context, "claim_type", None) == "self_reported_claim"
            and getattr(a.claim_context, "responsibility", None) == "individual"
        ]
        if bare_self_reports:
            return result(
                "partially_supported",
                "claim_without_context",
                evidence_ids=[str(a.id) for a in bare_self_reports],
                facts={"self_reported_count": len(bare_self_reports)},
            )

        # Ambiguous responsibility or team-only
        ambiguous = [
            a
            for a in positives
            if getattr(a.claim_context, "claim_type", None) == "ambiguous"
            or getattr(a.claim_context, "responsibility", None) in ("team", "unknown")
            or getattr(a.facts, "get", lambda _: None)("semantic_only")
        ]
        if ambiguous:
            semantic_only = any(a.facts.get("semantic_only") for a in ambiguous)
            reason = "semantic_only" if semantic_only else "ambiguous_responsibility"
            return result(
                "needs_review",
                reason,
                evidence_ids=[str(a.id) for a in ambiguous],
                facts={"ambiguous_count": len(ambiguous)},
            )

        return result(
            "needs_review",
            "ambiguous_responsibility",
            evidence_ids=[str(a.id) for a in positives],
        )

    if strategy in ("qualification", "certification"):
        return result(
            "supported",
            "accepted_credential",
            evidence_ids=[str(a.id) for a in positives],
            facts={"accepted_credential_count": len(positives)},
        )

    return result("not_demonstrated", "no_evidence")
