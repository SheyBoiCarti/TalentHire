"""Pure evaluation scoring, aggregation, compatibility keys, and fingerprints (T017).

Only standard library and Pydantic types are imported here.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.evaluation.matching import ALIAS_REVISION
from app.modules.evaluation.types import RuleResult

RENDER_REVISION: str = "attribute_render_v1"
__all__ = ["ALIAS_REVISION"]

RULE_VERSION: str = "rules_v6"
SCORING_VERSION: str = "scoring_v1"


@dataclass(frozen=True)
class WeightedResult:
    """A single evaluated criterion with its priority and weight."""

    priority: str
    weight: int
    result: RuleResult


def _format_metric_decimal(val: Decimal | None) -> str | None:
    if val is None:
        return None
    if val == val.to_integral():
        return str(val.to_integral())
    return str(val)


@dataclass(frozen=True)
class Metrics:
    """Aggregated match and coverage metrics for an evaluation."""

    assessed_match: Decimal | None
    demonstrated_match: Decimal | None
    coverage: int
    mandatory_unresolved: bool
    coverage_review: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "assessed_match": _format_metric_decimal(self.assessed_match),
            "demonstrated_match": _format_metric_decimal(self.demonstrated_match),
            "coverage": self.coverage,
            "mandatory_unresolved": self.mandatory_unresolved,
            "coverage_review": self.coverage_review,
        }


def aggregate(items: Sequence[WeightedResult]) -> Metrics:
    """Aggregate weighted criterion results into match metrics with strict precision.

    An active criterion is one with weight > 0 or priority != "optional" (aligning with
    frontend criteria editor requirements and vacancy validation). If active criteria
    exist, their weights must sum to 100.
    """
    active = [i for i in items if i.weight > 0 or i.priority != "optional"]
    if active and sum(i.weight for i in active) != 100:
        raise ValueError("Active weights must total 100")

    assessed = [i for i in active if i.result.points is not None]
    coverage = sum(i.weight for i in assessed)
    total = sum(Decimal(i.weight) * Decimal(i.result.points) for i in assessed if i.result.points is not None)

    return Metrics(
        assessed_match=(
            (total / Decimal(coverage)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if coverage
            else None
        ),
        demonstrated_match=(
            (total / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if coverage
            else None
        ),
        coverage=coverage,
        mandatory_unresolved=any(
            i.priority == "mandatory" and i.result.state != "supported" for i in active
        ),
        coverage_review=coverage < 70,
    )


class CompatibilityKey(BaseModel):
    """Immutable evaluation comparability key."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    vacancy_id: UUID
    criteria_version_id: UUID
    embedding_generation_id: UUID | None
    rule_version: str
    scoring_version: str


class EvaluationInputs(BaseModel):
    """Complete frozen set of inputs required to reproduce an evaluation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    application_id: UUID
    profile_version_id: UUID
    criteria_version_id: UUID
    vacancy_id: UUID
    embedding_generation_id: UUID | None
    embedding_identity: str | None
    extraction_provenance: dict[str, Any]
    alias_revision: str
    render_revision: str
    rule_version: str
    scoring_version: str
    as_of_date: date
    desired_input_revision: int
    work_evidence_llm_revision: int | None = None


def compatibility_key(inputs: EvaluationInputs) -> CompatibilityKey:
    """Derive compatibility key from evaluation inputs."""
    return CompatibilityKey(
        vacancy_id=inputs.vacancy_id,
        criteria_version_id=inputs.criteria_version_id,
        embedding_generation_id=inputs.embedding_generation_id,
        rule_version=inputs.rule_version,
        scoring_version=inputs.scoring_version,
    )


def fingerprint(inputs: EvaluationInputs) -> str:
    """Produce deterministic SHA-256 fingerprint over complete evaluation inputs."""
    raw = json.dumps(
        inputs.model_dump(mode="json", exclude_none=True),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def comparable(a: Any, b: Any) -> bool:
    """Determine whether two evaluation results can be directly compared or ranked."""
    a_cur = getattr(a, "current", False)
    b_cur = getattr(b, "current", False)
    if not (a_cur and b_cur):
        return False

    a_key = getattr(a, "compatibility_key", None)
    b_key = getattr(b, "compatibility_key", None)
    if a_key is None or b_key is None:
        return False

    a_dict = a_key.model_dump(mode="json") if isinstance(a_key, BaseModel) else a_key
    b_dict = b_key.model_dump(mode="json") if isinstance(b_key, BaseModel) else b_key

    return bool(a_dict == b_dict)
