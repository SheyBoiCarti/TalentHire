"""Benchmark metric arithmetic (T021).

Provides pure metric calculations for retrieval, extraction, and criterion agreement.
All denominators with 0 return None (explicit null), never perfect 1.0.
"""

from __future__ import annotations

from collections.abc import Sequence


def recall_at_k(expected: set[str], ranked: Sequence[str], k: int) -> float | None:
    """Recall at rank k with deduplication and explicit null for empty expected set.

    k <= 0 raises ValueError('k must be positive').
    Deduplicates ranked[:k] so repeated IDs do not inflate recall.
    """
    if k <= 0:
        raise ValueError("k must be positive")
    if not expected:
        return None
    # Deduplicate ranked[:k] preserving order so duplicate ranked IDs do not inflate recall
    deduped_ranked = set(dict.fromkeys(ranked[:k]))
    return len(expected.intersection(deduped_ranked)) / len(expected)


def reciprocal_rank(expected: set[str], ranked: Sequence[str]) -> float | None:
    """Reciprocal rank with deduplication and explicit null for empty expected set.

    Enumerates deduplicated ranked IDs starting at index 1.
    Returns 0.0 if no expected elements appear in ranked.
    """
    if not expected:
        return None
    return next(
        (1.0 / i for i, key in enumerate(dict.fromkeys(ranked), 1) if key in expected),
        0.0,
    )


def precision_recall(
    tp: int, fp: int, fn: int
) -> tuple[float | None, float | None]:
    """Precision and recall with non-negative integral validation and null denominators."""
    for name, val in (("tp", tp), ("fp", fp), ("fn", fn)):
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise ValueError(f"{name} must be a non-negative integer, got {val!r}")
    p = tp / (tp + fp) if (tp + fp) > 0 else None
    r = tp / (tp + fn) if (tp + fn) > 0 else None
    return (p, r)


def criterion_agreement(expected: Sequence[str], actual: Sequence[str]) -> float | None:
    """Exact six-state agreement across criteria with length validation and null for empty."""
    if len(expected) != len(actual):
        raise ValueError(
            f"Mismatched lengths: expected {len(expected)} items, actual {len(actual)} items"
        )
    if not expected:
        return None
    return sum(1 for e, a in zip(expected, actual) if e == a) / len(expected)


def unsupported_claim_rate(total_claims: int, unsupported_claims: int) -> float | None:
    """Unsupported claim rate: unsupported / total_claims, null if total_claims == 0."""
    for name, val in (("total_claims", total_claims), ("unsupported_claims", unsupported_claims)):
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise ValueError(f"{name} must be a non-negative integer, got {val!r}")
    if unsupported_claims > total_claims:
        raise ValueError("unsupported_claims cannot exceed total_claims")
    if total_claims == 0:
        return None
    return unsupported_claims / total_claims


def anchor_validity_rate(total_anchors: int, valid_anchors: int) -> float | None:
    """Anchor validity rate: valid / total_anchors, null if total_anchors == 0."""
    for name, val in (("total_anchors", total_anchors), ("valid_anchors", valid_anchors)):
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise ValueError(f"{name} must be a non-negative integer, got {val!r}")
    if valid_anchors > total_anchors:
        raise ValueError("valid_anchors cannot exceed total_anchors")
    if total_anchors == 0:
        return None
    return valid_anchors / total_anchors


def macro_average(values: Sequence[float | None]) -> float | None:
    """Macro-average of valid (non-None) values, null if none valid."""
    valid = [v for v in values if v is not None]
    if not valid:
        return None
    return sum(valid) / len(valid)
