"""T022 integration tests: orphan reconciliation and writer lock fencing."""

import os
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app import config, db
from app.cli import maintenance_lock
from app.cli.reconcile import reconcile_orphans
from app.errors import AppError
from app.locks import MAINTENANCE_LOCK_ID
from app.main import create_app
from app.modules.candidates.models import Candidate
from app.modules.documents.models import Document
from app.workers import main as worker_main


def test_exclusive_maintenance_refuses_api_and_worker_startup(db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "get_engine", lambda: db_engine)
    monkeypatch.setattr(config, "settings", config.Settings(
        app_env="test", documents_root=tmp_path / "docs", secrets_root=tmp_path / "secrets"
    ))

    def unexpected_worker_loop(*args):
        pytest.fail("Worker entered runtime while maintenance was active")

    monkeypatch.setattr(worker_main, "configure_logging", lambda *_: None)
    monkeypatch.setattr(worker_main.signal, "signal", lambda *_: None)
    monkeypatch.setattr(worker_main, "run_worker_loop", unexpected_worker_loop)
    monkeypatch.setattr(worker_main, "heartbeat_loop", unexpected_worker_loop)
    with maintenance_lock(db_engine):
        with pytest.raises(AppError, match="Exclusive maintenance is running"), TestClient(create_app()):
            pytest.fail("API entered runtime while maintenance was active")
        with pytest.raises(AppError, match="Exclusive maintenance is running"):
            worker_main.main()

    with (
        TestClient(create_app()),
        pytest.raises(AppError, match="Runtime writers are running"),
        maintenance_lock(db_engine),
    ):
        pytest.fail("Maintenance entered while the API was active")


def test_reconcile_dry_run_vs_apply_and_symlinks(
    db_engine: Any, db_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    docs_root = tmp_path / "documents"
    files_dir = docs_root / "files"
    tmp_dir = docs_root / "tmp"
    files_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    now = time.time()
    old_time = now - (48 * 3600)  # 48h ago
    recent_time = now - (1 * 3600)  # 1h ago

    ref_key = uuid.uuid4()
    orphan_old_key = uuid.uuid4()
    orphan_recent_key = uuid.uuid4()

    # 1. Insert referenced document in DB
    with db_factory.begin() as session:
        cand = Candidate(id=uuid.uuid4(), display_name="Test Cand", status="active", revision=1)
        session.add(cand)
        session.flush()

        doc = Document(
            id=uuid.uuid4(),
            candidate_id=cand.id,
            storage_key=ref_key,
            safe_filename="ref.pdf",
            media_type="application/pdf",
            sha256="refsha",
            size_bytes=100,
            status="parsed",
        )
        session.add(doc)

    # 2. Populate files/
    ref_file = files_dir / str(ref_key)
    ref_file.write_bytes(b"referenced content")
    os.utime(ref_file, (old_time, old_time))

    orphan_old_file = files_dir / str(orphan_old_key)
    orphan_old_file.write_bytes(b"old orphan content")
    os.utime(orphan_old_file, (old_time, old_time))

    orphan_recent_file = files_dir / str(orphan_recent_key)
    orphan_recent_file.write_bytes(b"recent orphan content")
    os.utime(orphan_recent_file, (recent_time, recent_time))

    # Symlink in files/
    target_for_link = tmp_path / "external_target.txt"
    target_for_link.write_bytes(b"target text")
    symlink_file = files_dir / "symlink_test"
    symlink_file.symlink_to(target_for_link)

    # 3. Populate tmp/
    tmp_old = tmp_dir / "stage_old.tmp"
    tmp_old.write_bytes(b"old tmp content")
    os.utime(tmp_old, (old_time, old_time))

    tmp_recent = tmp_dir / "stage_recent.tmp"
    tmp_recent.write_bytes(b"recent tmp content")
    os.utime(tmp_recent, (recent_time, recent_time))

    # Test Dry Run
    report_dry = reconcile_orphans(
        engine=db_engine,
        documents_root=docs_root,
        apply=False,
        grace_hours=24.0,
    )
    assert report_dry.dry_run is True
    assert report_dry.orphans_found == 2
    assert report_dry.orphans_removed == 0
    assert report_dry.skipped_symlinks == 1
    assert orphan_old_file.exists() is True
    assert tmp_old.exists() is True

    # Test Apply
    report_apply = reconcile_orphans(
        engine=db_engine,
        documents_root=docs_root,
        apply=True,
        grace_hours=24.0,
    )
    assert report_apply.dry_run is False
    assert report_apply.orphans_found == 2
    assert report_apply.orphans_removed == 2
    assert report_apply.skipped_symlinks == 1

    # Assert deletions
    assert orphan_old_file.exists() is False
    assert tmp_old.exists() is False

    # Assert preserved files
    assert ref_file.exists() is True
    assert orphan_recent_file.exists() is True
    assert tmp_recent.exists() is True
    assert symlink_file.is_symlink() is True
    assert target_for_link.exists() is True


def test_reconcile_writer_lock_conflict(db_engine: Any, tmp_path: Path) -> None:
    docs_root = tmp_path / "documents"
    docs_root.mkdir(parents=True, exist_ok=True)

    with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f"SELECT pg_advisory_lock_shared({MAINTENANCE_LOCK_ID})"))
        try:
            with pytest.raises(AppError) as exc_info:
                reconcile_orphans(
                    engine=db_engine,
                    documents_root=docs_root,
                    apply=True,
                    grace_hours=24.0,
                )
            assert exc_info.value.code == "writers_running"
        finally:
            conn.execute(text(f"SELECT pg_advisory_unlock_shared({MAINTENANCE_LOCK_ID})"))
