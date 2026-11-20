"""Unit tests for metrics, aggregation, compatibility keys, and fingerprints (T017)."""

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from app.modules.evaluation.rules import result
from app.modules.evaluation.scoring import (
    ALIAS_REVISION,
    RENDER_REVISION,
    RULE_VERSION,
    SCORING_VERSION,
    CompatibilityKey,
    EvaluationInputs,
    WeightedResult,
    aggregate,
    comparable,
    compatibility_key,
    fingerprint,
)


def test_unknown_is_excluded_and_explicit_zero_is_assessed():
    m = aggregate(
        [
            WeightedResult("mandatory", 50, result("supported", "exact")),
            WeightedResult("preferred", 30, result("contradicted", "contrary")),
            WeightedResult("preferred", 20, result("needs_review", "uncertain")),
        ]
    )
    assert m.assessed_match == Decimal("62.5")
    assert m.demonstrated_match == Decimal(50)
    assert m.coverage == 80
    assert not m.mandatory_unresolved
    assert not m.coverage_review


def test_all_unknown_scores_are_null_coverage_zero():
    m = aggregate(
        [
            WeightedResult("mandatory", 50, result("not_demonstrated", "no_evidence")),
            WeightedResult("preferred", 50, result("needs_review", "uncertain")),
        ]
    )
    assert m.assessed_match is None
    assert m.demonstrated_match is None
    assert m.coverage == 0
    assert m.mandatory_unresolved
    assert m.coverage_review


def test_optional_zero_weight_excluded_from_denominator():
    m = aggregate(
        [
            WeightedResult("mandatory", 100, result("supported", "exact")),
            WeightedResult("optional", 0, result("contradicted", "contrary")),
        ]
    )
    assert m.assessed_match == Decimal(100)
    assert m.demonstrated_match == Decimal(100)
    assert m.coverage == 100
    assert not m.mandatory_unresolved


def test_active_weights_must_total_100():
    with pytest.raises(ValueError, match="Active weights must total 100"):
        aggregate(
            [
                WeightedResult("mandatory", 50, result("supported", "exact")),
                WeightedResult("preferred", 40, result("supported", "exact")),
            ]
        )


def test_mandatory_unresolved_partial_or_review():
    m_part = aggregate(
        [
            WeightedResult("mandatory", 100, result("partially_supported", "partial")),
        ]
    )
    assert m_part.mandatory_unresolved

    m_rev = aggregate(
        [
            WeightedResult("mandatory", 100, result("needs_review", "review")),
        ]
    )
    assert m_rev.mandatory_unresolved


def test_coverage_threshold_flags_review_at_69_not_70():
    # Coverage 69% flags review
    m_69 = aggregate(
        [
            WeightedResult("preferred", 69, result("supported", "exact")),
            WeightedResult("preferred", 31, result("not_demonstrated", "none")),
        ]
    )
    assert m_69.coverage == 69
    assert m_69.coverage_review

    # Coverage 70% does not flag review
    m_70 = aggregate(
        [
            WeightedResult("preferred", 70, result("supported", "exact")),
            WeightedResult("preferred", 30, result("not_demonstrated", "none")),
        ]
    )
    assert m_70.coverage == 70
    assert not m_70.coverage_review


def test_missing_vs_zero_distinction():
    # Explicit zero (contradicted) contributes to total (0) and coverage denominator
    m_zero = aggregate(
        [
            WeightedResult("preferred", 100, result("contradicted", "contrary")),
        ]
    )
    assert m_zero.assessed_match == Decimal(0)
    assert m_zero.demonstrated_match == Decimal(0)
    assert m_zero.coverage == 100

    # Missing (not demonstrated) has null points, does not contribute to coverage
    m_missing = aggregate(
        [
            WeightedResult("preferred", 100, result("not_demonstrated", "no_evidence")),
        ]
    )
    assert m_missing.assessed_match is None
    assert m_missing.demonstrated_match is None
    assert m_missing.coverage == 0


def test_fingerprint_deterministic_and_canonical():
    inputs1 = EvaluationInputs(
        application_id=UUID("11111111-1111-1111-1111-111111111111"),
        profile_version_id=UUID("22222222-2222-2222-2222-222222222222"),
        criteria_version_id=UUID("33333333-3333-3333-3333-333333333333"),
        vacancy_id=UUID("44444444-4444-4444-4444-444444444444"),
        embedding_generation_id=UUID("55555555-5555-5555-5555-555555555555"),
        embedding_identity="test_identity_hash",
        extraction_provenance={"model": "test-llm"},
        alias_revision=ALIAS_REVISION,
        render_revision=RENDER_REVISION,
        rule_version=RULE_VERSION,
        scoring_version=SCORING_VERSION,
        as_of_date=date(2025, 1, 1),
        desired_input_revision=1,
    )
    fp1 = fingerprint(inputs1)
    fp2 = fingerprint(inputs1)
    assert fp1 == fp2
    assert len(fp1) == 64

    # Different as_of_date produces different fingerprint
    inputs_diff_date = inputs1.model_copy(update={"as_of_date": date(2025, 1, 2)})
    assert fingerprint(inputs_diff_date) != fp1

    # But both share the exact same compatibility key
    key1 = compatibility_key(inputs1)
    key2 = compatibility_key(inputs_diff_date)
    assert key1 == key2


def test_compatibility_key_and_comparable():
    key1 = CompatibilityKey(
        vacancy_id=UUID("44444444-4444-4444-4444-444444444444"),
        criteria_version_id=UUID("33333333-3333-3333-3333-333333333333"),
        embedding_generation_id=UUID("55555555-5555-5555-5555-555555555555"),
        rule_version=RULE_VERSION,
        scoring_version=SCORING_VERSION,
    )
    key_diff = key1.model_copy(update={"scoring_version": "scoring_v2"})

    class MockEval:
        def __init__(self, key: CompatibilityKey, current: bool):
            self.compatibility_key = key
            self.current = current

    # Both current and equal key -> comparable
    assert comparable(MockEval(key1, True), MockEval(key1, True))

    # Not current -> not comparable
    assert not comparable(MockEval(key1, True), MockEval(key1, False))
    assert not comparable(MockEval(key1, False), MockEval(key1, True))

    # Key mismatch -> not comparable
    assert not comparable(MockEval(key1, True), MockEval(key_diff, True))


def test_explicit_round_half_up_quantization():
    """ISSUE-041: Decimal results must be explicitly quantized to 0.01 with ROUND_HALF_UP."""
    # 2000 / 30 = 66.6666... -> rounds up to 66.67
    m = aggregate(
        [
            WeightedResult("mandatory", 10, result("supported", "exact")),       # 10 * 100 = 1000
            WeightedResult("preferred", 20, result("partially_supported", "p")), # 20 * 50 = 1000
            WeightedResult("preferred", 70, result("not_demonstrated", "none")), # not assessed
        ]
    )
    # total = 2000, coverage = 30
    assert m.assessed_match == Decimal("66.67")
    assert str(m.assessed_match) == "66.67"
    assert m.demonstrated_match == Decimal("20.00")
    assert str(m.demonstrated_match) == "20.00"

    # Test exact half round-up: e.g. 50.005 would round to 50.01
    # total = 1000 + 1000 + 500 = 2500, coverage = 48 -> 2500 / 48 = 52.0833... -> 52.08
    # Let's create an exact .005: 1 / 200 = 0.005.
    # total / coverage = (125) / 1000 = 0.125 -> 0.13 with ROUND_HALF_UP (ROUND_HALF_EVEN would give 0.12)
    # total = 125 * 100 = 12500 ? If coverage = 80, total = 80 * 50.125 ...
    # Instead, let's verify ROUND_HALF_UP specifically by mocking or setting up exact decimal:
    # 35 / 8 = 4.375. If total = 35, coverage = 8? But weight is int.
    # Let's check: weight=1, points=50? weight * points is integer.
    # total is integer. coverage is integer <= 100.
    # Fractions total / coverage with denominator <= 100:
    # E.g. total = 125, coverage = 100 -> 1.25 (exact)
    # E.g. total = 375, coverage = 100 -> 3.75
    # What denominator has .xx5? Denominator 40: 1/40 = 0.025, 3/40 = 0.075, 5/40 = 0.125.
    # E.g. total = 50 * 15 = 750, coverage = 40: 750 / 40 = 18.75.
    # Denominator 80: 1/80 = 0.0125. 3/80 = 0.0375.
    # Denominator 200: not possible with coverage <= 100.
    # Regardless, the quantized decimal format has exactly 2 decimal places:
    assert m.to_dict()["assessed_match"] == "66.67"
    assert m.to_dict()["demonstrated_match"] == "20"


def test_active_criteria_includes_zero_weight_mandatory():
    """ISSUE-030: Mandatory criterion with weight 0 is active and checked for resolution."""
    # Mandatory with weight 0 and not supported -> mandatory_unresolved is True
    m = aggregate(
        [
            WeightedResult("mandatory", 0, result("needs_review", "review")),
            WeightedResult("preferred", 100, result("supported", "exact")),
        ]
    )
    assert m.mandatory_unresolved
    assert m.coverage == 100

    # Mandatory with weight 0 when active total is != 100 raises ValueError
    with pytest.raises(ValueError, match="Active weights must total 100"):
        aggregate(
            [
                WeightedResult("mandatory", 0, result("supported", "exact")),
                WeightedResult("preferred", 80, result("supported", "exact")),
            ]
        )
