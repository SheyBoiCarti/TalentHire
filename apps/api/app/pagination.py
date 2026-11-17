"""Opaque `(created_at, id)` cursors shared by list endpoints."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime
from uuid import UUID

from app.errors import AppError

INVALID_CURSOR = AppError("invalid_cursor", 422, "Invalid cursor")


def encode_cursor(created_at: datetime, row_id: UUID) -> str:
    raw = f"{created_at.isoformat()}|{row_id}".encode()
    return urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = urlsafe_b64decode(padded.encode()).decode()
        stamp, separator, identifier = decoded.partition("|")
        created_at = datetime.fromisoformat(stamp)
        row_id = UUID(identifier)
    except (ValueError, UnicodeError, TypeError):
        raise INVALID_CURSOR from None
    if separator == "" or created_at.tzinfo is None:
        raise INVALID_CURSOR
    return created_at, row_id
