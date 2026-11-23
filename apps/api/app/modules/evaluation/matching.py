"""Pure evaluation matching utilities (T015, T016, DUP-003).

Consolidated matching functions for skills, credentials, qualifications,
certifications, roles, and industries across rules, experience, and retrieval.
Imports only standard library and pure project types.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from app.modules.candidates.profile_schemas import ReviewedAttributeRead

ALIAS_REVISION: str = "aliases_v2"

# Explicit spelling variants. Keep unrelated skills distinct.
ALIASES_V1: dict[str, str] = {
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "js": "javascript",
    "javascript": "javascript",
    "java": "java",
    "sql": "sql",
    "automated tests": "automated testing",
    "automated testing": "automated testing",
}


def canonical_skill(value: str) -> str:
    """Normalize skill name using static dictionary; strip and casefold only."""
    cleaned = (value or "").strip().casefold()
    return ALIASES_V1.get(cleaned, cleaned)


def matches_skill(criterion_skill: str, attr: ReviewedAttributeRead | Any) -> bool:
    """Match a structured skill attribute against the criterion."""
    facts = getattr(attr, "facts", None) or {}
    if facts.get("semantic_only"):
        return False
    kind = getattr(attr, "kind", None)
    target = canonical_skill(criterion_skill)
    if kind == "skill":
        attr_name = facts.get("name") or facts.get("canonical_name") or ""
        return canonical_skill(str(attr_name)) == target
    if kind not in ("employment", "project"):
        return False

    skills = facts.get("skills") or []
    if not isinstance(skills, list) or not any(
        isinstance(skill, str) and canonical_skill(skill) == target for skill in skills
    ):
        return False

    # A skill inferred into a work record without a corresponding citation cannot count.
    return any(_skill_citations(target, attr))


def _skill_citations(target: str, attr: ReviewedAttributeRead | Any) -> list[str]:
    names = {target, *(alias for alias, canonical in ALIASES_V1.items() if canonical == target)}
    alternatives = "|".join(map(re.escape, sorted(names)))
    pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)
    citations: list[str] = []
    for span in getattr(attr, "evidence", None) or []:
        excerpt = span.get("excerpt", "") if isinstance(span, dict) else span.excerpt
        if isinstance(excerpt, str):
            citations.extend(
                line for line in re.split(r"(?<=[.!?;])\s+|[\r\n]+", excerpt)
                if pattern.search(line)
            )
    return citations


def _contextual_citations(skill: str, attr: ReviewedAttributeRead) -> list[str]:
    target = canonical_skill(skill)
    citations = _skill_citations(target, attr)
    listed = re.compile(r"^\s*(?:[-*•]\s*)?(?:skills|tools|technologies|competencies)\s*:", re.IGNORECASE)
    if attr.kind == "skill":
        return [
            citation
            for citation in citations
            if not listed.match(citation) and canonical_skill(citation.strip(" .\t-•*")) != target
        ]

    # An employment record may combine work examples with skills listings. Older
    # extractors also used self_reported_claim for records with first-person work.
    verbs = (
        r"achieved|applied|built|created|debugged|delivered|demonstrated|"
        r"deployed|designed|developed|implemented|improved|integrated|led|maintained|"
        r"managed|migrated|operated|optimized|tested|used|wrote"
    )
    pattern = (
        rf"^\s*(?:[-*•]\s*)?I\s+(?:personally\s+)?(?:{verbs}|automated)\b"
        if attr.claim_context.claim_type == "self_reported_claim"
        else rf"\b(?:{verbs}|I automated)\b"
    )
    action = re.compile(pattern, re.IGNORECASE)
    return [citation for citation in citations if not listed.match(citation) and action.search(citation)]


def has_work_context(skill: str, attr: ReviewedAttributeRead) -> bool:
    # Older confirmed skill attributes may cite a sentence without the exact skill name.
    if attr.kind == "skill" and not _skill_citations(canonical_skill(skill), attr):
        return True
    return bool(_contextual_citations(skill, attr))


def matched_context_terms(
    skill: str, terms: Sequence[Sequence[str]], attr: ReviewedAttributeRead
) -> list[str]:
    """Match all required terms within one cited work example that mentions the skill."""
    patterns = {
        " / ".join(group): re.compile(
            r"(?<!\w)(?:" + "|".join(
                r"[-\s]+".join(map(re.escape, term.split())) for term in group
            ) + r")(?!\w)",
            re.IGNORECASE,
        )
        for group in terms
    }
    matches = [
        [label for label, pattern in patterns.items() if pattern.search(citation)]
        for citation in _contextual_citations(skill, attr)
        if not re.search(
            r"\b(?:no|not|never|without)\b|n['’]t\b",
            citation,
            re.IGNORECASE,
        )
    ]
    return max(matches, key=len, default=[])


def matches_qualification(
    accepted_names: Sequence[str], attr: ReviewedAttributeRead | Any
) -> bool:
    """Match accepted qualification names against an education or certification attribute."""
    kind = getattr(attr, "kind", None)
    if kind not in ("education", "certification"):
        return False
    facts = getattr(attr, "facts", None) or {}
    accepted = {n.strip().casefold() for n in (accepted_names or []) if n}
    names = [
        str(facts.get("name") or "").strip().casefold(),
        str(facts.get("degree") or "").strip().casefold(),
        str(facts.get("field_of_study") or "").strip().casefold(),
    ]
    return any(n in accepted for n in names if n)


def matches_certification(
    accepted_names: Sequence[str], attr: ReviewedAttributeRead | Any
) -> bool:
    """Match accepted certification names against a certification attribute."""
    kind = getattr(attr, "kind", None)
    if kind != "certification":
        return False
    facts = getattr(attr, "facts", None) or {}
    accepted = {n.strip().casefold() for n in (accepted_names or []) if n}
    name = str(facts.get("name") or "").strip().casefold()
    return bool(name and name in accepted)


def matches_role(
    accepted_roles: Sequence[str], attr: ReviewedAttributeRead | Any
) -> bool:
    """Match accepted role labels or title against an employment attribute."""
    kind = getattr(attr, "kind", None)
    if kind != "employment":
        return False
    facts = getattr(attr, "facts", None) or {}
    accepted = {r.strip().casefold() for r in (accepted_roles or []) if r}
    title = str(facts.get("title") or "").strip().casefold()
    role_labels = [
        str(lbl).strip().casefold()
        for lbl in (facts.get("role_labels") or [])
        if lbl is not None
    ]
    return (bool(title) and title in accepted) or any(lbl in accepted for lbl in role_labels)


def matches_industry(
    accepted_industries: Sequence[str], attr: ReviewedAttributeRead | Any
) -> bool:
    """Match accepted industry names against an employment attribute."""
    kind = getattr(attr, "kind", None)
    if kind != "employment":
        return False
    facts = getattr(attr, "facts", None) or {}
    accepted = {i.strip().casefold() for i in (accepted_industries or []) if i}
    ind = str(facts.get("industry") or "").strip().casefold()
    return bool(ind) and ind in accepted
