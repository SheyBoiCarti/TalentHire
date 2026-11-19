"""T022 backup CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import config
from app.cli import maintenance_lock
from app.db import engine as default_engine
from app.errors import AppError


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def backup(
    destination: str | Path,
    engine: Any = None,
    documents_root: Path | None = None,
) -> dict[str, Any]:
    dest_path = Path(destination).resolve()
    target_engine = engine if engine is not None else default_engine
    docs_root = (
        documents_root.resolve()
        if documents_root is not None
        else config.settings.documents_root.resolve()
    )
    secrets_root = config.settings.secrets_root.resolve()

    if dest_path == docs_root or dest_path.is_relative_to(docs_root):
        raise AppError(
            "invalid_destination", 400, "Backup destination cannot be inside documents root"
        )
    if dest_path == secrets_root or dest_path.is_relative_to(secrets_root):
        raise AppError(
            "invalid_destination", 400, "Backup destination cannot be inside secrets root"
        )

    dest_path.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest_path.chmod(0o700)

    dump_file = dest_path / "database.dump"
    tar_file = dest_path / "documents.tar"
    manifest_file = dest_path / "manifest.json"

    with maintenance_lock(target_engine):
        db_url_str = target_engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        )
        cmd_env = dict(sys.modules["os"].environ)
        if target_engine.url.password:
            cmd_env["PGPASSWORD"] = str(target_engine.url.password)
        pg_dump_cmd = [
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "-d",
            db_url_str,
            "-f",
            str(dump_file),
        ]
        try:
            subprocess.run(pg_dump_cmd, check=True, capture_output=True, env=cmd_env)
        except subprocess.CalledProcessError as exc:
            stderr = exc.stderr.decode("utf-8", errors="replace")
            raise AppError("backup_failed", 500, f"pg_dump failed: {stderr}") from exc

        tar_cmd = [
            "tar",
            "-cf",
            str(tar_file),
            "--exclude=.writer.lock",
            "-C",
            str(docs_root),
            ".",
        ]
        try:
            subprocess.run(tar_cmd, check=True, capture_output=True)
        except subprocess.CalledProcessError as exc:
            stderr = exc.stderr.decode("utf-8", errors="replace")
            raise AppError("backup_failed", 500, f"tar failed: {stderr}") from exc

    db_sha = _sha256(dump_file)
    docs_sha = _sha256(tar_file)

    manifest = {
        "version": "1.0",
        "created_at": datetime.now(UTC).isoformat(),
        "database_dump": {
            "filename": "database.dump",
            "sha256": db_sha,
            "size_bytes": dump_file.stat().st_size,
        },
        "documents_tar": {
            "filename": "documents.tar",
            "sha256": docs_sha,
            "size_bytes": tar_file.stat().st_size,
        },
    }

    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n")
    try:
        manifest_file.chmod(0o600)
        dump_file.chmod(0o600)
        tar_file.chmod(0o600)
    except OSError:
        pass

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Create TalentVector backup.")
    parser.add_argument(
        "--destination",
        required=True,
        help="Destination directory for backup",
    )

    args = parser.parse_args()
    try:
        manifest = backup(destination=args.destination)
    except Exception as exc:  # noqa: BLE001
        print(f"Backup error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Backup succeeded:\n{json.dumps(manifest, indent=2)}")


if __name__ == "__main__":
    main()
