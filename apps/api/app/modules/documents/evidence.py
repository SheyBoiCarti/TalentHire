"""T010 exact evidence validation and citation checking."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from app.modules.documents.schema import ExtractedAttribute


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
