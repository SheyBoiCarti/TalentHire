"""T022 orphan document reconciliation CLI."""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.cli import maintenance_lock
from app.db import engine as default_engine
from app.modules.documents.models import Document


@dataclass
class ReconcileReport:
    scanned_files: int = 0
    scanned_tmp: int = 0
    orphans_found: int = 0
    orphans_removed: int = 0
    bytes_reclaimed: int = 0
    skipped_symlinks: int = 0
    dry_run: bool = True
    orphans: list[str] = field(default_factory=list)


def reconcile_orphans(
    engine: Any = None,
    documents_root: Path | None = None,
    *,
    apply: bool = False,
    grace_hours: float = 24.0,
) -> ReconcileReport:
    target_engine = engine if engine is not None else default_engine
    docs_root = (
        documents_root.resolve()
        if documents_root is not None
        else config.settings.documents_root.resolve()
    )
    secrets_root = config.settings.secrets_root.resolve()

    if docs_root == secrets_root or docs_root.is_relative_to(secrets_root):
        raise ValueError("Documents root cannot walk inside secrets root")

    files_dir = docs_root / "files"
    tmp_dir = docs_root / "tmp"

    cutoff = time.time() - (grace_hours * 3600.0)
    report = ReconcileReport(dry_run=not apply)

    with maintenance_lock(target_engine):
        with Session(target_engine) as session:
            active_keys = {
                str(k) for k in session.scalars(select(Document.storage_key)).all() if k is not None
            }

        if files_dir.exists():
            for entry in files_dir.iterdir():
                if entry.is_symlink():
                    report.skipped_symlinks += 1
                    continue
                if not entry.is_file():
                    continue
                report.scanned_files += 1
                st = entry.stat()
                if st.st_mtime >= cutoff:
                    continue
                if entry.name not in active_keys:
                    report.orphans_found += 1
                    report.orphans.append(str(entry))
                    report.bytes_reclaimed += st.st_size
                    if apply:
                        entry.unlink()
                        report.orphans_removed += 1

        if tmp_dir.exists():
            for entry in tmp_dir.iterdir():
                if entry.is_symlink():
                    report.skipped_symlinks += 1
                    continue
                if not entry.is_file():
                    continue
                if entry.name.startswith("."):
                    continue
                report.scanned_tmp += 1
                st = entry.stat()
                if st.st_mtime >= cutoff:
                    continue
                report.orphans_found += 1
                report.orphans.append(str(entry))
                report.bytes_reclaimed += st.st_size
                if apply:
                    entry.unlink()
                    report.orphans_removed += 1

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconcile orphan document files.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--dry-run",
        dest="apply",
        action="store_false",
        default=False,
        help="Dry run: scan and report without deleting (default)",
    )
    group.add_argument(
        "--apply",
        dest="apply",
        action="store_true",
        help="Apply deletions to orphan files",
    )
    parser.add_argument(
        "--grace-hours",
        type=float,
        default=24.0,
        help="Grace period in hours (default: 24)",
    )

    args = parser.parse_args()
    try:
        report = reconcile_orphans(apply=args.apply, grace_hours=args.grace_hours)
    except Exception as exc:  # noqa: BLE001
        print(f"Error during reconciliation: {exc}", file=sys.stderr)
        sys.exit(1)

    action = "Deleted" if args.apply else "Would delete"
    print(
        f"Reconcile complete ({'APPLY' if args.apply else 'DRY RUN'}):\n"
        f"  Scanned files: {report.scanned_files}\n"
        f"  Scanned tmp: {report.scanned_tmp}\n"
        f"  Orphans found: {report.orphans_found}\n"
        f"  {action}: {report.orphans_removed if args.apply else report.orphans_found}\n"
        f"  Bytes reclaimed: {report.bytes_reclaimed}\n"
        f"  Skipped symlinks: {report.skipped_symlinks}"
    )


if __name__ == "__main__":
    main()
