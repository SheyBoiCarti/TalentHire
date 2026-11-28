"""Deterministic evidence-backed criterion rules (T015 & T016).

Pure module: consumes typed facts and returns immutable RuleResults.
Imports only standard library, Pydantic, and pure project types.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.duration import DurationConfig, assess_duration, calculate_duration
from app.modules.evaluation.experience import select_records
from app.modules.evaluation.matching import (
    canonical_skill,
    has_non_candidate_skill_actor,
    has_work_context,
    is_context_specific_denial,
    is_first_person_work_citation,
    matched_context_terms,
    matches_certification,
    matches_context_denial,
    matches_qualification,
    matches_skill,
)
from app.modules.evaluation.types import (
    RuleResult,
    alternative_preference,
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
    criterion_variants,
)

_matches_skill = matches_skill
_matches_qualification = matches_qualification
_matches_certification = matches_certification


def assess_fact(
    criterion: Criterion,
    attributes: Sequence[ReviewedAttributeRead],
    as_of_date: date | None = None,
    *,
    require_confirmation: bool = True,
) -> RuleResult:
    """Assess a single criterion, using the strongest result among accepted skills."""
    return max(
        (
            _assess_fact(variant, attributes, as_of_date, require_confirmation=require_confirmation)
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
) -> RuleResult:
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
        records = select_records(attributes, criterion, require_confirmation=require_confirmation)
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
    elif isinstance(criterion, SkillContextCriterion):
        target = str(criterion.evaluation_config.skill)
        terms = criterion.evaluation_config.evidence_terms
        for a in structured:
            if (
                matches_skill(target, a)
                and not (a.claim_context.negated and is_context_specific_denial(target, a))
            ) or matches_context_denial(target, terms, a):
                matching.append(a)
    elif isinstance(criterion, QualificationCriterion):
        for a in structured:
            if matches_qualification(criterion.evaluation_config.accepted_names, a):
                matching.append(a)
    elif isinstance(criterion, CertificationCriterion):
        for a in structured:
            if matches_certification(criterion.evaluation_config.accepted_names, a):
                matching.append(a)
    else:
        raise TypeError(f"Unknown evaluation strategy: {strategy}")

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

    # Deterministic Precedence:
    # 4a. Confirmed positive AND explicit contrary -> conflicting_evidence
    # For skill_context, a bare skills-list mention does not claim contextual work use,
    # so only contextual positive claims for the same use conflict with a contextual denial.
    if positives and negatives:
        if isinstance(criterion, SkillContextCriterion):
            skill = criterion.evaluation_config.skill
            terms = criterion.evaluation_config.evidence_terms
            conflicting_positives = [
                a
                for a in positives
                if has_work_context(skill, a)
                and (not terms or bool(matched_context_terms(skill, terms, a)))
            ]
            if conflicting_positives:
                return result(
                    "conflicting_evidence",
                    "conflicting_claims",
                    evidence_ids=[str(a.id) for a in conflicting_positives + negatives],
                    facts={
                        "positive_count": len(conflicting_positives),
                        "negative_count": len(negatives),
                    },
                )
        else:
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
    if isinstance(criterion, SkillPresenceCriterion):
        return result(
            "supported",
            "explicit_presence",
            evidence_ids=[str(a.id) for a in positives],
            facts={"matched_skills": [canonical_skill(criterion.evaluation_config.skill)]},
        )

    if isinstance(criterion, SkillContextCriterion):
        skill = criterion.evaluation_config.skill
        terms = criterion.evaluation_config.evidence_terms
        labels = list(dict.fromkeys(" / ".join(group) for group in terms))
        contextual_individual = [
            a
            for a in positives
            if a.claim_context.responsibility == "individual"
            and (
                a.claim_context.claim_type == "contextual_evidence"
                or (
                    a.kind in ("employment", "project")
                    and a.claim_context.claim_type == "self_reported_claim"
                )
                or (
                    a.kind == "skill"
                    and a.claim_context.claim_type == "self_reported_claim"
                    and is_first_person_work_citation(skill, a)
                )
            )
            and has_work_context(skill, a)
        ]
        if contextual_individual:
            if terms:
                matches = [
                    (a, matched_context_terms(skill, terms, a)) for a in contextual_individual
                ]
                supported = [a for a, matched in matches if len(matched) == len(labels)]
                if not supported:
                    closest = max(matches, key=lambda match: len(match[1]))[1]
                    return result(
                        "needs_review",
                        "required_work_context_unverified",
                        evidence_ids=[str(a.id) for a, _ in matches],
                        facts={"required_evidence_terms": labels, "matched_evidence_terms": closest},
                    )
                contextual_individual = supported
            return result(
                "supported",
                "individual_contribution",
                evidence_ids=[str(a.id) for a in contextual_individual],
                facts={
                    "contextual_evidence_count": len(contextual_individual),
                    **({"required_evidence_terms": labels, "matched_evidence_terms": labels} if labels else {}),
                },
            )

        bare_self_reports = [
            a
            for a in positives
            if a.claim_context.responsibility == "individual"
            and not has_non_candidate_skill_actor(skill, a)
            and (
                a.claim_context.claim_type == "self_reported_claim"
                or (a.claim_context.claim_type == "contextual_evidence" and not has_work_context(skill, a))
            )
        ]
        if bare_self_reports:
            if labels:
                return result(
                    "needs_review",
                    "required_work_context_unverified",
                    evidence_ids=[str(a.id) for a in bare_self_reports],
                    facts={"required_evidence_terms": labels, "matched_evidence_terms": []},
                )
            return result(
                "partially_supported",
                "claim_without_context",
                evidence_ids=[str(a.id) for a in bare_self_reports],
                facts={"self_reported_count": len(bare_self_reports)},
            )

        # Ambiguous, team-only, or third-party attributed responsibility.
        ambiguous = [
            a
            for a in positives
            if a.claim_context.claim_type == "ambiguous"
            or a.claim_context.responsibility in {"team", "unknown"}
            or has_non_candidate_skill_actor(skill, a)
        ]
        if ambiguous:
            return result(
                "needs_review",
                "ambiguous_responsibility",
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
