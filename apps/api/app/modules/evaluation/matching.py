"""Pure evaluation matching utilities (T015, T016, DUP-003).

Consolidated matching functions for skills, credentials, qualifications,
certifications, roles, and industries across rules, experience, and retrieval.
Imports only standard library and pure project types.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.modules.candidates.profile_schemas import ReviewedAttributeRead

ALIAS_REVISION: str = "aliases_v1"

# Static v1 alias dictionary: maps postgres, postgresql -> postgresql;
# js, javascript -> javascript; java -> java; sql -> sql.
ALIASES_V1: dict[str, str] = {
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "js": "javascript",
    "javascript": "javascript",
    "java": "java",
    "sql": "sql",
}


def canonical_skill(value: str) -> str:
    """Normalize skill name using static dictionary; strip and casefold only."""
    cleaned = (value or "").strip().casefold()
    return ALIAS_REVISION and ALIASES_V1.get(cleaned, cleaned)


def matches_skill(criterion_skill: str, attr: ReviewedAttributeRead | Any) -> bool:
    """Match criterion skill against an attribute.

    Allows attributes marked with `facts.semantic_only = True` to match so they can
    enter the evaluation pipeline and trigger review branches.
    """
    facts = getattr(attr, "facts", None) or {}
    if facts.get("semantic_only"):
        return True
    kind = getattr(attr, "kind", None)
    if kind != "skill":
        return False
    target = canonical_skill(criterion_skill)
    attr_name = facts.get("name") or facts.get("canonical_name") or ""
    return canonical_skill(str(attr_name)) == target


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
