"""Unit tests for calendar month duration calculations and policy (T016)."""

from datetime import date

import pytest

from app.modules.evaluation.duration import (
    DurationConfig,
    DurationResult,
    Endpoint,
    PeriodBounds,
    WorkRecord,
    assess_duration,
    calculate_duration,
    period_bounds,
)


@pytest.mark.parametrize(
    "start,end,precision,lower,upper",
    [
        ("2022-01", "2023-12", "month", 24, 24),
        ("2024-01-01", "2024-01-31", "day", 1, 1),
        ("2023-01-02", "2023-02-28", "day", 1, 1),
        ("2024-02-01", "2024-02-29", "day", 1, 1),
        ("2024-01-02", "2024-01-30", "day", 0, 0),
        ("2022", "2023", "year", 2, 24),
        ("2022", "2022", "year", 0, 12),
    ],
)
def test_month_policy(start: str, end: str, precision: str, lower: int, upper: int):
    record = WorkRecord(
        id="r1",
        start=Endpoint(start, precision),  # type: ignore[arg-type]
        end=Endpoint(end, precision),  # type: ignore[arg-type]
        ongoing=False,
        work_type="full_time",
        relevance="include",
        evidence_ids=("e1",),
    )
    bounds = period_bounds(record, date(2025, 1, 1))
    assert isinstance(bounds, PeriodBounds)
    assert len(bounds.lower) == lower
    assert bounds.upper is not None
    assert len(bounds.upper) == upper


@pytest.mark.parametrize(
    ("start", "end", "possible"),
    [
        (Endpoint("2020-07", "month"), Endpoint("2020", "year"), 6),
        (Endpoint("2020", "year"), Endpoint("2020-07", "month"), 7),
        (Endpoint("2020-07-15", "day"), Endpoint("2020", "year"), 5),
        (Endpoint("2020", "year"), Endpoint("2020-07-15", "day"), 6),
    ],
)
def test_mixed_precision_retains_plausible_months(start: Endpoint, end: Endpoint, possible: int):
    record = WorkRecord("mixed", start, end, False, "full_time", "include", ("e1",))
    duration = calculate_duration(
        [record], DurationConfig(possible, ("full_time",)), date(2025, 1, 1)
    )
    assert (duration.confirmed_months, duration.possible_months) == (0, possible)
    assert "inverted_dates" not in duration.reasons.values()
    assert assess_duration(duration, possible).state == "needs_review"


@pytest.mark.parametrize("as_of", [date(2024, 3, 1), date(2024, 3, 31)])
def test_ongoing_last_completed_month(as_of: date):
    record = WorkRecord(
        id="r_ongoing",
        start=Endpoint("2024-01", "month"),
        end=Endpoint(None, "unknown"),
        ongoing=True,
        work_type="full_time",
        relevance="include",
        evidence_ids=("e_ong",),
    )
    bounds = period_bounds(record, as_of)
    # Jan 2024 to Feb 2024 completed -> 2 months
    assert len(bounds.lower) == 2
    assert bounds.upper is not None
    assert len(bounds.upper) == 2


def test_ongoing_current_month_start_is_empty():
    record = WorkRecord(
        id="r_curr",
        start=Endpoint("2024-03-01", "day"),
        end=Endpoint(None, "unknown"),
        ongoing=True,
        work_type="full_time",
        relevance="include",
        evidence_ids=("e1",),
    )
    bounds = period_bounds(record, date(2024, 3, 15))
    assert len(bounds.lower) == 0
    assert bounds.upper is not None
    assert len(bounds.upper) == 0


def test_ongoing_current_year_year_only_precision_lower_bound_zero():
    """ISSUE-017: Ongoing role starting in current year with year-only precision produces 0 lower bound."""
    record = WorkRecord(
        id="r_year_ongoing",
        start=Endpoint("2026", "year"),
        end=Endpoint(None, "unknown"),
        ongoing=True,
        work_type="full_time",
        relevance="include",
        evidence_ids=("e1",),
    )
    bounds = period_bounds(record, date(2026, 6, 15))
    # June 2026 evaluated -> completed cap is May 2026 (5 months into the year).
    # Since year 2026 admits start months after May 2026, confirmed lower bound must be 0.
    assert len(bounds.lower) == 0
    assert bounds.lower == frozenset()
    # Upper bound considers earliest possible start (Jan 2026 to May 2026 = 5 months).
    assert bounds.upper is not None
    assert len(bounds.upper) == 5


def test_ongoing_prior_year_year_only_precision():
    """Ongoing role starting in prior year with year precision has positive lower bound."""
    record = WorkRecord(
        id="r_prior_year_ongoing",
        start=Endpoint("2025", "year"),
        end=Endpoint(None, "unknown"),
        ongoing=True,
        work_type="full_time",
        relevance="include",
        evidence_ids=("e1",),
    )
    bounds = period_bounds(record, date(2026, 6, 15))
    # Latest possible start is Dec 2025, completed cap is May 2026 -> 6 months (Dec 2025 to May 2026).
    assert len(bounds.lower) == 6
    # Earliest possible start is Jan 2025 -> 17 months (Jan 2025 to May 2026).
    assert bounds.upper is not None
    assert len(bounds.upper) == 17


def test_overlapping_intervals_union_without_double_counting():
    r1 = WorkRecord("r1", Endpoint("2022-01", "month"), Endpoint("2023-12", "month"), False, "full_time", "include", ("e1",))
    r2 = WorkRecord("r2", Endpoint("2023-01", "month"), Endpoint("2024-12", "month"), False, "full_time", "include", ("e2",))
    config = DurationConfig(minimum_months=30, accepted_work_types=("full_time",))
    res = calculate_duration([r1, r2], config, date(2025, 1, 1))
    assert res.confirmed_months == 36
    assert res.possible_months == 36


def test_overlap_union_commutative():
    r1 = WorkRecord("r1", Endpoint("2022-01", "month"), Endpoint("2023-12", "month"), False, "full_time", "include", ("e1",))
    r2 = WorkRecord("r2", Endpoint("2023-01", "month"), Endpoint("2024-12", "month"), False, "full_time", "include", ("e2",))
    config = DurationConfig(minimum_months=30, accepted_work_types=("full_time",))
    res1 = calculate_duration([r1, r2], config, date(2025, 1, 1))
    res2 = calculate_duration([r2, r1], config, date(2025, 1, 1))
    assert res1.confirmed_months == res2.confirmed_months
    assert res1.lower == res2.lower
    assert res1.upper == res2.upper


def test_uncertain_same_year_does_not_add_unnamed_month_to_another():
    # 2022 to 2022 has lower=empty, upper=12 months.
    r_uncertain = WorkRecord("r_u", Endpoint("2022", "year"), Endpoint("2022", "year"), False, "full_time", "include", ("eu",))
    # r_known is Jan 2023 to Dec 2023 (12 months)
    r_known = WorkRecord("r_k", Endpoint("2023-01", "month"), Endpoint("2023-12", "month"), False, "full_time", "include", ("ek",))
    config = DurationConfig(minimum_months=12, accepted_work_types=("full_time",))
    res = calculate_duration([r_uncertain, r_known], config, date(2025, 1, 1))
    # Confirmed months should be exactly 12 (from r_known), uncertain 2022 adds 0 to lower
    assert res.confirmed_months == 12
    assert res.possible_months == 24


def test_mixed_precision_year_day():
    record = WorkRecord("r_m", Endpoint("2022", "year"), Endpoint("2023-06-30", "day"), False, "full_time", "include", ("e1",))
    bounds = period_bounds(record, date(2025, 1, 1))
    # Lower: Dec 2022 to Jun 2023 -> 7 months
    # Upper: Jan 2022 to Jun 2023 -> 18 months
    assert len(bounds.lower) == 7
    assert bounds.upper is not None
    assert len(bounds.upper) == 18


def test_future_and_inverted_dates_review_reason():
    r_inverted = WorkRecord("r_inv", Endpoint("2024-05", "month"), Endpoint("2023-01", "month"), False, "full_time", "include", ("e1",))
    bounds_inv = period_bounds(r_inverted, date(2025, 1, 1))
    assert bounds_inv.reason == "inverted_dates"
    assert len(bounds_inv.lower) == 0

    r_future = WorkRecord("r_fut", Endpoint("2026-01", "month"), Endpoint("2026-12", "month"), False, "full_time", "include", ("e2",))
    bounds_fut = period_bounds(r_future, date(2025, 1, 1))
    assert bounds_fut.reason == "future_date"
    assert len(bounds_fut.lower) == 0


def test_missing_date_gives_upper_none():
    record = WorkRecord("r_miss", Endpoint(None, "unknown"), Endpoint("2023-12", "month"), False, "full_time", "include", ("e1",))
    bounds = period_bounds(record, date(2025, 1, 1))
    assert len(bounds.lower) == 0
    assert bounds.upper is None


def test_unknown_work_type_plausible_upper_only():
    r_known = WorkRecord("r1", Endpoint("2023-01", "month"), Endpoint("2023-06", "month"), False, "full_time", "include", ("e1",))
    r_unknown_type = WorkRecord("r2", Endpoint("2023-07", "month"), Endpoint("2023-12", "month"), False, "unknown", "unresolved", ("e2",))
    config = DurationConfig(minimum_months=12, accepted_work_types=("full_time",))
    res = calculate_duration([r_known, r_unknown_type], config, date(2025, 1, 1))
    assert res.confirmed_months == 6
    assert res.possible_months == 12
    assert "r1" in res.included_ids
    assert "r2" in res.unresolved_ids


def test_assess_duration_states():
    # Supported: confirmed >= minimum
    d_supp = DurationResult(
        confirmed_months=36,
        possible_months=36,
        lower=tuple(range(36)),
        upper=tuple(range(36)),
        included_ids=("r1",),
        excluded_ids=(),
        unresolved_ids=(),
        reasons={},
        evidence_ids=("e1",),
        policy="calendar_month_union_v1",
        as_of_date=date(2025, 1, 1),
        has_evidence=True,
        material_conflict=False,
        material_uncertainty=False,
    )
    rule_supp = assess_duration(d_supp, minimum_months=24)
    assert rule_supp.state == "supported"
    assert rule_supp.points == 100
    assert rule_supp.reasons == ("minimum_demonstrated",)

    # Needs review: threshold between bounds (material uncertainty)
    d_unc = DurationResult(
        confirmed_months=12,
        possible_months=36,
        lower=tuple(range(12)),
        upper=tuple(range(36)),
        included_ids=("r1",),
        excluded_ids=(),
        unresolved_ids=("r2",),
        reasons={},
        evidence_ids=("e1", "e2"),
        policy="calendar_month_union_v1",
        as_of_date=date(2025, 1, 1),
        has_evidence=True,
        material_conflict=False,
        material_uncertainty=True,
    )
    rule_unc = assess_duration(d_unc, minimum_months=24)
    assert rule_unc.state == "needs_review"
    assert rule_unc.points is None
    assert rule_unc.reasons == ("threshold_uncertain",)

    # Partially supported: confirmed > 0 and upper < minimum
    d_part = DurationResult(
        confirmed_months=12,
        possible_months=18,
        lower=tuple(range(12)),
        upper=tuple(range(18)),
        included_ids=("r1",),
        excluded_ids=(),
        unresolved_ids=(),
        reasons={},
        evidence_ids=("e1",),
        policy="calendar_month_union_v1",
        as_of_date=date(2025, 1, 1),
        has_evidence=True,
        material_conflict=False,
        material_uncertainty=False,
    )
    rule_part = assess_duration(d_part, minimum_months=24)
    assert rule_part.state == "partially_supported"
    assert rule_part.points == 50
    assert rule_part.reasons == ("below_minimum",)

    # Not demonstrated: confirmed == 0 and upper < minimum
    d_none = DurationResult(
        confirmed_months=0,
        possible_months=0,
        lower=(),
        upper=(),
        included_ids=(),
        excluded_ids=(),
        unresolved_ids=(),
        reasons={},
        evidence_ids=(),
        policy="calendar_month_union_v1",
        as_of_date=date(2025, 1, 1),
        has_evidence=False,
        material_conflict=False,
        material_uncertainty=False,
    )
    rule_none = assess_duration(d_none, minimum_months=24)
    assert rule_none.state == "not_demonstrated"
    assert rule_none.points is None
    assert rule_none.reasons == ("no_demonstrated_months",)

    # Conflicting evidence: material conflict
    d_conf = DurationResult(
        confirmed_months=24,
        possible_months=24,
        lower=tuple(range(24)),
        upper=tuple(range(24)),
        included_ids=("r1",),
        excluded_ids=(),
        unresolved_ids=(),
        reasons={"r1": "conflicting_dates"},
        evidence_ids=("e1",),
        policy="calendar_month_union_v1",
        as_of_date=date(2025, 1, 1),
        has_evidence=True,
        material_conflict=True,
        material_uncertainty=False,
    )
    rule_conf = assess_duration(d_conf, minimum_months=24)
    assert rule_conf.state == "conflicting_evidence"
    assert rule_conf.points is None
    assert rule_conf.reasons == ("conflicting_dates",)


def test_property_lower_is_subset_of_upper():
    records = [
        WorkRecord("r1", Endpoint("2021-03", "month"), Endpoint("2022-08", "month"), False, "full_time", "include", ("e1",)),
        WorkRecord("r2", Endpoint("2022", "year"), Endpoint("2023", "year"), False, "full_time", "include", ("e2",)),
        WorkRecord("r3", Endpoint("2023-01-01", "day"), Endpoint("2023-12-31", "day"), False, "full_time", "include", ("e3",)),
    ]
    for r in records:
        b = period_bounds(r, date(2025, 1, 1))
        if b.upper is not None:
            assert b.lower.issubset(b.upper)
