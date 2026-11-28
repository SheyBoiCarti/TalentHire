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


WORK_VERBS = (
    r"achieved|administered|analyzed|applied|architected|authored|automated|built|configured|"
    r"created|debugged|delivered|demonstrated|deployed|designed|developed|executed|implemented|"
    r"improved|integrated|investigated|led|maintained|managed|migrated|operated|optimized|"
    r"performed|queried|resolved|tested|tuned|used|wrote"
)
SKILLS_LIST_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:technical\s+)?(?:skills?|technologies|tools?|tech stack|competencies|skills\s+inventory)\s*[:–-]"
    r"|\bskills\s+inventory\b",
    re.IGNORECASE,
)
FIRST_PERSON_WORK_RE = re.compile(
    rf"^\s*(?:[-*•]\s*)?I\s+(?:personally\s+)?(?:{WORK_VERBS})\b",
    re.IGNORECASE,
)
_FIRST_PERSON_ACTION_RE = re.compile(
    rf"\bI\s+(?:personally\s+)?(?:{WORK_VERBS})\b",
    re.IGNORECASE,
)
TEAM_SUBJECT_RE = re.compile(
    r"\b(?:my|our|the)\s+team\b|\bteam\s+(?:built|created|delivered|designed|developed|"
    r"implemented|maintained|managed|operated|owned|used|wrote|migrated|deployed)\b",
    re.IGNORECASE,
)
FIRST_PERSON_SUBJECT_RE = re.compile(r"\bI\b")
_GENERAL_NEGATION_RE = re.compile(
    r"\b(?:no|not|never|without|neither|nor|lack(?:s|ing)?)\b|n['’]t\b|"
    r"[:–-]\s*none\b|\bnone\s+(?:in|with|of)\b|"
    r"\bzero\s+(?:\w+\s+){0,2}(?:experience|knowledge|background|exposure|skills?)\b|"
    r"\bzero\s+(?:in|with|of)\b",
    re.IGNORECASE,
)


def skill_search_terms(name: str) -> list[str]:
    """Return raw, canonical, and accepted alias names for a skill."""
    raw = (name or "").strip()
    if not raw:
        return []
    canon = canonical_skill(raw)
    terms = {raw, canon}
    terms.update(alias for alias, target in ALIASES_V1.items() if target == canon)
    return sorted(t for t in terms if t)


def build_term_pattern(terms: Sequence[str]) -> re.Pattern[str] | None:
    """Compile a case-insensitive boundary-aware regex for multi-word or symbol terms."""
    parts: list[str] = []
    for term in sorted(set(terms)):
        cleaned = term.strip()
        if not cleaned:
            continue
        body = r"[\s\-]+".join(map(re.escape, cleaned.split()))
        prefix = r"(?<!\w)" if (cleaned[0].isalnum() or cleaned[0] == "_") else r"(?:^|(?<=[\s(\[/,;:\"'`]))"
        suffix = r"(?!\w)" if (cleaned[-1].isalnum() or cleaned[-1] == "_") else r"(?=$|(?=[\s)\]/,;:\"'!?`]))"
        parts.append(prefix + body + suffix)
    return re.compile("(?:" + "|".join(parts) + ")", re.IGNORECASE) if parts else None


def term_in_text(term: str, text: str) -> bool:
    """Return True if `term` appears in `text` with word/symbol boundaries."""
    if not text:
        return False
    pattern = build_term_pattern([term])
    return bool(pattern and pattern.search(text))


def is_skills_list_excerpt(text: str) -> bool:
    """Return True if every non-empty line in `text` is a bare skills/tools listing."""
    lines = [line.strip() for line in re.split(r"[\r\n]+", text) if line.strip()]
    return bool(lines) and all(SKILLS_LIST_LINE_RE.search(line) for line in lines)


def has_negation(text: str, term_pattern: re.Pattern[str] | None = None) -> bool:
    """Return True if `text` contains negation or skill-specific zero/none phrasing."""
    if _GENERAL_NEGATION_RE.search(text):
        return True
    if term_pattern is not None:
        zero_skill = re.search(rf"\bzero\s+(?:{term_pattern.pattern})\b", text, re.IGNORECASE)
        none_skill = re.search(rf"(?:{term_pattern.pattern})\s*[:–-]\s*none\b", text, re.IGNORECASE)
        if zero_skill or none_skill:
            return True
    return False


def is_team_attributed_sentence(text: str, term_pattern: re.Pattern[str] | None = None) -> bool:
    """Return True when `text` attributes the skill mention to a team without individual execution."""
    team_matches = list(TEAM_SUBJECT_RE.finditer(text))
    if not team_matches:
        return False
    if term_pattern is None:
        return not FIRST_PERSON_WORK_RE.search(text)
    skill_matches = list(term_pattern.finditer(text))
    if not skill_matches:
        return not FIRST_PERSON_WORK_RE.search(text)
    for skill_match in skill_matches:
        preceding_team = [tm for tm in team_matches if tm.start() < skill_match.start()]
        if preceding_team:
            last_team = preceding_team[-1]
            # Individual execution ("I used Python...") between team mention and skill overrides team attribution.
            between = text[last_team.end() : skill_match.start()]
            if not _FIRST_PERSON_ACTION_RE.search(between):
                return True
    return False


def has_first_person_skill_work(skill_name: str, text: str) -> bool:
    """Return True if `text` has a non-negated, non-team first-person work sentence naming `skill_name`."""
    pattern = build_term_pattern(skill_search_terms(skill_name))
    if pattern is None:
        return False
    for line in re.split(r"(?<=[.!?;])\s+|[\r\n]+", text):
        cleaned = line.strip()
        if not cleaned or SKILLS_LIST_LINE_RE.search(cleaned):
            continue
        if (
            FIRST_PERSON_WORK_RE.search(cleaned)
            and pattern.search(cleaned)
            and not has_negation(cleaned, pattern)
            and not is_team_attributed_sentence(cleaned, pattern)
        ):
            return True
    return False


def _skill_citations(target: str, attr: ReviewedAttributeRead | Any) -> list[str]:
    pattern = build_term_pattern(skill_search_terms(target))
    if pattern is None:
        return []
    citations: list[str] = []
    for span in getattr(attr, "evidence", None) or []:
        excerpt = span.get("excerpt", "") if isinstance(span, dict) else span.excerpt
        if isinstance(excerpt, str):
            citations.extend(
                line for line in re.split(r"(?<=[.!?;])\s+|[\r\n]+", excerpt)
                if pattern.search(line)
            )
    return citations


def is_first_person_work_citation(skill: str, attr: ReviewedAttributeRead) -> bool:
    """Return True if at least one cited skill sentence uses first-person action verbs."""
    if attr.claim_context.negated:
        return False
    target = canonical_skill(skill)
    pattern = build_term_pattern(skill_search_terms(target))
    for citation in _skill_citations(target, attr):
        if (
            not SKILLS_LIST_LINE_RE.search(citation)
            and canonical_skill(citation.strip(" .\t-•*")) != target
            and FIRST_PERSON_WORK_RE.search(citation)
            and not has_negation(citation, pattern)
            and not is_team_attributed_sentence(citation, pattern)
        ):
            return True
    return False


def _contextual_citations(skill: str, attr: ReviewedAttributeRead) -> list[str]:
    if attr.claim_context.negated:
        return []
    target = canonical_skill(skill)
    pattern = build_term_pattern(skill_search_terms(target))
    citations = _skill_citations(target, attr)
    if attr.kind == "skill":
        if attr.claim_context.claim_type == "self_reported_claim":
            return [
                citation
                for citation in citations
                if not SKILLS_LIST_LINE_RE.search(citation)
                and canonical_skill(citation.strip(" .\t-•*")) != target
                and FIRST_PERSON_WORK_RE.search(citation)
                and not has_negation(citation, pattern)
                and not is_team_attributed_sentence(citation, pattern)
            ]
        return [
            citation
            for citation in citations
            if not SKILLS_LIST_LINE_RE.search(citation)
            and canonical_skill(citation.strip(" .\t-•*")) != target
            and not has_negation(citation, pattern)
            and not is_team_attributed_sentence(citation, pattern)
        ]

    # An employment record may combine work examples with skills listings. Older
    # extractors also used self_reported_claim for records with first-person work.
    action_pattern = (
        FIRST_PERSON_WORK_RE
        if attr.claim_context.claim_type == "self_reported_claim"
        else re.compile(rf"\b(?:{WORK_VERBS})\b", re.IGNORECASE)
    )
    return [
        citation
        for citation in citations
        if not SKILLS_LIST_LINE_RE.search(citation)
        and action_pattern.search(citation)
        and not has_negation(citation, pattern)
        and not is_team_attributed_sentence(citation, pattern)
    ]


def has_work_context(skill: str, attr: ReviewedAttributeRead) -> bool:
    if attr.claim_context.negated:
        return False
    # Older confirmed skill attributes may cite a sentence without the exact skill name.
    if attr.kind == "skill" and not _skill_citations(canonical_skill(skill), attr):
        return True
    return bool(_contextual_citations(skill, attr))


def matched_context_terms(
    skill: str, terms: Sequence[Sequence[str]], attr: ReviewedAttributeRead
) -> list[str]:
    """Match all required terms within one cited work example that mentions the skill."""
    patterns = {
        " / ".join(group): pattern
        for group in terms
        if (pattern := build_term_pattern(group)) is not None
    }
    matches = [
        [label for label, pattern in patterns.items() if pattern.search(citation)]
        for citation in _contextual_citations(skill, attr)
        if not has_negation(citation)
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
