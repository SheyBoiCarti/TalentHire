"""T010 exact evidence validation and citation checking."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from app.modules.documents.schema import EvidenceSpan, ExtractedAttribute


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

    return EvidenceValidationResult(True, None)
