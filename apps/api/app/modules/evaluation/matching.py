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
    rf"^\s*(?:[-*•]\s*)?I\s+(?:(?:personally|also|independently|directly|solely|actively)\s+)?(?:{WORK_VERBS})\b",
    re.IGNORECASE,
)
_FIRST_PERSON_ACTION_RE = re.compile(
    rf"\bI\s+(?:(?:personally|also|independently|directly|solely|actively)\s+)?(?:{WORK_VERBS})\b",
    re.IGNORECASE,
)
_ANY_WORK_VERB_RE = re.compile(rf"\b(?:{WORK_VERBS})\b", re.IGNORECASE)
TEAM_SUBJECT_RE = re.compile(
    r"\b(?:my|our|the|a|an|this|that)\s+team\b|\bteams?\s+(?:built|created|delivered|designed|developed|"
    r"implemented|maintained|managed|operated|owned|used|wrote|migrated|deployed|automated|ran|performed)\b",
    re.IGNORECASE,
)
_NON_CANDIDATE_NOUNS = (
    r"colleagues?|teammates?|coworkers?|co-workers?|peers?|partners?|contractors?|vendors?|"
    r"consultants?|mentors?|managers?|supervisors?|engineers?|developers?|programmers?|"
    r"analysts?|scientists?|architects?|interns?|members?|staff|team|others|someone|somebody|"
    r"anyone|everyone|everybody|they|he|she"
)
_NON_CANDIDATE_ACTOR_RE = re.compile(
    rf"\b(?:(?:my|our|the|a|an|this|that|engineering|platform|data|product|ops|devops|backend|frontend|analytics)\s+team\b"
    rf"|we\b"
    rf"|(?:(?:a|an|the|my|our|one|another|other|some|several|many|fellow|external|junior|senior|lead|staff|principal)\s+)?(?:{_NON_CANDIDATE_NOUNS})"
    rf"\s+(?:who\s+|that\s+)?(?:(?:also|only|primarily|actively|regularly|often|actually|personally|then|later|previously|had|have|has|were|was|would|could|did|can|may|might)\s+)*"
    rf"(?:{WORK_VERBS}|worked|assisted|helped|contributed|owned|ran|supported|handled|took|provided))",
    re.IGNORECASE,
)
_PASSIVE_NON_CANDIDATE_RE = re.compile(
    rf"\bby\s+(?:(?:a|an|the|my|our|another|other)\s+)?(?:{_NON_CANDIDATE_NOUNS}|them|him|her)\b",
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
_NON_CONTEXT_TRAILING_WORD = (
    r"(?:and|or|nor|but|yet|so|though|although|while|because|since|as|if|when|where|that|which|who|"
    r"experience|knowledge|skills?|background|exposure|evidence|work|familiarity|proficiency|expertise|"
    r"well|much|enough|deeply|extensively|thoroughly|professionally|directly|personally|actually|really|truly|"
    r"before|ever|never|either|neither|too|also|anymore|already|today|now|recently|lately|previously|earlier|formerly|here|there)"
)
_NON_CONTEXT_PREP_PHRASE = (
    r"(?:in|for|on|at|with|during|over)\s+(?:(?:my|our|the|a|an|this|that|any)\s+)*"
    r"(?:career|life|work|job|jobs|school|university|college|education|studies|general|any|anything|all|"
    r"past|history|time|years|months|days|stage|role|roles|projects?|teams?|companies|industry)\b"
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


_SPLIT_CLAUSE_RE = re.compile(
    r";\s*"
    r"|,\s+(?=(?:while|whereas|although|though|but|yet|so|where|when|since|because|as)\b)"
    r"|\s+(?=(?:while|whereas|although|though|whenever)\b)"
    r"|,\s+(?=(?:I|we|they|he|she|(?:my|our|the|a|an|this|that)\s+team|(?:a|an|the|my|our|another|other)\s+(?:colleague|teammate|coworker|co-worker|peer|partner|manager|lead|mentor|engineer|developer|analyst|contractor|vendor)|colleagues|teammates|coworkers|co-workers|others|someone)\b)"
    r"|\s+(?:and|but)\s+(?=(?:I|we|they|he|she|(?:my|our|the|a|an|this|that)\s+team|(?:a|an|the|my|our|another|other)\s+(?:colleague|teammate|coworker|co-worker|peer|partner|manager|lead|mentor|engineer|developer|analyst|contractor|vendor)|colleagues|teammates|coworkers|co-workers|others|someone)\b)",
    re.IGNORECASE,
)


def _split_clauses(sentence: str) -> list[str]:
    return [part.strip() for part in _SPLIT_CLAUSE_RE.split(sentence) if part and part.strip()]


def _clause_non_candidate_actor(clause: str, term_pattern: re.Pattern[str] | None = None) -> bool:
    """Return True when `clause` attributes the action/skill to a team or third-party actor."""
    actors = list(_NON_CANDIDATE_ACTOR_RE.finditer(clause))
    passives = list(_PASSIVE_NON_CANDIDATE_RE.finditer(clause))
    if not actors and not passives:
        return False
    if term_pattern is None:
        return not _FIRST_PERSON_ACTION_RE.search(clause)
    skill_matches = list(term_pattern.finditer(clause))
    if not skill_matches:
        return not _FIRST_PERSON_ACTION_RE.search(clause)
    for skill_match in skill_matches:
        preceding_actors = [m for m in actors if m.start() < skill_match.start()]
        if preceding_actors:
            last_actor = preceding_actors[-1]
            between = clause[last_actor.end() : skill_match.start()]
            if not _FIRST_PERSON_ACTION_RE.search(between):
                return True
        if passives and not _FIRST_PERSON_ACTION_RE.search(clause[: skill_match.start()]):
            return True
    return False


def is_team_attributed_sentence(text: str, term_pattern: re.Pattern[str] | None = None) -> bool:
    """Return True when `text` attributes the skill mention to a team or third party without candidate execution."""
    clauses = _split_clauses(text)
    if term_pattern is None:
        return any(_clause_non_candidate_actor(clause, None) for clause in clauses)
    matching = [clause for clause in clauses if term_pattern.search(clause)]
    if not matching:
        return any(_clause_non_candidate_actor(clause, None) for clause in clauses)
    return all(_clause_non_candidate_actor(clause, term_pattern) for clause in matching)


def clause_non_candidate_actor(text: str) -> bool:
    """Return True if the final clause of `text` attributes its action to a team or third party."""
    clauses = _split_clauses(text)
    return bool(clauses and _clause_non_candidate_actor(clauses[-1], None))


def _clause_is_candidate_acted(
    clause: str,
    sentence: str,
    pattern: re.Pattern[str],
    *,
    require_first_person: bool,
) -> bool:
    """Verify the candidate is the actor of the clause connecting the work action to the skill."""
    if (
        not pattern.search(clause)
        or SKILLS_LIST_LINE_RE.search(clause)
        or has_negation(clause, pattern)
        or _clause_non_candidate_actor(clause, pattern)
    ):
        return False
    if require_first_person or FIRST_PERSON_SUBJECT_RE.search(sentence):
        return bool(_FIRST_PERSON_ACTION_RE.search(clause))
    return bool(_ANY_WORK_VERB_RE.search(clause))


def is_candidate_acted_skill_clause(skill_name: str, text: str) -> bool:
    """Return True if `text` has a non-negated, candidate-acted work clause naming `skill_name`."""
    if is_skills_list_excerpt(text):
        return False
    pattern = build_term_pattern(skill_search_terms(skill_name))
    if pattern is None:
        return False
    for line in re.split(r"(?<=[.!?;])\s+|[\r\n]+", text):
        cleaned = line.strip()
        if not cleaned or not pattern.search(cleaned) or is_skills_list_excerpt(cleaned):
            continue
        for clause in _split_clauses(cleaned):
            if _clause_is_candidate_acted(clause, cleaned, pattern, require_first_person=False):
                return True
    return False


def has_first_person_skill_work(skill_name: str, text: str) -> bool:
    """Return True if `text` has a non-negated, candidate-acted first-person work clause naming `skill_name`."""
    pattern = build_term_pattern(skill_search_terms(skill_name))
    if pattern is None:
        return False
    for line in re.split(r"(?<=[.!?;])\s+|[\r\n]+", text):
        cleaned = line.strip()
        if not cleaned or SKILLS_LIST_LINE_RE.search(cleaned):
            continue
        for clause in _split_clauses(cleaned):
            if _clause_is_candidate_acted(clause, cleaned, pattern, require_first_person=True):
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
    """Return True if at least one cited skill clause has first-person candidate action verbs."""
    if attr.claim_context.negated:
        return False
    target = canonical_skill(skill)
    pattern = build_term_pattern(skill_search_terms(target))
    if pattern is None:
        return False
    for citation in _skill_citations(target, attr):
        if SKILLS_LIST_LINE_RE.search(citation) or canonical_skill(citation.strip(" .\t-•*")) == target:
            continue
        for clause in _split_clauses(citation):
            if _clause_is_candidate_acted(clause, citation, pattern, require_first_person=True):
                return True
    return False


def _contextual_citations(skill: str, attr: ReviewedAttributeRead) -> list[str]:
    if attr.claim_context.negated:
        return []
    target = canonical_skill(skill)
    pattern = build_term_pattern(skill_search_terms(target))
    if pattern is None:
        return []
    citations = _skill_citations(target, attr)
    require_first_person = attr.claim_context.claim_type == "self_reported_claim"
    matched_clauses: list[str] = []
    for citation in citations:
        if SKILLS_LIST_LINE_RE.search(citation) or canonical_skill(citation.strip(" .\t-•*")) == target:
            continue
        # Reject the whole sentence if an appended denial clause negates part of the same claim
        # (e.g., "I built REST APIs with Python, never in production.").
        if has_negation(citation, pattern):
            continue
        for clause in _split_clauses(citation):
            if _clause_is_candidate_acted(
                clause,
                citation,
                pattern,
                require_first_person=require_first_person,
            ):
                matched_clauses.append(clause)
    return matched_clauses


def has_non_candidate_skill_actor(skill: str, attr: ReviewedAttributeRead | Any) -> bool:
    """Return True when cited clauses mention `skill` through a team or third-party actor without candidate action."""
    if _contextual_citations(skill, attr):
        return False
    if attr.claim_context.responsibility in {"team", "unknown"}:
        return True
    target = canonical_skill(skill)
    pattern = build_term_pattern(skill_search_terms(target))
    if pattern is None:
        return False
    for citation in _skill_citations(target, attr):
        if SKILLS_LIST_LINE_RE.search(citation) or has_negation(citation, pattern):
            continue
        for clause in _split_clauses(citation):
            if pattern.search(clause) and _clause_non_candidate_actor(clause, pattern):
                return True
    return False


def _is_context_qualified_denial_text(skill_pattern: re.Pattern[str], text: str) -> bool:
    """True when `text` denies a specific context/activity with the skill rather than general skill familiarity."""
    if not has_negation(text, skill_pattern):
        return False
    if re.search(
        rf"(?:never|not|haven['’]t|have\s+not|didn['’]t|did\s+not)\s+(?:performed|built|implemented|optimized|tuned|designed|written|managed|maintained)\s+.*?(?:{skill_pattern.pattern})",
        text,
        re.IGNORECASE,
    ):
        return True
    return bool(
        re.search(
            rf"(?:{skill_pattern.pattern})\s+(?!(?:{_NON_CONTEXT_PREP_PHRASE}|{_NON_CONTEXT_TRAILING_WORD}\b))"
            rf"(?:(?:in|for|on|at|with)\s+\w+|[a-z][a-z0-9_-]+(?:\s+[a-z][a-z0-9_-]+)?)",
            text,
            re.IGNORECASE,
        )
    )


def is_context_specific_denial(criterion_skill: str, attr: ReviewedAttributeRead | Any) -> bool:
    """Return True when a negated skill attribute denies a specific usage context rather than skill presence."""
    if getattr(attr, "kind", None) != "skill":
        return False
    ctx = getattr(attr, "claim_context", None)
    if not (ctx and getattr(ctx, "negated", False)):
        return False
    facts = getattr(attr, "facts", None) or {}
    if facts.get("semantic_only"):
        return False
    raw_name = str(facts.get("name") or facts.get("canonical_name") or "").strip()
    target = canonical_skill(criterion_skill)
    skill_pat = build_term_pattern(skill_search_terms(criterion_skill))
    if skill_pat is None:
        return False
    if canonical_skill(raw_name) != target:
        return bool(skill_pat.search(raw_name))
    excerpts = [
        (span.get("excerpt", "") if isinstance(span, dict) else span.excerpt)
        for span in (getattr(attr, "evidence", None) or [])
    ]
    joined = " ".join(e for e in excerpts if isinstance(e, str))
    return bool(joined and _is_context_qualified_denial_text(skill_pat, joined))


def matches_context_denial(
    criterion_skill: str,
    evidence_terms: Sequence[Sequence[str]],
    attr: ReviewedAttributeRead | Any,
) -> bool:
    """Match a negated skill attribute (including context-qualified names like 'SQL query optimization')."""
    if getattr(attr, "kind", None) != "skill":
        return False
    ctx = getattr(attr, "claim_context", None)
    if not (ctx and getattr(ctx, "negated", False)):
        return False
    facts = getattr(attr, "facts", None) or {}
    if facts.get("semantic_only"):
        return False
    raw_name = str(facts.get("name") or facts.get("canonical_name") or "").strip()
    target = canonical_skill(criterion_skill)
    skill_pat = build_term_pattern(skill_search_terms(criterion_skill))
    if skill_pat is None or not raw_name:
        return False
    excerpts = [
        (span.get("excerpt", "") if isinstance(span, dict) else span.excerpt)
        for span in (getattr(attr, "evidence", None) or [])
    ]
    combined = f"{raw_name}\n" + "\n".join(e for e in excerpts if isinstance(e, str))
    if canonical_skill(raw_name) == target:
        if not is_context_specific_denial(criterion_skill, attr):
            return True
    elif not skill_pat.search(raw_name):
        return False

    if not evidence_terms:
        return True
    return any(
        (term_pat := build_term_pattern(group)) is not None and term_pat.search(combined)
        for group in evidence_terms
    )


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
