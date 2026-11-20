"""Unit tests for restore CLI: SQL injection prevention and path traversal defense."""

import json
from pathlib import Path

import pytest

from app.cli.restore import restore, restore_backup
from app.errors import AppError


class DummyEngine:
    class DummyUrl:
        database = "running_prod_db"

    url = DummyUrl()


def test_restore_backup_alias() -> None:
    assert restore_backup is restore


@pytest.mark.parametrize(
    "bad_target",
    [
        'test"; DROP DATABASE users; --',
        "bad'db",
        "db name",
        "db-name",
        "db;name",
        "",
        "db/name",
        "db$name",
        "db#name",
        "DROP DATABASE test;",
        "123; SELECT 1",
    ],
)
def test_restore_rejects_sql_injection_target_db(tmp_path: Path, bad_target: str) -> None:
    source = tmp_path / "backup"
    source.mkdir()
    target_docs = tmp_path / "restored_docs"

    with pytest.raises(AppError) as exc_info:
        restore(
            source=source,
            target_db=bad_target,
            target_documents=target_docs,
            engine=DummyEngine(),
            default_documents_root=tmp_path / "default_docs",
        )
    assert exc_info.value.code == "invalid_target"
    assert exc_info.value.status == 400
    assert "alphanumeric with underscores only" in exc_info.value.message


@pytest.mark.parametrize(
    "bad_filename",
    [
        "../../etc/shadow",
        "../database.dump",
        "/etc/passwd",
        "nested/database.dump",
        "nested/../escape.dump",
        "..",
        ".",
        "",
        "sub\\file.dump",
    ],
)
def test_restore_rejects_database_dump_path_traversal(tmp_path: Path, bad_filename: str) -> None:
    source = tmp_path / "backup"
    source.mkdir()
    target_docs = tmp_path / "restored_docs"

    manifest = {
        "database_dump": {"filename": bad_filename, "sha256": "abc"},
        "documents_tar": {"filename": "documents.tar", "sha256": "def"},
    }
    (source / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(AppError) as exc_info:
        restore(
            source=source,
            target_db="valid_restored_db_123",
            target_documents=target_docs,
            engine=DummyEngine(),
            default_documents_root=tmp_path / "default_docs",
        )
    assert exc_info.value.code == "corrupted_manifest"
    assert exc_info.value.status == 400
    assert "invalid file paths" in exc_info.value.message


@pytest.mark.parametrize(
    "bad_filename",
    [
        "../../etc/shadow",
        "../documents.tar",
        "/var/run/secret",
        "subfolder/documents.tar",
        "..",
        ".",
        "",
        "sub\\docs.tar",
    ],
)
def test_restore_rejects_documents_tar_path_traversal(tmp_path: Path, bad_filename: str) -> None:
    source = tmp_path / "backup"
    source.mkdir()
    target_docs = tmp_path / "restored_docs"

    manifest = {
        "database_dump": {"filename": "database.dump", "sha256": "abc"},
        "documents_tar": {"filename": bad_filename, "sha256": "def"},
    }
    (source / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(AppError) as exc_info:
        restore(
            source=source,
            target_db="valid_restored_db_123",
            target_documents=target_docs,
            engine=DummyEngine(),
            default_documents_root=tmp_path / "default_docs",
        )
    assert exc_info.value.code == "corrupted_manifest"
    assert exc_info.value.status == 400
    assert "invalid file paths" in exc_info.value.message


def test_restore_rejects_symlink_escape_in_manifest(tmp_path: Path) -> None:
    source = tmp_path / "backup"
    source.mkdir()
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("secret")

    # Symlink inside source pointing outside
    symlink_dump = source / "rogue_dump.dump"
    symlink_dump.symlink_to(outside_file)

    target_docs = tmp_path / "restored_docs"
    manifest = {
        "database_dump": {"filename": "rogue_dump.dump", "sha256": "abc"},
        "documents_tar": {"filename": "documents.tar", "sha256": "def"},
    }
    (source / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(AppError) as exc_info:
        restore(
            source=source,
            target_db="valid_restored_db_123",
            target_documents=target_docs,
            engine=DummyEngine(),
            default_documents_root=tmp_path / "default_docs",
        )
    assert exc_info.value.code == "corrupted_manifest"
    assert exc_info.value.status == 400


def test_restore_passes_validation_with_clean_inputs(tmp_path: Path) -> None:
    source = tmp_path / "backup"
    source.mkdir()
    target_docs = tmp_path / "restored_docs"

    manifest = {
        "database_dump": {"filename": "database.dump", "sha256": "abc"},
        "documents_tar": {"filename": "documents.tar", "sha256": "def"},
    }
    (source / "manifest.json").write_text(json.dumps(manifest))

    # Clean inputs pass target_db and manifest traversal checks,
    # and fail on missing_backup_files since dummy dump/tar do not exist.
    with pytest.raises(AppError) as exc_info:
        restore(
            source=source,
            target_db="valid_fresh_db_2026",
            target_documents=target_docs,
            engine=DummyEngine(),
            default_documents_root=tmp_path / "default_docs",
        )
    assert exc_info.value.code == "missing_backup_files"
