"""T010 exact evidence validation and citation checking."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self

from app.modules.evaluation.matching import (
    skill_search_terms,
)
from app.modules.evaluation.matching import (
    term_in_text as _term_in_text,
)

if TYPE_CHECKING:
    from app.modules.documents.schema import EvidenceSpan, ExtractedAttribute


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _attr_value(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def evidence_supports_claim(attribute: ExtractedAttribute | Any) -> bool:
    """Verify that cited excerpts lexically support the extracted claim facts."""
    kind = str(_attr_value(attribute, "kind", "") or "")
    facts = _attr_value(attribute, "facts", None)
    evidence = _attr_value(attribute, "evidence", None) or []
    excerpts = [
        str(_attr_value(span, "excerpt", "") or "")
        for span in evidence
        if _attr_value(span, "excerpt", None)
    ]
    if not excerpts or facts is None:
        return False
    combined = "\n".join(excerpts)
    combined_norm = _normalize_whitespace(combined)

    if kind == "skill":
        if bool(_attr_value(facts, "semantic_only", False)):
            return True
        raw_name = _attr_value(facts, "name") or _attr_value(facts, "canonical_name") or ""
        terms = skill_search_terms(str(raw_name))
        return bool(terms) and any(_term_in_text(term, combined) for term in terms)

    if kind == "employment":
        candidates: list[str] = []
        for field in ("title", "employer", "industry", "description"):
            val = _attr_value(facts, field)
            if val and str(val).strip():
                candidates.append(str(val).strip())
        for field in ("role_labels", "skills"):
            vals = _attr_value(facts, field) or []
            if isinstance(vals, list):
                for item in vals:
                    if item and str(item).strip():
                        if field == "skills":
                            candidates.extend(skill_search_terms(str(item)))
                        else:
                            candidates.append(str(item).strip())
        if not candidates:
            return False
        return any(
            _term_in_text(c, combined) or _normalize_whitespace(c) in combined_norm
            for c in candidates
        )

    if kind == "education":
        candidates = []
        for field in ("institution", "degree", "field_of_study"):
            val = _attr_value(facts, field)
            if val and str(val).strip():
                candidates.append(str(val).strip())
        if not candidates:
            return False
        return any(
            _term_in_text(c, combined) or _normalize_whitespace(c) in combined_norm
            for c in candidates
        )

    if kind == "certification":
        name = str(_attr_value(facts, "name") or "").strip()
        cred_id = str(_attr_value(facts, "credential_id") or "").strip()
        if name and (
            _term_in_text(name, combined)
            or _normalize_whitespace(name) in combined_norm
        ):
            return True
        if name:
            tokens = [t for t in re.findall(r"[A-Za-z0-9]+", name.casefold()) if len(t) >= 2]
            if len(tokens) >= 2 and all(_term_in_text(tok, combined) for tok in tokens):
                return True
        return bool(cred_id and _normalize_whitespace(cred_id) in combined_norm)

    if kind == "project":
        candidates = []
        for field in ("name", "role", "description"):
            val = _attr_value(facts, field)
            if val and str(val).strip():
                candidates.append(str(val).strip())
        skills = _attr_value(facts, "skills") or []
        if isinstance(skills, list):
            for s in skills:
                if s and str(s).strip():
                    candidates.extend(skill_search_terms(str(s)))
        return bool(candidates) and any(
            _term_in_text(c, combined) or _normalize_whitespace(c) in combined_norm
            for c in candidates
        )

    if kind == "achievement":
        for field in ("title", "description"):
            val = _attr_value(facts, field)
            if (
                val
                and str(val).strip()
                and (_term_in_text(str(val), combined) or _normalize_whitespace(str(val)) in combined_norm)
            ):
                return True
        return False

    return True


def exact_span(
    blocks: dict[str, str], block_id: str, start: int, end: int, excerpt: str
) -> bool:
    """Verify that an evidence citation exactly matches source block offsets and text."""
    text = blocks.get(block_id)
    return (
        text is not None
        and type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and bool(excerpt.strip())
        and text[start:end] == excerpt
    )


def repair_span_offsets(blocks: dict[str, str], span: EvidenceSpan) -> EvidenceSpan:
    """Locate an exact quote when it occurs only once in its cited block."""
    if exact_span(blocks, span.block_id, span.start, span.end, span.excerpt):
        return span
    source = blocks.get(span.block_id)
    if source is None or not span.excerpt.strip():
        return span
    start = source.find(span.excerpt)
    if start < 0 or source.find(span.excerpt, start + 1) >= 0:
        return span
    return span.model_copy(update={"start": start, "end": start + len(span.excerpt)})


def ground_skill_citation(blocks: dict[str, str], span: EvidenceSpan) -> EvidenceSpan:
    """Keep the verified source sentence or line around an abbreviated citation."""
    span = repair_span_offsets(blocks, span)
    if not exact_span(blocks, span.block_id, span.start, span.end, span.excerpt):
        return span
    source = blocks[span.block_id]
    start, end = 0, len(source)
    for boundary in re.finditer(r"[\r\n]+|(?<=[.!?])[^\S\r\n]+", source):
        if boundary.end() <= span.start:
            start = boundary.end()
        elif boundary.start() >= span.end:
            end = boundary.start()
            break
    excerpt = source[start:end].strip()
    if not excerpt or len(excerpt) > 500:
        return span
    start = source.index(excerpt, start, end)
    return span.model_copy(update={"start": start, "end": start + len(excerpt), "excerpt": excerpt})



class EvidenceValidationResult(tuple[bool, str | None]):
    """Result tuple (valid: bool, reason: str | None) supporting truthiness and unpacking."""

    def __new__(cls, valid: bool, reason: str | None = None) -> Self:
        return super().__new__(cls, (valid, reason))

    @property
    def valid(self) -> bool:
        return bool(self[0])

    @property
    def reason(self) -> str | None:
        return self[1]

    def __bool__(self) -> bool:
        return bool(self[0])


def validate_evidence(
    attribute: ExtractedAttribute | Any, blocks: dict[str, str]
) -> tuple[bool, str | None]:
    """Validate all evidence citations of an attribute against exact source block text."""
    evidence = (
        attribute.get("evidence")
        if isinstance(attribute, dict)
        else getattr(attribute, "evidence", None)
    )
    if not evidence:
        return EvidenceValidationResult(False, "missing_evidence")

    for span in evidence:
        if isinstance(span, dict):
            block_id = span.get("block_id")
            start = span.get("start")
            end = span.get("end")
            excerpt = span.get("excerpt")
        else:
            block_id = getattr(span, "block_id", None)
            start = getattr(span, "start", None)
            end = getattr(span, "end", None)
            excerpt = getattr(span, "excerpt", None)

        if block_id is None or start is None or end is None or excerpt is None:
            return EvidenceValidationResult(False, "invalid_evidence_format")

        if not exact_span(blocks, block_id, start, end, excerpt):
            return EvidenceValidationResult(False, f"invalid_span:{block_id}")

    if not evidence_supports_claim(attribute):
        return EvidenceValidationResult(False, "unrelated_evidence")

    return EvidenceValidationResult(True, None)
