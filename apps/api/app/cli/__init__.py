from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import text

from app.errors import AppError
from app.locks import MAINTENANCE_LOCK_ID


@contextmanager
def maintenance_lock(engine_or_connection: Any = None) -> Iterator[Any]:
    """Acquires exclusive maintenance advisory lock 771903.

    Raises AppError('writers_running', 409, 'Runtime writers are running') if writers are active.
    """
    from app.db import engine as default_engine

    target = engine_or_connection if engine_or_connection is not None else default_engine
    if hasattr(target, "connect"):
        conn = target.connect().execution_options(isolation_level="AUTOCOMMIT")
        owns_conn = True
    else:
        conn = target
        owns_conn = False

    try:
        acquired = conn.scalar(text(f"SELECT pg_try_advisory_lock({MAINTENANCE_LOCK_ID})"))
        if not acquired:
            raise AppError("writers_running", 409, "Runtime writers are running")
        yield conn
    finally:
        try:
            conn.execute(text(f"SELECT pg_advisory_unlock({MAINTENANCE_LOCK_ID})"))
        except Exception:  # noqa: BLE001, S110
            pass
        if owns_conn:
            conn.close()
