"""Centralized PostgreSQL advisory lock identifiers.

Advisory locks in TalentVector are divided into ranges:
- 771xxx: Operational and lifecycle locks (e.g., schema migrations, maintenance windows)
- 42xxx:  Application resource concurrency locks (e.g., job queues, quota checks)

Each lock ID is documented with its purpose, scoping (session vs. transaction),
and acquiring subsystem.
"""

from __future__ import annotations

# Range: 771xxx - Operational Locks
MIGRATION_LOCK_ID: int = 771902
"""Exclusive session-level advisory lock used to serialize Alembic database migrations."""

MIGRATION_LOCK: int = MIGRATION_LOCK_ID
"""Backward-compatible alias for MIGRATION_LOCK_ID."""

MAINTENANCE_LOCK_ID: int = 771903
"""Shared advisory lock held by runtime writers; acquired exclusively by maintenance tasks (e.g., restore, reconcile)."""


# Range: 42xxx - Application Concurrency Locks
QUEUE_MAINTENANCE_LOCK_ID: int = 42001
"""Transaction-level advisory lock (pg_advisory_xact_lock) serializing job queue operations."""

QUEUE_LOCK_ID: int = QUEUE_MAINTENANCE_LOCK_ID
"""Alias for QUEUE_MAINTENANCE_LOCK_ID."""

DOCUMENTS_MAINTENANCE_LOCK_ID: int = 42002
"""Transaction-level advisory lock (pg_advisory_xact_lock) serializing document quota calculations and budget checks."""

DOCUMENTS_LOCK_ID: int = DOCUMENTS_MAINTENANCE_LOCK_ID
"""Alias for DOCUMENTS_MAINTENANCE_LOCK_ID."""

__all__ = [
    "DOCUMENTS_LOCK_ID",
    "DOCUMENTS_MAINTENANCE_LOCK_ID",
    "MAINTENANCE_LOCK_ID",
    "MIGRATION_LOCK",
    "MIGRATION_LOCK_ID",
    "QUEUE_LOCK_ID",
    "QUEUE_MAINTENANCE_LOCK_ID",
]
