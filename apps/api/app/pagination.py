"""Opaque `(created_at, id)` cursors and query pagination shared by list endpoints."""

from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, String, Text, or_
from sqlalchemy.orm import Session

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


def paginate_query[T](
    session: Session,
    statement: Select[tuple[T]] | Select[T],
    created_at_col: Any,
    id_col: Any,
    cursor: str | None = None,
    limit: int = 20,
) -> tuple[list[T], str | None]:
    """Order and paginate a select query with opaque (created_at, id) cursor.

    - Orders by created_at_col, id_col.
    - If cursor is provided, decodes it and filters:
        (created_at > c) | ((created_at == c) & (id > row_id))
    - Slices limit + 1 items and computes next_cursor if additional rows exist.
    - Returns (items, next_cursor).
    """
    statement = statement.order_by(created_at_col, id_col)
    if cursor is not None:
        created_at, row_id = decode_cursor(cursor)
        filter_id: Any = row_id
        if hasattr(id_col, "type") and isinstance(id_col.type, (String, Text)):
            filter_id = str(row_id)
        statement = statement.where(
            or_(
                created_at_col > created_at,
                (created_at_col == created_at) & (id_col > filter_id),
            )
        )
    rows = list(session.execute(statement.limit(limit + 1)).scalars())
    page = rows[:limit]
    next_cursor: str | None = None
    if len(rows) > limit and page:
        last_item = page[-1]
        created_at_key = (
            getattr(created_at_col, "key", None)
            or getattr(created_at_col, "name", None)
            or "created_at"
        )
        id_key = (
            getattr(id_col, "key", None)
            or getattr(id_col, "name", None)
            or "id"
        )
        c_at = getattr(last_item, created_at_key)
        r_id = getattr(last_item, id_key)
        if hasattr(c_at, "tzinfo") and c_at.tzinfo is None:
            c_at = c_at.replace(tzinfo=UTC)
        if isinstance(r_id, str):
            r_id = UUID(r_id)
        next_cursor = encode_cursor(c_at, r_id)
    return page, next_cursor


apply_cursor_pagination = paginate_query

__all__ = [
    "INVALID_CURSOR",
    "apply_cursor_pagination",
    "decode_cursor",
    "encode_cursor",
    "paginate_query",
]
