"""Deterministic attribute rendering for vector embeddings.

Emits stable sorted JSON containing allowlisted facts, kind, name, and context.
Excludes identity, candidate contact details, candidate names, whole CV text, and evidence filenames.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from app.modules.candidates.profile_models import ProfileAttribute
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.retrieval.aliases import canonical_skill

RENDER_REVISION = "v1"

AttributeRead = ReviewedAttributeRead

ALLOWLISTED_FIELDS: dict[str, set[str]] = {
    "skill": {"name", "canonical_name", "category", "proficiency", "years_of_experience"},
    "employment": {
        "title",
        "employer",
        "work_type",
        "start_date",
        "end_date",
        "ongoing",
        "industry",
        "role_labels",
        "skills",
        "location",
        "description",
    },
    "education": {
        "institution",
        "degree",
        "field_of_study",
        "start_date",
        "end_date",
        "grade",
    },
    "certification": {
        "name",
        "issuer",
        "issue_date",
        "expiry_date",
        "credential_id",
    },
    "project": {
        "name",
        "description",
        "role",
        "start_date",
        "end_date",
        "skills",
    },
    "achievement": {
        "title",
        "description",
        "date",
        "issuer",
    },
}

# Forbidden keys that must NEVER be emitted
FORBIDDEN_KEYS: set[str] = {
    "candidate_id",
    "candidate_name",
    "display_name",
    "email",
    "phone",
    "contact",
    "address",
    "filename",
    "file_name",
    "safe_filename",
    "storage_key",
    "cv_text",
    "source_text",
    "evidence",
    "excerpt",
}


def _clean_fact_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, BaseModel):
        return _clean_fact_value(value.model_dump(mode="json"))
    if isinstance(value, dict):
        cleaned_dict = {}
        for k, v in value.items():
            if k in FORBIDDEN_KEYS:
                continue
            cleaned_v = _clean_fact_value(v)
            if cleaned_v is not None:
                cleaned_dict[k] = cleaned_v
        return cleaned_dict
    if isinstance(value, (list, tuple)):
        cleaned_list = []
        for item in value:
            cleaned_item = _clean_fact_value(item)
            if cleaned_item is not None:
                cleaned_list.append(cleaned_item)
        return cleaned_list
    return str(value)


def render_attribute(
    attribute: AttributeRead | ReviewedAttributeRead | ProfileAttribute | Any,
) -> str:
    """Render a scoreable attribute to a deterministic JSON string.

    Requirements:
    - Scoreable requires confirmed valid evidence (scoreable flag check).
    - Stable sorted JSON string with keys: 'context', 'facts', 'kind', 'name'.
    - Allowlisted factual fields only.
    - Exclude identity, candidate contact details, candidate names, evidence filenames/full CV text.
    """
    scoreable = getattr(attribute, "scoreable", False)
    if isinstance(attribute, dict):
        scoreable = attribute.get("scoreable", False)

    if not scoreable:
        raise ValueError("Cannot render unscoreable attribute")

    # Extract kind
    raw_kind = getattr(attribute, "kind", None)
    if raw_kind is None and isinstance(attribute, dict):
        raw_kind = attribute.get("kind")
    kind = str(raw_kind or "").lower()

    # Extract context
    raw_context = getattr(attribute, "claim_context", None)
    if raw_context is None and isinstance(attribute, dict):
        raw_context = attribute.get("claim_context") or attribute.get("context")

    if isinstance(raw_context, BaseModel):
        context_dict = raw_context.model_dump(mode="json")
    elif isinstance(raw_context, dict):
        context_dict = raw_context
    else:
        context_dict = {}

    context = {
        "claim_type": str(context_dict.get("claim_type") or "self_reported_claim"),
        "negated": bool(context_dict.get("negated") or False),
        "responsibility": str(context_dict.get("responsibility") or "individual"),
    }

    # Extract facts
    raw_facts = getattr(attribute, "facts", None)
    if raw_facts is None and isinstance(attribute, dict):
        raw_facts = attribute.get("facts")

    if isinstance(raw_facts, BaseModel):
        facts_dict = raw_facts.model_dump(mode="json")
    elif isinstance(raw_facts, dict):
        facts_dict = dict(raw_facts)
    else:
        facts_dict = {}

    allowed = ALLOWLISTED_FIELDS.get(kind, set())
    filtered_facts: dict[str, Any] = {}

    for k, v in facts_dict.items():
        if k in allowed and k not in FORBIDDEN_KEYS:
            cleaned_v = _clean_fact_value(v)
            if cleaned_v is not None:
                filtered_facts[k] = cleaned_v

    # Determine 'name'
    if kind == "skill":
        raw_name = str(facts_dict.get("name") or "").strip()
        canonical = canonical_skill(raw_name)
        name = canonical
        filtered_facts["canonical_name"] = canonical
        if raw_name:
            filtered_facts["name"] = raw_name
    elif kind == "employment":
        name = str(facts_dict.get("title") or facts_dict.get("role") or "").strip()
    elif kind == "education":
        name = str(facts_dict.get("degree") or facts_dict.get("field_of_study") or "").strip()
    elif kind == "certification" or kind == "project":
        name = str(facts_dict.get("name") or "").strip()
    elif kind == "achievement":
        name = str(facts_dict.get("title") or "").strip()
    else:
        name = str(facts_dict.get("name") or facts_dict.get("title") or "").strip()

    payload = {
        "context": context,
        "facts": filtered_facts,
        "kind": kind,
        "name": name,
    }

    return json.dumps(payload, sort_keys=True, separators=(",", ":"))
