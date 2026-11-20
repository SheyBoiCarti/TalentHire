from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Return the current UTC datetime with timezone information."""
    return datetime.now(UTC)


_utcnow = utcnow

__all__ = ["_utcnow", "utcnow"]
