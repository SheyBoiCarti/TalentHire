"""T010 exact evidence validation and citation checking."""

from __future__ import annotations

import calendar
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self

from app.modules.documents.schema import DateSpec, EvidenceSpan
from app.modules.evaluation.matching import (
    build_term_pattern,
    skill_search_terms,
)
from app.modules.evaluation.matching import (
    term_in_text as _term_in_text,
)

if TYPE_CHECKING:
    from app.modules.documents.schema import ExtractedAttribute


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _attr_value(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _token_variants(token: str) -> list[str]:
    variants = [token]
    if token.endswith("ization") and len(token) > 9:
        stem = token[:-7]
        variants.extend([f"{stem}ize", f"{stem}ized", f"{stem}izing", f"{stem}er", f"{stem}ers"])
    elif token.endswith("ment") and len(token) > 6:
        stem = token[:-4]
        variants.extend([stem, f"{stem}s", f"{stem}ing", f"{stem}ed"])
    elif token.endswith("ing") and len(token) > 5:
        stem = token[:-3]
        variants.extend([stem, f"{stem}s", f"{stem}ed", f"{stem}er", f"{stem}ers", f"{stem}e"])
    elif token.endswith("ed") and len(token) > 4:
        variants.extend([token[:-2], token[:-1]])
    elif token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        variants.append(token[:-1])
    return variants


def _skill_supported_by_text(raw_name: str, text: str) -> bool:
    terms = skill_search_terms(raw_name)
    if terms and any(_term_in_text(term, text) for term in terms):
        return True
    tokens = [tok for tok in re.findall(r"[A-Za-z0-9]+", raw_name.casefold()) if len(tok) >= 2]
    if len(tokens) < 2:
        return False
    return all(any(_term_in_text(variant, text) for variant in _token_variants(tok)) for tok in tokens)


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
        return _skill_supported_by_text(str(raw_name), combined)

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


def resolve_span_or_split(blocks: dict[str, str], span: EvidenceSpan) -> list[EvidenceSpan]:
    """Resolve offsets for a unique quote, or split a noncontiguous multi-line quote into unique verbatim spans."""
    if exact_span(blocks, span.block_id, span.start, span.end, span.excerpt):
        return [span]
    repaired = repair_span_offsets(blocks, span)
    if exact_span(blocks, repaired.block_id, repaired.start, repaired.end, repaired.excerpt):
        return [repaired]

    source = blocks.get(span.block_id)
    if source is None or "\n" not in span.excerpt:
        return [span]

    lines = [line.strip() for line in span.excerpt.splitlines() if line.strip()]
    if len(lines) < 2:
        return [span]

    positions: list[tuple[int, int]] = []
    for line in lines:
        pos = source.find(line)
        if pos < 0 or source.find(line, pos + 1) >= 0:
            return [span]
        if positions and pos < positions[-1][1]:
            return [span]
        positions.append((pos, pos + len(line)))

    # Merge consecutive lines that are contiguous in the source block.
    groups: list[tuple[int, int]] = [positions[0]]
    for start, end in positions[1:]:
        prev_start, prev_end = groups[-1]
        if not source[prev_end:start].strip():
            groups[-1] = (prev_start, end)
        else:
            groups.append((start, end))

    return [
        EvidenceSpan(
            block_id=span.block_id,
            start=gs,
            end=ge,
            excerpt=source[gs:ge],
        )
        for gs, ge in groups
    ]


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


def resolve_attribute_evidence(
    blocks: dict[str, str], attribute: ExtractedAttribute | Any
) -> list[EvidenceSpan]:
    """Resolve and normalize all evidence spans for an attribute without duplicating identical spans."""
    kind = str(_attr_value(attribute, "kind", "") or "")
    raw_spans = _attr_value(attribute, "evidence", None) or []
    resolved: list[EvidenceSpan] = []
    seen: set[tuple[str, int, int]] = set()
    for raw in raw_spans:
        span = raw if isinstance(raw, EvidenceSpan) else EvidenceSpan.model_validate(raw)
        pieces = resolve_span_or_split(blocks, span)
        for piece in pieces:
            if kind == "skill":
                piece = ground_skill_citation(blocks, piece)
            key = (piece.block_id, piece.start, piece.end)
            if key not in seen:
                seen.add(key)
                resolved.append(piece)
    return resolved


def ground_date_in_source(endpoint: Any, source: str) -> dict[str, Any] | None:
    """Verify a date value and precision against the cited excerpt text."""
    if isinstance(endpoint, DateSpec):
        raw: Any = endpoint.model_dump()
    elif isinstance(endpoint, Mapping):
        raw = dict(endpoint)
    else:
        return None
    try:
        date_spec = DateSpec.model_validate(raw)
    except ValueError:
        return None
    if not date_spec.value or date_spec.precision == "unknown":
        return None
    year, *parts = date_spec.value.split("-")
    if not re.search(rf"\b{year}\b", source):
        return None
    if not parts:
        return date_spec.model_dump()

    month = int(parts[0])
    month_names = [calendar.month_name[month], calendar.month_abbr[month]]
    month_token = rf"(?:0?{month}|{'|'.join(month_names)})"
    separator = r"[\s.,/-]+"
    year_month = rf"(?:{year}{separator}{month_token}|{month_token}{separator}{year})"
    day = int(parts[1]) if len(parts) > 1 else None
    full_date = rf"(?:{year}{separator}{month_token}{separator}0?{day}|{month_token}{separator}0?{day}{separator}{year}|0?{day}{separator}{month_token}{separator}{year})"
    if day and re.search(rf"\b{full_date}\b", source, re.IGNORECASE):
        return date_spec.model_dump()
    if re.search(rf"\b{year_month}\b", source, re.IGNORECASE):
        return {"value": f"{year}-{month:02d}", "precision": "month"}
    return {"value": year, "precision": "year"}


def field_in_source(value: str, source: str) -> bool:
    """Verify that a field value appears in the cited source text with word/symbol boundaries."""
    cleaned = re.sub(r"\s+", " ", value.strip())
    if not cleaned:
        return False
    pat = build_term_pattern([cleaned])
    return bool(pat and pat.search(source))


def ungrounded_fact_fields(attribute: ExtractedAttribute | Any) -> list[str]:
    """Identify scored fields on an employment or project attribute that lack source support in evidence."""
    kind = str(_attr_value(attribute, "kind", "") or "")
    if kind not in ("employment", "project"):
        return []
    facts = _attr_value(attribute, "facts", None)
    evidence = _attr_value(attribute, "evidence", None) or []
    if facts is None or not evidence:
        return []
    source = " ".join(
        str(_attr_value(span, "excerpt", "") or "")
        for span in evidence
        if _attr_value(span, "excerpt", None)
    )
    if not source.strip():
        return []

    gaps: list[str] = []
    has_year_in_source = bool(re.search(r"\b(?:19|20)\d{2}\b", source))

    for date_field in ("start_date", "end_date"):
        endpoint = _attr_value(facts, date_field)
        prec = _attr_value(endpoint, "precision", "unknown") if endpoint is not None else "unknown"
        val = _attr_value(endpoint, "value") if endpoint is not None else None
        if val and prec != "unknown":
            grounded = ground_date_in_source(endpoint, source)
            if grounded is None or grounded.get("precision") != prec:
                gaps.append(date_field)
        elif (
            kind == "employment"
            and has_year_in_source
            and (date_field == "start_date" or not bool(_attr_value(facts, "ongoing", False)))
        ):
            gaps.append(date_field)

    if kind == "employment":
        if bool(_attr_value(facts, "ongoing", False)) and not re.search(
            r"\b(present|current|now|ongoing)\b", source, re.IGNORECASE
        ):
            gaps.append("ongoing")
        work_type = _attr_value(facts, "work_type")
        if isinstance(work_type, str) and work_type != "unknown":
            wt_pat = build_term_pattern([work_type.replace("_", " ")])
            if wt_pat and not wt_pat.search(source):
                gaps.append("work_type")
        for field in ("title", "industry"):
            val = _attr_value(facts, field)
            if isinstance(val, str) and val.strip() and not field_in_source(val, source):
                gaps.append(field)
        role_labels = _attr_value(facts, "role_labels") or []
        if isinstance(role_labels, list) and any(
            isinstance(lbl, str) and lbl.strip() and not field_in_source(lbl, source)
            for lbl in role_labels
        ):
            gaps.append("role_labels")
    else:
        for field in ("name", "role"):
            val = _attr_value(facts, field)
            if isinstance(val, str) and val.strip() and not field_in_source(val, source):
                gaps.append(field)

    skills = _attr_value(facts, "skills") or []
    if isinstance(skills, list) and any(
        isinstance(s, str)
        and s.strip()
        and not _skill_supported_by_text(s, source)
        for s in skills
    ):
        gaps.append("skills")

    return gaps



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
