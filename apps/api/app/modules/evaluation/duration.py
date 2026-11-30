"""Pure calendar month duration calculations and policy (T016).

Implements calendar_month_union_v1: integer month indices, extrema bounds,
and union sets without double-counting.
Imports only standard library and Pydantic.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from app.modules.evaluation.types import RuleResult, result

Precision = Literal["day", "month", "year", "unknown"]
Relevance = Literal["include", "exclude", "unresolved"]


def month_index(year: int, month: int) -> int:
    """Return canonical integer month index."""
    return year * 12 + month


@dataclass(frozen=True)
class Endpoint:
    """Typed date endpoint with explicit precision."""

    value: str | None
    precision: Precision


@dataclass(frozen=True)
class WorkRecord:
    """Evidenced work period record for duration calculation."""

    id: str
    start: Endpoint
    end: Endpoint
    ongoing: bool
    work_type: str
    relevance: Relevance
    evidence_ids: tuple[str, ...]
    conflicting: bool = False


@dataclass(frozen=True)
class DurationConfig:
    """Configuration for duration evaluation."""

    minimum_months: int
    accepted_work_types: tuple[str, ...]
    duration_policy_version: str = "calendar_month_union_v1"


@dataclass(frozen=True)
class PeriodBounds:
    """Normalized lower and upper month sets for a single record."""

    lower: frozenset[int]
    upper: frozenset[int] | None
    reason: str | None = None


@dataclass(frozen=True)
class DurationResult:
    """Aggregated duration result across qualifying records."""

    confirmed_months: int
    possible_months: int | None
    lower: tuple[int, ...]
    upper: tuple[int, ...] | None
    included_ids: tuple[str, ...]
    excluded_ids: tuple[str, ...]
    unresolved_ids: tuple[str, ...]
    reasons: dict[str, str] = field(default_factory=dict)
    evidence_ids: tuple[str, ...] = field(default_factory=tuple)
    policy: str = "calendar_month_union_v1"
    as_of_date: date = field(default_factory=date.today)
    has_evidence: bool = False
    material_conflict: bool = False
    material_uncertainty: bool = False

    def to_facts(self) -> dict[str, Any]:
        return {
            "confirmed_months": self.confirmed_months,
            "possible_months": self.possible_months,
            "lower_count": len(self.lower),
            "upper_count": len(self.upper) if self.upper is not None else None,
            "included_ids": list(self.included_ids),
            "excluded_ids": list(self.excluded_ids),
            "unresolved_ids": list(self.unresolved_ids),
            "reasons": self.reasons,
            "policy": self.policy,
            "as_of_date": self.as_of_date.isoformat(),
            "material_conflict": self.material_conflict,
            "material_uncertainty": self.material_uncertainty,
        }


def _source_date_bound(
    val: str, precision: Precision, *, latest: bool
) -> tuple[int, int, int] | None:
    """Return the earliest or latest calendar date admitted by the source precision."""
    val = val.strip()
    if precision == "day":
        try:
            d = date.fromisoformat(val)
            return d.year, d.month, d.day
        except ValueError:
            return None
    elif precision == "month":
        m = re.match(r"^(\d{4})-(0[1-9]|1[0-2])$", val)
        if m:
            year, month = int(m.group(1)), int(m.group(2))
            return (year, month, monthrange(year, month)[1] if latest else 1)
    elif precision == "year":
        m = re.match(r"^(\d{4})$", val)
        if m:
            return (int(m.group(1)), 12, 31) if latest else (int(m.group(1)), 1, 1)
    return None


def endpoint_months(
    endpoint: Endpoint, is_start: bool, as_of_date: date
) -> tuple[tuple[int, ...], str | None]:
    """Parse strict ISO by precision and return candidate month indices, or ((), reason)."""
    if endpoint.precision == "unknown" or not endpoint.value or not endpoint.value.strip():
        return (), "unresolved_dates"

    val = endpoint.value.strip()
    cur_month_idx = month_index(as_of_date.year, as_of_date.month)

    if endpoint.precision == "month":
        match = re.match(r"^(\d{4})-(0[1-9]|1[0-2])$", val)
        if not match:
            return (), "invalid_date_format"
        y, m = int(match.group(1)), int(match.group(2))
        idx = month_index(y, m)
        if idx > cur_month_idx:
            return (), "future_date"
        return (idx,), None

    elif endpoint.precision == "day":
        try:
            d = date.fromisoformat(val)
        except ValueError:
            return (), "invalid_date_format"
        if d > as_of_date:
            return (), "future_date"
        idx = month_index(d.year, d.month)
        if is_start:
            if d.day != 1:
                idx += 1
        else:
            last_day = monthrange(d.year, d.month)[1]
            if d.day != last_day:
                idx -= 1
        return (idx,), None

    elif endpoint.precision == "year":
        match = re.match(r"^(\d{4})$", val)
        if not match:
            return (), "invalid_date_format"
        y = int(match.group(1))
        if y > as_of_date.year:
            return (), "future_date"
        start_m = month_index(y, 1)
        end_m = min(month_index(y, 12), cur_month_idx)
        if start_m > end_m:
            return (), "future_date"
        return tuple(range(start_m, end_m + 1)), None

    return (), "unresolved_dates"


def period_bounds(record: WorkRecord, as_of_date: date) -> PeriodBounds:
    """Calculate sound lower and plausible upper month buckets for a single work record."""
    if record.conflicting:
        return PeriodBounds(frozenset(), frozenset(), "conflicting_dates")

    cur_month_idx = month_index(as_of_date.year, as_of_date.month)
    completed_cap = cur_month_idx - 1

    # Normalization of start
    S, s_err = endpoint_months(record.start, is_start=True, as_of_date=as_of_date)
    if s_err:
        if s_err in ("invalid_date_format", "future_date"):
            return PeriodBounds(frozenset(), frozenset(), s_err)
        return PeriodBounds(frozenset(), None, s_err)

    # Check source ordering independently of rounding to complete months.
    inverted = False
    if record.start.value and record.end.value:
        earliest_start = _source_date_bound(record.start.value, record.start.precision, latest=False)
        latest_end = _source_date_bound(record.end.value, record.end.precision, latest=True)
        inverted = bool(earliest_start and latest_end and earliest_start > latest_end)

    if record.ongoing:
        # Check if source end date conflicts with ongoing
        if record.end.value and record.end.precision != "unknown":
            E_check, e_err = endpoint_months(record.end, is_start=False, as_of_date=as_of_date)
            if not e_err and E_check and inverted:
                return PeriodBounds(frozenset(), frozenset(), "conflicting_dates")

        # Ongoing replaces E with pinned completed month (current month - 1)
        if min(S) > completed_cap:
            return PeriodBounds(frozenset(), frozenset(), None)

        valid_S = tuple(s for s in S if s <= completed_cap)
        if not valid_S:
            return PeriodBounds(frozenset(), frozenset(), None)

        # If any valid start date in S exceeds completed_cap (e.g. year-only precision in current year),
        # the latest possible start month could be after completed_cap, so confirmed lower bound is 0.
        lo = range(max(S), completed_cap + 1) if max(S) <= completed_cap else range(0)
        hi = range(min(valid_S), completed_cap + 1)
        return PeriodBounds(frozenset(lo), frozenset(hi), None)

    # Closed record
    E, e_err = endpoint_months(record.end, is_start=False, as_of_date=as_of_date)
    if e_err:
        if e_err in ("invalid_date_format", "future_date"):
            return PeriodBounds(frozenset(), frozenset(), e_err)
        return PeriodBounds(frozenset(), None, e_err)

    if inverted:
        return PeriodBounds(frozenset(), frozenset(), "inverted_dates")

    # Lower bound: max(S) to min(E)
    lo_closed = range(max(S), min(E) + 1) if max(S) <= min(E) else range(0)
    # Upper bound: min(S) to max(E)
    hi_closed = range(min(S), max(E) + 1) if min(S) <= max(E) else range(0)
    return PeriodBounds(frozenset(lo_closed), frozenset(hi_closed), None)


def calculate_duration(
    records: Sequence[WorkRecord],
    config: DurationConfig,
    as_of_date: date,
) -> DurationResult:
    """Union calendar month indices across qualifying records according to policy."""
    included_ids: list[str] = []
    excluded_ids: list[str] = []
    unresolved_ids: list[str] = []
    reasons: dict[str, str] = {}
    evidence_ids: set[str] = set()

    union_lower: set[int] = set()
    union_upper: set[int] = set()
    upper_unbounded = False
    material_conflict = False
    plausible_unresolved_evidence = False

    for record in records:
        if record.relevance == "exclude":
            excluded_ids.append(record.id)
            reasons[record.id] = "excluded_relevance"
            continue

        restrict_work_types = bool(config.accepted_work_types)
        if (
            restrict_work_types
            and record.work_type != "unknown"
            and record.work_type not in config.accepted_work_types
        ):
            excluded_ids.append(record.id)
            reasons[record.id] = "unaccepted_work_type"
            continue

        if (restrict_work_types and record.work_type == "unknown") or record.relevance == "unresolved":
            unresolved_ids.append(record.id)
            reasons[record.id] = (
                "unknown_work_type"
                if (restrict_work_types and record.work_type == "unknown")
                else "unresolved_relevance"
            )
            bounds = period_bounds(record, as_of_date)
            if bounds.upper is not None:
                union_upper.update(bounds.upper)
                if len(bounds.upper) > 0:
                    plausible_unresolved_evidence = True
            else:
                upper_unbounded = True
                plausible_unresolved_evidence = True
            evidence_ids.update(record.evidence_ids)
            continue

        # Record is candidate for inclusion
        bounds = period_bounds(record, as_of_date)
        if record.conflicting or bounds.reason == "conflicting_dates":
            unresolved_ids.append(record.id)
            reasons[record.id] = "conflicting_dates"
            material_conflict = True
            evidence_ids.update(record.evidence_ids)
            continue

        if bounds.reason in ("inverted_dates", "future_date"):
            unresolved_ids.append(record.id)
            reasons[record.id] = bounds.reason
            evidence_ids.update(record.evidence_ids)
            continue

        if bounds.reason:
            unresolved_ids.append(record.id)
            reasons[record.id] = bounds.reason
            evidence_ids.update(record.evidence_ids)
            if bounds.upper is None:
                upper_unbounded = True
                plausible_unresolved_evidence = True
            continue

        # Valid included record
        included_ids.append(record.id)
        evidence_ids.update(record.evidence_ids)
        union_lower.update(bounds.lower)
        if bounds.upper is not None:
            union_upper.update(bounds.upper)
        else:
            upper_unbounded = True
            plausible_unresolved_evidence = True

    confirmed_months = len(union_lower)
    possible_months = None if upper_unbounded else len(union_upper)
    has_evidence = bool(included_ids or unresolved_ids)

    # Material uncertainty: lower < threshold and (upper is None or upper >= threshold)
    # and there is either unresolved evidence or positive upper potential
    material_uncertainty = (
        confirmed_months < config.minimum_months
        and (possible_months is None or possible_months >= config.minimum_months)
        and (
            plausible_unresolved_evidence
            or (possible_months is None)
            or (possible_months > confirmed_months)
        )
    )

    return DurationResult(
        confirmed_months=confirmed_months,
        possible_months=possible_months,
        lower=tuple(sorted(union_lower)),
        upper=tuple(sorted(union_upper)) if not upper_unbounded else None,
        included_ids=tuple(sorted(included_ids)),
        excluded_ids=tuple(sorted(excluded_ids)),
        unresolved_ids=tuple(sorted(unresolved_ids)),
        reasons=reasons,
        evidence_ids=tuple(sorted(evidence_ids)),
        policy=config.duration_policy_version,
        as_of_date=as_of_date,
        has_evidence=has_evidence,
        material_conflict=material_conflict,
        material_uncertainty=material_uncertainty,
    )


def assess_duration(duration: DurationResult, minimum_months: int) -> RuleResult:
    """Map aggregated duration result to deterministic RuleResult."""
    facts = duration.to_facts()
    if duration.material_conflict:
        return result("conflicting_evidence", "conflicting_dates", duration.evidence_ids, facts=facts)
    if duration.has_evidence and duration.confirmed_months >= minimum_months:
        return result("supported", "minimum_demonstrated", duration.evidence_ids, facts=facts)
    if duration.material_uncertainty:
        return result("needs_review", "threshold_uncertain", duration.evidence_ids, facts=facts)
    if duration.confirmed_months > 0:
        return result("partially_supported", "below_minimum", duration.evidence_ids, facts=facts)
    return result("not_demonstrated", "no_demonstrated_months", duration.evidence_ids, facts=facts)
