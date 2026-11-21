"""Unit tests for benchmark metrics, arithmetic, and split integrity (T021)."""

import json
import tempfile
from pathlib import Path

import pytest

from benchmarks.metrics import (
    anchor_validity_rate,
    criterion_agreement,
    macro_average,
    precision_recall,
    recall_at_k,
    reciprocal_rank,
    unsupported_claim_rate,
)
from benchmarks.run import run_benchmark


def test_benchmark_rejects_real_mode_before_writing_files(tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    with pytest.raises(ValueError, match="requires configured inference"):
        run_benchmark(tmp_path / "pilot.json", mode="real", output_path=output)
    assert not list(tmp_path.iterdir())


def test_mock_heldout_report_leaves_extraction_unmeasured() -> None:
    root = Path(__file__).resolve().parents[4]
    report = run_benchmark(root / "benchmarks/datasets/pilot.json", split_name="heldout")
    assert report["pipeline_only"] is True
    assert report["baselines"]
    extraction = report["extraction"]
    assert extraction["measured"] is False
    assert all(extraction[name] is None for name in (
        "precision", "recall", "unsupported_claim_rate", "anchor_validity_rate", "total_claims",
    ))


def test_known_retrieval_arithmetic() -> None:
    """Verify exact reference arithmetic specified in Phase 7 plan."""
    truth = {"a", "b"}
    assert recall_at_k(truth, ["x", "a", "b"], 2) == 0.5
    assert reciprocal_rank(truth, ["x", "a", "b"]) == 0.5
    assert precision_recall(2, 1, 2) == pytest.approx((2 / 3, 0.5))
    assert recall_at_k(set(), ["x"], 5) is None


def test_duplicate_ranked_ids_do_not_inflate_recall() -> None:
    """Duplicate ranked IDs must be deduplicated within k without inflating recall."""
    truth = {"a", "b"}
    # Top 2 contains duplicates of 'a'. Without deduplication, recall would be 2/2 = 1.0.
    assert recall_at_k(truth, ["a", "a", "b"], 2) == 0.5
    # Reciprocal rank must also deduplicate ranks so duplicates don't push or repeat items
    assert reciprocal_rank({"a"}, ["x", "x", "a"]) == 0.5


def test_k_validation_rejects_non_positive() -> None:
    """k <= 0 must raise ValueError."""
    with pytest.raises(ValueError, match="k must be positive"):
        recall_at_k({"a"}, ["a"], 0)
    with pytest.raises(ValueError, match="k must be positive"):
        recall_at_k({"a"}, ["a"], -1)


def test_precision_recall_validation() -> None:
    """Negative counts and non-integral types must raise ValueError."""
    with pytest.raises(ValueError, match="non-negative integer"):
        precision_recall(-1, 0, 0)
    with pytest.raises(ValueError, match="non-negative integer"):
        precision_recall(0, -1, 0)
    with pytest.raises(ValueError, match="non-negative integer"):
        precision_recall(0, 0, -1)
    with pytest.raises(ValueError, match="non-negative integer"):
        precision_recall(1.5, 0, 0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-negative integer"):
        precision_recall(True, 0, 0)  # type: ignore[arg-type]


def test_zero_denominators_return_none() -> None:
    """All metrics with zero denominators must return explicit None, never 1.0 or 0.0."""
    # Empty ground truth relevant set
    assert recall_at_k(set(), ["a", "b"], 5) is None
    assert reciprocal_rank(set(), ["a", "b"]) is None

    # Precision & recall with zero denominators
    assert precision_recall(0, 0, 0) == (None, None)
    assert precision_recall(0, 1, 0) == (0.0, None)
    assert precision_recall(0, 0, 1) == (None, 0.0)

    # Empty criterion agreement
    assert criterion_agreement([], []) is None

    # Zero total claims / anchors
    assert unsupported_claim_rate(0, 0) is None
    assert anchor_validity_rate(0, 0) is None


def test_reciprocal_rank_not_found() -> None:
    """Reciprocal rank returns 0.0 when no expected elements appear in ranked list."""
    assert reciprocal_rank({"a"}, ["x", "y", "z"]) == 0.0


def test_criterion_agreement_exact_and_mismatched_lengths() -> None:
    """Agreement checks exact state match and rejects length mismatch."""
    expected = ["supported", "partially_supported", "contradicted"]
    actual = ["supported", "partially_supported", "contradicted"]
    assert criterion_agreement(expected, actual) == 1.0

    actual_partial = ["supported", "contradicted", "contradicted"]
    assert criterion_agreement(expected, actual_partial) == pytest.approx(2 / 3)

    actual_none = ["not_demonstrated", "needs_review", "conflicting_evidence"]
    assert criterion_agreement(expected, actual_none) == 0.0

    with pytest.raises(ValueError, match="Mismatched lengths"):
        criterion_agreement(["supported"], ["supported", "contradicted"])


def test_extraction_claim_and_anchor_rates() -> None:
    """Verify unsupported claim rate and anchor validity rate arithmetic and bounds."""
    assert unsupported_claim_rate(10, 2) == 0.2
    assert anchor_validity_rate(10, 9) == 0.9

    with pytest.raises(ValueError, match="cannot exceed"):
        unsupported_claim_rate(5, 6)
    with pytest.raises(ValueError, match="cannot exceed"):
        anchor_validity_rate(5, 6)


def test_macro_average_behavior() -> None:
    """Macro-average computes average of valid non-None entries, returning None if empty."""
    assert macro_average([0.5, 1.0, None]) == 0.75
    assert macro_average([None, None]) is None
    assert macro_average([]) is None


def test_split_candidate_ids_are_strictly_disjoint() -> None:
    """Assert candidate IDs across dev and heldout splits in benchmarks/datasets/split.json

    are strictly disjoint (no candidate crosses dev and heldout).
    """
    candidates = [
        Path("benchmarks/datasets/split.json"),
        Path("/workspace/benchmarks/datasets/split.json"),
        Path(__file__).resolve().parents[3] / "benchmarks" / "datasets" / "split.json",
        Path(__file__).resolve().parents[4] / "benchmarks" / "datasets" / "split.json",
    ]
    split_path = next((p for p in candidates if p.is_file()), None)
    if split_path is None:
        for parent in Path(__file__).resolve().parents:
            candidate = parent / "benchmarks" / "datasets" / "split.json"
            if candidate.is_file():
                split_path = candidate
                break

    temp_dir_obj: tempfile.TemporaryDirectory[str] | None = None
    if split_path is None:
        # Generate frozen datasets in a temp directory if not yet created on disk
        from benchmarks.fixtures import write_frozen_datasets

        temp_dir_obj = tempfile.TemporaryDirectory()
        gen_dir = Path(temp_dir_obj.name) / "benchmarks" / "datasets"
        write_frozen_datasets(gen_dir)
        split_path = gen_dir / "split.json"

    try:
        assert split_path.is_file(), f"split.json not found at {split_path}"
        data = json.loads(split_path.read_text(encoding="utf-8"))

        dev_cands = set(data["dev"]["candidate_ids"])
        heldout_cands = set(data["heldout"]["candidate_ids"])

        assert len(dev_cands) > 0, "dev candidate partition is empty"
        assert len(heldout_cands) > 0, "heldout candidate partition is empty"
        assert dev_cands.isdisjoint(heldout_cands), (
            f"Disjoint candidate constraint violated! Shared IDs: {dev_cands.intersection(heldout_cands)}"
        )
    finally:
        if temp_dir_obj is not None:
            temp_dir_obj.cleanup()
