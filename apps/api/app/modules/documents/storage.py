"""T009 safe document storage with directory FDs, O_NOFOLLOW, and atomic commit."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import uuid
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.errors import AppError
from app.locks import DOCUMENTS_MAINTENANCE_LOCK_ID
from app.modules.documents.schemas import StagedFile

MAX_STORAGE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB


class DocumentStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.tmp_dir = self.root / "tmp"
        self.files_dir = self.root / "files"
        self.tmp_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.files_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
            os.chmod(self.tmp_dir, 0o700)
            os.chmod(self.files_dir, 0o700)
        except OSError:
            pass

    def stage(
        self,
        stream: BinaryIO,
        max_bytes: int = MAX_FILE_BYTES,
        filename: str = "",
        content_type: str | None = None,
    ) -> StagedFile:
        stage_name = f"stage_{uuid.uuid4().hex}.tmp"
        stage_path = self.tmp_dir / stage_name
        fd = os.open(
            str(stage_path),
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
            0o600,
        )
        hasher = hashlib.sha256()
        total = 0
        try:
            with open(fd, "wb", closefd=True) as out_f:
                while True:
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise AppError(
                            "file_too_large", 413, f"File exceeds maximum size of {max_bytes} bytes"
                        )
                    hasher.update(chunk)
                    out_f.write(chunk)
        except Exception:
            if stage_path.exists():
                try:
                    stage_path.unlink()
                except OSError:
                    pass
            raise
        return StagedFile(
            path=stage_path,
            size=total,
            sha256=hasher.hexdigest(),
            filename=filename,
            content_type=content_type,
        )

    def commit(self, staged: StagedFile, key: uuid.UUID) -> Path:
        dest_path = self.files_dir / str(key)
        os.replace(staged.path, dest_path)
        try:
            os.chmod(dest_path, 0o600)
        except OSError:
            pass
        return dest_path

    def open(self, key: uuid.UUID) -> BinaryIO:
        dir_flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | os.O_NOFOLLOW
            | getattr(os, "O_CLOEXEC", 0)
        )
        try:
            dir_fd = os.open(str(self.files_dir), dir_flags)
        except OSError:
            raise AppError("not_found", 404, "Document not found")
        try:
            file_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
            fd = os.open(str(key), file_flags, dir_fd=dir_fd)
        except FileNotFoundError:
            raise AppError("not_found", 404, "Document not found")
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise AppError("invalid_file", 400, "Symlinks are not permitted")
            raise AppError("not_found", 404, "Document not found")
        finally:
            os.close(dir_fd)

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            raise AppError("invalid_file", 400, "Not a regular file")
        return open(fd, "rb", closefd=True)

    def unlink(self, key: uuid.UUID | str) -> None:
        if isinstance(key, uuid.UUID):
            filename = str(key)
        elif isinstance(key, str):
            key_str = key.strip()
            if not key_str or key_str.startswith(("/", "\\")) or ".." in key_str:
                raise AppError("invalid_file", 400, "Invalid storage key")
            p = Path(key_str)
            if p.is_absolute() or ".." in p.parts or len(p.parts) != 1:
                raise AppError("invalid_file", 400, "Invalid storage key")
            try:
                resolved = (self.files_dir / p).resolve()
                if not resolved.is_relative_to(self.files_dir):
                    raise AppError("invalid_file", 400, "Invalid storage key")
            except (ValueError, RuntimeError):
                raise AppError("invalid_file", 400, "Invalid storage key")
            filename = p.name
        else:
            raise AppError("invalid_file", 400, "Invalid storage key")

        dest_path = self.files_dir / filename
        try:
            dest_path.unlink()
        except FileNotFoundError:
            pass
        except PermissionError as exc:
            raise AppError("storage_error", 500, f"Storage permission denied: {exc}") from exc
        except OSError as exc:
            raise AppError("storage_error", 500, f"Storage error: {exc}") from exc

    def check_storage_budget(self, session: Session, additional_bytes: int = 0) -> None:
        session.execute(text(f"SELECT pg_advisory_xact_lock({DOCUMENTS_MAINTENANCE_LOCK_ID})"))
        current_bytes = session.execute(
            text("SELECT coalesce(sum(size_bytes), 0) FROM documents")
        ).scalar_one()
        if current_bytes + additional_bytes > MAX_STORAGE_BYTES:
            raise AppError("storage_quota_exceeded", 413, "Global document storage budget exceeded")
