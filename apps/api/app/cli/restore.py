"""T022 restore CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import config
from app.cli import maintenance_lock
from app.db import engine as default_engine
from app.errors import AppError
from app.migrate import upgrade
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.documents.models import Document
from app.modules.retrieval.models import AttributeEmbedding


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _require_empty_documents(path: Path) -> None:
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise AppError("invalid_target", 400, "Target documents directory must be empty")


def _restore_documents(archive_path: Path, target: Path, engine: Any) -> None:
    _require_empty_documents(target)
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".restore-", dir=target) as staging:
        root = Path(staging)
        try:
            with tarfile.open(archive_path, "r:") as archive:
                for member in archive:
                    if not (member.isdir() or member.isfile()):
                        raise AppError("corrupted_backup", 400, "Unsupported documents tar entry")
                    archive.extract(member, root, filter="data")
        except (OSError, tarfile.TarError) as exc:
            raise AppError("corrupted_backup", 400, "Cannot extract documents archive") from exc

        with Session(engine) as session:
            for key, size, digest in session.execute(
                select(Document.storage_key, Document.size_bytes, Document.sha256)
            ):
                path = root / "files" / str(key)
                if not path.is_file() or path.stat().st_size != size or _sha256(path) != digest:
                    raise AppError("parity_failure", 500, f"Document verification failed for {key}")

        if any(path != root for path in target.iterdir()):
            raise AppError("invalid_target", 400, "Target documents directory must be empty")
        for path in root.iterdir():
            path.rename(target / path.name)


def restore(
    source: str | Path,
    target_db: str,
    target_documents: str | Path,
    engine: Any = None,
    default_documents_root: Path | None = None,
) -> dict[str, Any]:
    target_engine = engine if engine is not None else default_engine
    source_path = Path(source).resolve()
    target_docs = Path(target_documents).resolve()

    # Target database identifier validation against SQL injection
    if not isinstance(target_db, str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,63}", target_db):
        raise AppError(
            "invalid_target", 400, "Target database name must be alphanumeric with underscores only"
        )

    # 1. Guard against restoring over running/default data
    default_db_name = (
        target_engine.url.database if target_engine.url.database else config.settings.database_url.database
    )
    if target_db == default_db_name:
        raise AppError("invalid_target", 400, "Cannot restore over default/running database")

    default_docs = (
        default_documents_root.resolve()
        if default_documents_root is not None
        else config.settings.documents_root.resolve()
    )
    secrets_root = config.settings.secrets_root.resolve()
    if any(target_docs.is_relative_to(root) for root in (default_docs, secrets_root)):
        raise AppError(
            "invalid_target", 400, "Cannot restore into runtime documents or secrets storage"
        )
    _require_empty_documents(target_docs)

    # 2. Validate manifest and SHA256 digests
    manifest_file = source_path / "manifest.json"
    if not manifest_file.exists():
        raise AppError("missing_manifest", 400, "manifest.json not found in backup source")

    try:
        manifest = json.loads(manifest_file.read_text())
    except Exception as exc:
        raise AppError("corrupted_manifest", 400, f"Cannot parse manifest: {exc}") from exc

    if not isinstance(manifest, dict):
        raise AppError("corrupted_manifest", 400, "Manifest must be an object")
    db_entry = manifest.get("database_dump")
    docs_entry = manifest.get("documents_tar")
    if not isinstance(db_entry, dict) or not isinstance(docs_entry, dict):
        raise AppError("corrupted_manifest", 400, "Manifest missing required dump/tar entries")

    for entry in (db_entry, docs_entry):
        fname = entry.get("filename")
        if (
            not isinstance(fname, str)
            or not fname
            or "/" in fname
            or "\\" in fname
        ):
            raise AppError("corrupted_manifest", 400, "Manifest contains invalid file paths")
        try:
            if Path(fname).name != fname:
                raise AppError("corrupted_manifest", 400, "Manifest contains invalid file paths")
            resolved_file = (source_path / fname).resolve()
            if not resolved_file.is_relative_to(source_path.resolve()):
                raise AppError("corrupted_manifest", 400, "Manifest contains invalid file paths")
        except (ValueError, OSError) as exc:
            raise AppError("corrupted_manifest", 400, "Manifest contains invalid file paths") from exc

    dump_file = source_path / db_entry["filename"]
    tar_file = source_path / docs_entry["filename"]

    if not dump_file.exists() or not tar_file.exists():
        raise AppError("missing_backup_files", 400, "Backup files referenced in manifest not found")

    if _sha256(dump_file) != db_entry.get("sha256"):
        raise AppError("corrupted_backup", 400, "Database dump SHA-256 digest mismatch")

    if _sha256(tar_file) != docs_entry.get("sha256"):
        raise AppError("corrupted_backup", 400, "Documents tar SHA-256 digest mismatch")

    # 3. Take exclusive maintenance lock on current system
    with maintenance_lock(target_engine):
        _require_empty_documents(target_docs)
        # 4. Create target fresh database
        admin_url = target_engine.url.set(database="postgres")
        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        try:
            with admin_engine.connect() as admin_conn:
                exists = admin_conn.scalar(
                    text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target_db}
                )
                if exists:
                    raise AppError("invalid_target", 400, "Target database already exists")
                try:
                    admin_conn.execute(text(f'CREATE DATABASE "{target_db}"'))
                except DBAPIError as exc:
                    if getattr(exc.orig, "sqlstate", None) in {"42P04", "23505"}:
                        raise AppError("invalid_target", 400, "Target database already exists") from exc
                    raise
        finally:
            admin_engine.dispose()

        # 5. Restore database using pg_restore
        target_db_url_str = target_engine.url.set(
            drivername="postgresql", database=target_db
        ).render_as_string(hide_password=False)
        cmd_env = dict(sys.modules["os"].environ)
        if target_engine.url.password:
            cmd_env["PGPASSWORD"] = str(target_engine.url.password)
        pg_restore_cmd = [
            "pg_restore",
            "--no-owner",
            "--single-transaction",
            "-d",
            target_db_url_str,
            str(dump_file),
        ]
        try:
            subprocess.run(pg_restore_cmd, check=True, capture_output=True, env=cmd_env)
        except subprocess.CalledProcessError as exc:
            stderr = exc.stderr.decode("utf-8", errors="replace")
            raise AppError("restore_failed", 500, f"pg_restore failed: {stderr}") from exc

        # 6. Run migrations head on restored target database
        restored_engine = create_engine(
            target_engine.url.set(database=target_db), pool_pre_ping=True
        )
        try:
            upgrade(restored_engine)

            # Verify database counts and ownership before publishing documents.
            with Session(restored_engine) as session:
                vec_count = (
                    session.scalar(select(func.count()).select_from(AttributeEmbedding)) or 0
                )
                pv_count = session.scalar(select(func.count()).select_from(ProfileVersion)) or 0
                cand_count = session.scalar(select(func.count()).select_from(Candidate)) or 0

                orphan_pvs = session.execute(
                    text(
                        "SELECT count(*) FROM profile_versions pv "
                        "LEFT JOIN candidates c ON pv.candidate_id = c.id WHERE c.id IS NULL"
                    )
                ).scalar_one()
                if orphan_pvs > 0:
                    raise AppError(
                        "parity_failure",
                        500,
                        f"Found {orphan_pvs} orphan profile versions without candidate",
                    )

                orphan_embeddings = session.execute(
                    text(
                        "SELECT count(*) FROM attribute_embeddings ae "
                        "LEFT JOIN attributes a ON ae.attribute_id = a.id WHERE a.id IS NULL"
                    )
                ).scalar_one()
                if orphan_embeddings > 0:
                    raise AppError(
                        "parity_failure",
                        500,
                        f"Found {orphan_embeddings} orphan attribute embeddings without attribute",
                    )

            # Scrub settings secrets or mark them missing (no fake ready config)
            with restored_engine.begin() as conn:
                setting = (
                    conn.execute(text("SELECT id, llm, embedding FROM ai_settings WHERE id = 1"))
                    .mappings()
                    .one_or_none()
                )
                if setting is not None:
                    llm = dict(setting["llm"]) if setting["llm"] is not None else None
                    emb = dict(setting["embedding"]) if setting["embedding"] is not None else None
                    if llm and "key_ref" in llm:
                        llm["key_ref"] = None
                    if emb and "key_ref" in emb:
                        emb["key_ref"] = None
                    conn.execute(
                        text("UPDATE ai_settings SET llm = :llm, embedding = :emb WHERE id = 1"),
                        {
                            "llm": json.dumps(llm) if llm else None,
                            "emb": json.dumps(emb) if emb else None,
                        },
                    )

            _restore_documents(tar_file, target_docs, restored_engine)
        finally:
            restored_engine.dispose()

    return {
        "status": "success",
        "target_db": target_db,
        "target_documents": str(target_docs),
        "vector_count": vec_count,
        "profile_count": pv_count,
        "candidate_count": cand_count,
    }


restore_backup = restore


def main() -> None:
    parser = argparse.ArgumentParser(description="Restore TalentVector backup.")
    parser.add_argument("--source", required=True, help="Backup directory with manifest.json")
    parser.add_argument("--target-db", required=True, help="Target database name (must be fresh)")
    parser.add_argument(
        "--target-documents", required=True, help="Target documents directory (must be fresh)"
    )

    args = parser.parse_args()
    try:
        result = restore(
            source=args.source,
            target_db=args.target_db,
            target_documents=args.target_documents,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"Restore error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Restore completed successfully:\n{json.dumps(result, indent=2)}")


if __name__ == "__main__":
    main()
