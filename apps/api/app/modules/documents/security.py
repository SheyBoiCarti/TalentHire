"""T009 security checks: magic sniffing, filename sanitization, RFC 5987, and ZIP safety."""

from __future__ import annotations

import io
import lzma
import re
import urllib.parse
import zipfile
import zlib
from pathlib import Path

from app.errors import AppError

MIME_PDF = "application/pdf"
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def sniff_media_type(target: Path | bytes) -> str:
    """Sniff media type from file magic, ignoring caller supplied MIME."""
    if isinstance(target, Path):
        with open(target, "rb") as f:
            header = f.read(8192)
    else:
        header = target[:8192]

    if header.startswith(b"%PDF-"):
        return MIME_PDF

    if header.startswith(b"PK\x03\x04"):
        # Check for DOCX internal structure
        try:
            source = target if isinstance(target, Path) else io.BytesIO(target)
            with zipfile.ZipFile(source, "r") as archive:
                names = set(archive.namelist())
                if "[Content_Types].xml" in names and "word/document.xml" in names:
                    return MIME_DOCX
        except (zipfile.BadZipFile, OSError, KeyError):
            pass

    raise AppError("unsupported_media_type", 422, "File is not a supported PDF or DOCX document")


def _clean_basename(filename: str) -> str:
    """Strip directory path components (both unix and windows) and remove control characters."""
    basename = filename.replace("\\", "/").split("/")[-1].strip()
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", "", basename)


def sanitize_filename(filename: str) -> str:
    """Sanitize filename removing path traversal, control characters, bounding length."""
    sanitized = _clean_basename(filename)
    # Strip whitespace and trailing dots
    sanitized = sanitized.strip(" .")
    if not sanitized:
        return "document"
    if len(sanitized) > 200:
        stem, dot, ext = sanitized.rpartition(".")
        if dot:
            sanitized = stem[: 195 - len(ext)] + "." + ext
        else:
            sanitized = sanitized[:200]
    return sanitized


def candidate_name_from_filename(filename: str) -> str:
    """Derive initial candidate display name from CV filename."""
    basename = _clean_basename(filename)
    # Strip common document extensions
    for ext in (".pdf", ".docx", ".doc", ".txt"):
        if basename.lower().endswith(ext):
            basename = basename[: -len(ext)]
            break
    # Clean up leading/trailing separators
    sanitized = re.sub(r"^[\s_\-.]+|[\s_\-.]+$", "", basename)
    if not sanitized:
        return "Unnamed candidate"
    if len(sanitized) > 200:
        sanitized = sanitized[:200]
    return sanitized


def format_rfc5987_content_disposition(filename: str) -> str:
    """Format RFC 5987 Content-Disposition header with ascii fallback and utf-8 filename*."""
    clean_ascii = re.sub(r"[^\x20-\x7e]", "_", filename).replace('"', '\\"')
    encoded_utf8 = urllib.parse.quote(filename, safe="")
    return f'attachment; filename="{clean_ascii}"; filename*=UTF-8\'\'{encoded_utf8}'


def validate_zip_safety(target: Path | bytes) -> None:
    """Strict zip safety validation for DOCX files against bombs, DTDs, traversal, symlinks."""
    source = target if isinstance(target, Path) else io.BytesIO(target)
    try:
        archive = zipfile.ZipFile(source, "r")
    except Exception as exc:
        raise AppError("invalid_archive", 422, "Invalid or corrupt ZIP archive") from exc

    with archive:
        entries = archive.infolist()
        if len(entries) > 1000:
            raise AppError("zip_unsafe", 422, "ZIP entry count exceeds limit of 1000")

        total_uncompressed = 0
        for entry in entries:
            name = entry.filename
            # Reject absolute paths and drive letters
            if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
                raise AppError("zip_unsafe", 422, "Absolute path in ZIP archive")

            # Reject path traversal
            parts = name.replace("\\", "/").split("/")
            if ".." in parts:
                raise AppError("zip_unsafe", 422, "Path traversal in ZIP archive")

            # Reject symlinks
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise AppError("zip_unsafe", 422, "Symlinks in ZIP archive are forbidden")

            # Entry size checks
            if entry.file_size > 50 * 1024 * 1024:
                raise AppError("zip_unsafe", 422, "ZIP entry exceeds 50 MiB limit")

            total_uncompressed += entry.file_size
            if total_uncompressed > 50 * 1024 * 1024:
                raise AppError("zip_unsafe", 422, "Total uncompressed ZIP size exceeds 50 MiB")

            # Compression ratio check (zip bomb)
            if entry.compress_size > 0:
                ratio = entry.file_size / entry.compress_size
                if ratio > 100:
                    raise AppError("zip_unsafe", 422, "ZIP entry compression ratio exceeds 100:1")
            elif entry.file_size > 0:
                raise AppError("zip_unsafe", 422, "ZIP entry compression ratio exceeds limit")

            # XML and relationship checks
            if name.endswith((".xml", ".rels")):
                try:
                    raw = archive.read(entry)
                except (
                    zipfile.BadZipFile,
                    RuntimeError,
                    OSError,
                    EOFError,
                    ValueError,
                    zlib.error,
                    lzma.LZMAError,
                ) as exc:
                    raise AppError("invalid_archive", 422, "Invalid or corrupt ZIP archive") from exc
                if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                    raise AppError("zip_unsafe", 422, "XML DTD/entity declarations are forbidden")
                if name.endswith(".rels") and (
                    b'TargetMode="External"' in raw or b"TargetMode='External'" in raw
                ):
                    raise AppError(
                        "zip_unsafe", 422, "External XML relationships are forbidden"
                    )
