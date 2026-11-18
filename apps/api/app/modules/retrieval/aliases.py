"""Canonical skill registry and alias normalization (v1)."""

from __future__ import annotations

ALIAS_REVISION = "v1"

# Static v1 alias dictionary: maps postgres, postgresql -> postgresql;
# js, javascript -> javascript; java -> java; sql -> sql.
ALIASES_V1: dict[str, str] = {
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "js": "javascript",
    "javascript": "javascript",
    "java": "java",
    "sql": "sql",
}


def canonical_skill(value: str) -> str:
    """Normalize skill name to canonical form.

    Static v1 alias dictionary: maps postgres, postgresql -> postgresql;
    js, javascript -> javascript; java -> java; sql -> sql.
    Unknown names: strip and casefold only (never fuzzy match).
    """
    cleaned = (value or "").strip().casefold()
    return ALIASES_V1.get(cleaned, cleaned)
