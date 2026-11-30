"""Build an explainable automatic score from source-anchored CV facts."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.evidence import (
    evidence_supports_claim,
    exact_span,
    field_in_source,
    ground_date_in_source,
)
from app.modules.documents.schema import EvidenceSpan
from app.modules.evaluation.matching import (
    ALIASES_V1,
    canonical_skill,
    has_negation,
    is_context_specific_denial,
    is_skills_list_excerpt,
    is_team_attributed_sentence,
    matches_skill,
    skill_search_terms,
)
from app.modules.evaluation.matching import (
    build_term_pattern as _pattern,
)
from app.modules.evaluation.rules import assess_fact
from app.modules.evaluation.scoring import RULE_VERSION, WeightedResult, aggregate
from app.modules.evaluation.types import RuleResult, alternative_preference, result
from app.modules.evaluation.work_evidence import WorkEvidenceResult, assess_work_evidence
from app.modules.vacancies.criteria import (
    CertificationCriterion,
    Criterion,
    IndustrySpecificExperienceCriterion,
    QualificationCriterion,
    RoleRelevantExperienceCriterion,
    SkillContextCriterion,
    SkillPresenceCriterion,
    SkillSpecificExperienceCriterion,
    WorkEvidenceCriterion,
    criterion_variants,
)

# Bump this when automatic eligibility, scoring, or evidence rules change.
RANKING_VERSION = f"{RULE_VERSION}:automatic_v3"

REASONS = {
    "ambiguous_responsibility": "The CV does not establish the candidate’s individual contribution.",
    "claim_without_context": "The CV lists this skill without an example of how the candidate used it.",
    "conflicting_claims": "The CV contains conflicting statements about this requirement.",
    "conflicting_dates": "The dates or work claims conflict, so a duration cannot be established.",
    "explicit_contrary": "The CV explicitly states the candidate does not meet this requirement.",
    "explicit_presence": "The CV explicitly names the skill.",
    "accepted_credential": "The CV names a credential accepted by this requirement.",
    "individual_contribution": "The CV describes how the candidate personally used the skill in their work.",
    "no_evidence": "No CV evidence establishes this requirement.",
    "no_demonstrated_months": "No dated work record establishes qualifying experience.",
    "required_work_context_unverified": "The CV mentions the skill but does not show all the required work context.",
    "related_passage": "This passage mentions the requirement. It does not provide enough detail to assess it.",
    "undated_skill_mention": "The CV mentions the skill, but the passage does not establish a duration of qualifying work.",
    "unscoreable": "The extracted detail is unclear or lacks a source passage that supports it.",
    "work_evidence_demonstrated": "The cited CV passage describes the candidate doing this work.",
    "work_evidence_related": "The cited passage is related, but it does not establish that the candidate did this work.",
    "work_evidence_unavailable": "This requirement could not be assessed. Check the language and embedding model settings.",
    "work_evidence_unverified": "The evidence proposed for this requirement could not be verified in the CV.",
}


def _terms(criterion: Criterion) -> list[str]:
    if isinstance(
        criterion, (SkillPresenceCriterion, SkillContextCriterion, SkillSpecificExperienceCriterion)
    ):
        skill = canonical_skill(criterion.evaluation_config.skill)
        return [
            skill,
            *(
                alias
                for alias, canonical in ALIASES_V1.items()
                if canonical == skill and alias != skill
            ),
        ]
    if isinstance(criterion, (QualificationCriterion, CertificationCriterion)):
        return criterion.evaluation_config.accepted_names
    if isinstance(criterion, RoleRelevantExperienceCriterion):
        return criterion.evaluation_config.accepted_roles
    if isinstance(criterion, IndustrySpecificExperienceCriterion):
        return criterion.evaluation_config.accepted_industries
    return []


def _explicit_denial_pattern(pattern: re.Pattern[str]) -> re.Pattern[str]:
    return re.compile(
        r"\b(?:no (?:prior )?experience (?:with|in|using)|"
        r"never (?:used|worked with|performed|built|implemented|managed)|"
        r"(?:have not|haven't|did not|didn't) (?:used?|worked with|performed)|"
        r"lack(?:s|ing)? (?:experience (?:with|in) )?)\s+"
        + pattern.pattern,
        re.IGNORECASE,
    )


def _employment_skill_grounded(skill_name: str, evidence: Sequence[EvidenceSpan]) -> bool:
    pat = _pattern(skill_search_terms(skill_name))
    if pat is None:
        return False
    for span in evidence:
        for line in re.split(r"(?<=[.!?;])\s+|[\r\n]+", span.excerpt):
            cleaned = line.strip()
            if not cleaned or not pat.search(cleaned) or is_skills_list_excerpt(cleaned):
                continue
            if not has_negation(cleaned, pat) and not is_team_attributed_sentence(cleaned, pat):
                return True
    return False


def _source_attributes(
    criterion: Criterion,
    attrs: Sequence[ReviewedAttributeRead],
    pattern: re.Pattern[str] | None,
) -> list[ReviewedAttributeRead]:
    scoped: list[ReviewedAttributeRead] = []
    for attr in attrs:
        citations = [
            span for span in attr.evidence if pattern is None or pattern.search(span.excerpt)
        ]
        usable = bool(
            citations
            and attr.claim_context.claim_type != "ambiguous"
            and evidence_supports_claim(attr)
        )
        if attr.kind == "employment" and criterion.evaluation_strategy.endswith("_experience"):
            # Every scored field (dates, work type, role, industry, skills) must be traceable to this work record.
            source = " ".join(span.excerpt for span in attr.evidence)
            facts = dict(attr.facts)
            for key in ("start_date", "end_date"):
                facts[key] = ground_date_in_source(facts.get(key), source)
            if facts.get("ongoing") and not re.search(
                r"\b(present|current|now|ongoing)\b", source, re.IGNORECASE
            ):
                facts["ongoing"] = False
            work_type = facts.get("work_type")
            if isinstance(work_type, str) and work_type != "unknown":
                work_type_pattern = _pattern([work_type.replace("_", " ")])
                if work_type_pattern and not work_type_pattern.search(source):
                    facts["work_type"] = "unknown"
            title = facts.get("title")
            if isinstance(title, str) and title.strip() and not field_in_source(title, source):
                facts["title"] = None
            role_labels = facts.get("role_labels")
            if isinstance(role_labels, list):
                facts["role_labels"] = [
                    lbl
                    for lbl in role_labels
                    if isinstance(lbl, str)
                    and lbl.strip()
                    and field_in_source(lbl, source)
                ]
            industry = facts.get("industry")
            if isinstance(industry, str) and industry.strip() and not field_in_source(industry, source):
                facts["industry"] = None
            raw_skills = facts.get("skills")
            if isinstance(raw_skills, list):
                facts["skills"] = [
                    s
                    for s in raw_skills
                    if isinstance(s, str)
                    and s.strip()
                    and _employment_skill_grounded(s, attr.evidence)
                ]
        else:
            facts = attr.facts
        context = attr.claim_context
        if pattern and citations and attr.kind == "skill":
            explicit_denial = _explicit_denial_pattern(pattern)
            if all(explicit_denial.search(span.excerpt) for span in citations):
                context = context.model_copy(update={"negated": True})
        scoped.append(
            attr.model_copy(update={"scoreable": usable, "facts": facts, "claim_context": context})
        )
    return scoped


def _reason(criterion: Criterion, assessment: RuleResult) -> str:
    contradicted = assessment.facts.get("contradicted_skills")
    unresolved = assessment.facts.get("unresolved_alternatives")
    if contradicted and unresolved:
        return (
            f"The CV explicitly states the candidate does not meet {', '.join(contradicted)}, "
            f"while {', '.join(unresolved)} remain unverified."
        )
    code = assessment.reasons[0]
    if code in {"minimum_demonstrated", "below_minimum", "threshold_uncertain"}:
        minimum = getattr(criterion.evaluation_config, "minimum_months", 0)
        months = assessment.facts.get("confirmed_months", 0)
        if code == "threshold_uncertain":
            return f"The CV establishes {months} months. The dates or work details leave the {minimum}-month requirement unclear."
        return f"The CV establishes {months} months of qualifying work. This requirement asks for {minimum} months."
    return REASONS.get(code, "The CV does not provide enough detail to assess this requirement.")


def _nearby_passage(pattern: re.Pattern[str] | None, blocks: dict[str, str]) -> list[EvidenceSpan]:
    if pattern is None:
        return []
    for anchor, source in blocks.items():
        for line in re.finditer(r"[^\r\n]+", source):
            excerpt = line.group().strip()
            match = pattern.search(excerpt)
            if match:
                offset = max(0, match.start() - 180)
                excerpt = excerpt[offset : offset + 500]
                start = line.start() + len(line.group()) - len(line.group().lstrip()) + offset
                return [
                    EvidenceSpan(
                        block_id=anchor, start=start, end=start + len(excerpt), excerpt=excerpt
                    )
                ]
    return []


def _matching_source_spans(
    pattern: re.Pattern[str], blocks: dict[str, str]
) -> tuple[list[EvidenceSpan], list[EvidenceSpan]]:
    """Return verified (positive, denial) sentence spans matching `pattern` across blocks."""
    denial_re = _explicit_denial_pattern(pattern)
    positives: list[EvidenceSpan] = []
    denials: list[EvidenceSpan] = []
    for anchor, source in blocks.items():
        for match in re.finditer(r"[^\r\n]+", source):
            line_raw = match.group()
            line = line_raw.strip()
            if not line or not pattern.search(line):
                continue
            lead = len(line_raw) - len(line_raw.lstrip())
            start = match.start() + lead
            excerpt = line[:500]
            span = EvidenceSpan(
                block_id=anchor, start=start, end=start + len(excerpt), excerpt=excerpt
            )
            if not exact_span(blocks, span.block_id, span.start, span.end, span.excerpt):
                continue
            if denial_re.search(line) or has_negation(line, pattern):
                denials.append(span)
            else:
                positives.append(span)
    return positives, denials


def _has_ungrounded_skill_claim(
    criterion: SkillPresenceCriterion,
    raw_attributes: Sequence[ReviewedAttributeRead],
    pattern: re.Pattern[str],
    blocks: dict[str, str],
) -> bool:
    """True when a non-ambiguous, non-negated skill claim failed exact-span grounding."""
    target = criterion.evaluation_config.skill
    for attr in raw_attributes:
        if (
            attr.kind != "skill"
            or attr.claim_context.negated
            or attr.claim_context.claim_type == "ambiguous"
        ):
            continue
        if not matches_skill(target, attr):
            continue
        if any(
            span.block_id in blocks
            and pattern.search(span.excerpt)
            and not exact_span(blocks, span.block_id, span.start, span.end, span.excerpt)
            for span in attr.evidence
        ):
            return True
    return False


def _assess_grounded_criterion(
    criterion: Criterion,
    grounded: Sequence[ReviewedAttributeRead],
    raw_attributes: Sequence[ReviewedAttributeRead],
    by_id: dict[str, ReviewedAttributeRead],
    blocks: dict[str, str],
    as_of: date,
) -> tuple[RuleResult, list[EvidenceSpan]]:
    pattern = _pattern(_terms(criterion))
    scoped = _source_attributes(criterion, grounded, pattern)
    assessment = assess_fact(criterion, scoped, as_of, require_confirmation=False)
    if isinstance(criterion, SkillSpecificExperienceCriterion) and assessment.state == "not_demonstrated":
        # Explicit lack of a skill can establish a zero. A bare skill listing leaves duration unknown.
        target_skill = criterion.evaluation_config.skill
        related = [
            a
            for a in scoped
            if a.scoreable
            and matches_skill(target_skill, a)
            and not (a.claim_context.negated and is_context_specific_denial(target_skill, a))
        ]
        contrary = [str(a.id) for a in related if a.claim_context.negated]
        if contrary and len(contrary) == len(related):
            assessment = result("contradicted", "explicit_contrary", contrary)
    citations = [span for attr_id in assessment.evidence_ids for span in by_id[attr_id].evidence]
    if (
        isinstance(criterion, SkillPresenceCriterion)
        and assessment.state in ("not_demonstrated", "needs_review")
        and pattern is not None
        and _has_ungrounded_skill_claim(criterion, raw_attributes, pattern, blocks)
    ):
        positive_spans, denial_spans = _matching_source_spans(pattern, blocks)
        if denial_spans and not positive_spans:
            return result("contradicted", "explicit_contrary"), denial_spans
        if denial_spans and positive_spans:
            return result("conflicting_evidence", "conflicting_claims"), [
                *positive_spans,
                *denial_spans,
            ]
        if positive_spans:
            return (
                result(
                    "supported",
                    "explicit_presence",
                    facts={"matched_skills": [canonical_skill(criterion.evaluation_config.skill)]},
                ),
                positive_spans,
            )
    if assessment.points is None and not citations:
        citations = _nearby_passage(pattern, blocks)
        if citations:
            reason = (
                "undated_skill_mention"
                if isinstance(criterion, SkillSpecificExperienceCriterion)
                else "related_passage"
            )
            assessment = result("needs_review", reason, facts=assessment.facts)
    return assessment, citations


def evaluate_cv(
    criteria: Sequence[Criterion],
    attributes: Sequence[ReviewedAttributeRead],
    blocks: dict[str, str],
    as_of: date,
    work_evidence: dict[str, WorkEvidenceResult] | None = None,
) -> tuple[list[dict[str, Any]], list[str], Decimal | None]:
    grounded = [
        attr.model_copy(
            update={
                "evidence": [
                    span
                    for span in attr.evidence
                    if exact_span(blocks, span.block_id, span.start, span.end, span.excerpt)
                ]
            }
        )
        for attr in attributes
    ]
    by_id = {str(attr.id): attr for attr in grounded}
    block_order = {anchor: order for order, anchor in enumerate(blocks)}
    breakdown: list[dict[str, Any]] = []
    required_gaps: list[str] = []
    weighted: list[WeightedResult] = []
    for criterion in criteria:
        if criterion.weight == 0:
            continue
        if isinstance(criterion, WorkEvidenceCriterion):
            evidence = work_evidence.get(str(criterion.id)) if work_evidence is not None else None
            assessment, citations = assess_work_evidence(evidence, blocks)
        else:
            variants = criterion_variants(criterion)
            outcomes = [
                (
                    variant,
                    *_assess_grounded_criterion(
                        variant, grounded, attributes, by_id, blocks, as_of
                    ),
                )
                for variant in variants
            ]
            _, assessment, citations = max(
                outcomes, key=lambda outcome: alternative_preference(outcome[1])
            )
            if len(variants) > 1 and assessment.points is None:
                contradicted = [
                    (variant, res, spans)
                    for variant, res, spans in outcomes
                    if res.state == "contradicted"
                ]
                if contradicted:
                    denied = [
                        str(getattr(variant.evaluation_config, "skill", variant.name))
                        for variant, _, _ in contradicted
                    ]
                    unresolved = [
                        str(getattr(variant.evaluation_config, "skill", variant.name))
                        for variant, res, _ in outcomes
                        if res.state != "contradicted" and res.points is None
                    ]
                    citations = [
                        *citations,
                        *(span for _, _, spans in contradicted for span in spans),
                    ]
                    assessment = RuleResult(
                        state=assessment.state,
                        points=assessment.points,
                        reasons=assessment.reasons,
                        evidence_ids=assessment.evidence_ids,
                        facts={
                            **assessment.facts,
                            "contradicted_skills": denied,
                            "unresolved_alternatives": unresolved,
                        },
                    )
        unique = {(span.block_id, span.start, span.end): span for span in citations}
        weighted.append(WeightedResult(criterion.priority, criterion.weight, assessment))
        if criterion.priority == "mandatory" and assessment.state != "supported":
            required_gaps.append(criterion.name)
        breakdown.append(
            {
                "criterion_id": str(criterion.id),
                "name": criterion.name,
                "priority": criterion.priority,
                "maximum_points": criterion.weight,
                "earned_points": criterion.weight * (assessment.points or 0) / 100,
                "state": assessment.state,
                "reason": _reason(criterion, assessment),
                "reason_code": assessment.reasons[0],
                "facts": assessment.facts,
                "citations": [
                    span.model_dump()
                    for span in sorted(
                        unique.values(),
                        key=lambda span: (block_order[span.block_id], span.start, span.end),
                    )
                ],
            }
        )
    return breakdown, required_gaps, aggregate(weighted).demonstrated_match
