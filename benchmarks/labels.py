"""Benchmark label schemas and verification (T021).

Provides schemas for frozen labels, dataset splits, provisional thresholds,
and cryptographic SHA-256 manifest verification.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

BenchmarkState = Literal[
    "supported",
    "partially_supported",
    "contradicted",
    "not_demonstrated",
    "needs_review",
    "conflicting_evidence",
]

ReviewerStatus = Literal["unreviewed", "manual"]


class BenchmarkLabel(BaseModel):
    """Ground-truth label for a candidate-vacancy criterion assessment."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: UUID
    vacancy_id: UUID
    criterion_id: UUID
    state: BenchmarkState
    expected_evidence_ids: list[UUID] = Field(default_factory=list)
    facts_policy: dict[str, Any] = Field(default_factory=dict)
    reviewer_label: str
    reviewer_status: ReviewerStatus = "unreviewed"
    reviewer_notes: str = ""


class SplitGroup(BaseModel):
    """Candidate IDs and pair identifiers for a split partition."""

    model_config = ConfigDict(extra="forbid")

    candidate_ids: list[UUID]
    pair_ids: list[str] = Field(default_factory=list)


class BenchmarkSplit(BaseModel):
    """Frozen dev/heldout dataset split with seed and disjoint candidate partitions."""

    model_config = ConfigDict(extra="forbid")

    seed: int
    description: str
    dev: SplitGroup
    heldout: SplitGroup


def compute_file_sha256(path: Path | str) -> str:
    """Compute standard hex SHA-256 digest of a file."""
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def compute_manifest(dataset_dir: Path | str) -> dict[str, str]:
    """Compute sha256 digests for all benchmark dataset JSON files."""
    d = Path(dataset_dir)
    manifest: dict[str, str] = {}
    for filename in ("pilot.json", "labels.json", "split.json", "thresholds.json"):
        target = d / filename
        if target.is_file():
            manifest[filename] = compute_file_sha256(target)
    return manifest


def verify_manifest(
    dataset_dir: Path | str, manifest_path: Path | str | None = None
) -> dict[str, bool]:
    """Verify SHA-256 digests of frozen dataset files against manifest.

    Raises RuntimeError if manifest is missing or any required frozen file differs.
    """
    d = Path(dataset_dir)
    m_path = Path(manifest_path) if manifest_path else d / "manifest.json"
    if not m_path.is_file():
        raise RuntimeError(f"Manifest not found: {m_path}")

    stored: dict[str, str] = json.loads(m_path.read_text(encoding="utf-8"))
    results: dict[str, bool] = {}
    for filename, expected_hash in stored.items():
        file_path = d / filename
        if not file_path.is_file():
            results[filename] = False
            raise RuntimeError(f"Required frozen file missing: {file_path}")
        actual_hash = compute_file_sha256(file_path)
        valid = actual_hash == expected_hash
        results[filename] = valid
        if not valid:
            raise RuntimeError(
                f"Frozen file SHA256 mismatch for {filename}: expected {expected_hash}, got {actual_hash}"
            )
    return results


def load_labels(path: Path | str) -> dict[str, BenchmarkLabel]:
    """Load benchmark labels keyed by candidate_id:vacancy_id:criterion_id."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    labels: dict[str, BenchmarkLabel] = {}
    for key, data in raw.items():
        lbl = BenchmarkLabel.model_validate(data)
        labels[key] = lbl
    return labels


def load_split(path: Path | str) -> BenchmarkSplit:
    """Load and validate the frozen dataset split."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    split = BenchmarkSplit.model_validate(raw)
    dev_set = set(split.dev.candidate_ids)
    heldout_set = set(split.heldout.candidate_ids)
    if not dev_set.isdisjoint(heldout_set):
        raise ValueError("Disjoint split violated: candidate appears in both dev and heldout")
    return split


def load_thresholds(path: Path | str) -> dict[str, Any]:
    """Load provisional pilot thresholds."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return cast(dict[str, Any], data)
