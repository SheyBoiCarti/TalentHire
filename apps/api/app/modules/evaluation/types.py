"""Pure evaluation types and result definitions (T015).

Only standard library and Pydantic types are imported here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.evaluation.matching import ALIAS_REVISION, ALIASES_V1, canonical_skill

__all__ = [
    "ALIASES_V1",
    "ALIAS_REVISION",
    "POINTS",
    "VALID_STATES",
    "RuleResult",
    "canonical_skill",
]

POINTS: dict[str, int | None] = {
    "supported": 100,
    "partially_supported": 50,
    "contradicted": 0,
    "not_demonstrated": None,
    "needs_review": None,
    "conflicting_evidence": None,
}

VALID_STATES = frozenset(POINTS.keys())

# An unmet skill leaves the criterion open if another accepted skill is unknown.
_ALTERNATIVE_PREFERENCE = {
    "supported": 5,
    "partially_supported": 4,
    "conflicting_evidence": 3,
    "needs_review": 2,
    "not_demonstrated": 1,
    "contradicted": 0,
}


@dataclass(frozen=True)
class RuleResult:
    """Immutable evaluation result for a single criterion."""

    state: str
    points: int | None
    reasons: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    facts: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.state not in VALID_STATES:
            raise ValueError(f"Invalid rule state: {self.state}")
        expected_points = POINTS[self.state]
        if self.points != expected_points:
            raise ValueError(
                f"Points {self.points} do not match state '{self.state}' (expected {expected_points})"
            )


def alternative_preference(outcome: RuleResult) -> tuple[int, int]:
    return _ALTERNATIVE_PREFERENCE[outcome.state], int(outcome.facts.get("confirmed_months", 0))


def result(
    state: str,
    reason: str,
    evidence_ids: Sequence[str] = (),
    facts: Mapping[str, Any] | None = None,
) -> RuleResult:
    """Convenience constructor enforcing state/points mapping and stable sorted evidence."""
    if state not in POINTS:
        raise ValueError(f"Unknown rule state: {state}")
    return RuleResult(
        state=state,
        points=POINTS[state],
        reasons=(reason,),
        evidence_ids=tuple(sorted({str(e) for e in evidence_ids})),
        facts=dict(facts) if facts else {},
    )
