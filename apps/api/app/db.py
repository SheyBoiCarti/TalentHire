from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.common.time import _utcnow, utcnow
from app.config import settings
from app.locks import MAINTENANCE_LOCK_ID


class Base(DeclarativeBase):
    pass


def create_app_engine(
    url: URL | str | None = None,
    pool_size: int | None = None,
    max_overflow: int | None = None,
    pool_timeout: int | None = None,
    **kwargs: Any,
) -> Engine:
    """Create a configured SQLAlchemy engine with connection pool parameters."""
    database_url = url if url is not None else settings.database_url
    target_pool_size = pool_size if pool_size is not None else settings.db_pool_size
    target_max_overflow = max_overflow if max_overflow is not None else settings.db_max_overflow
    target_pool_timeout = pool_timeout if pool_timeout is not None else settings.db_pool_timeout

    engine_kwargs: dict[str, Any] = {
        "pool_pre_ping": True,
        **kwargs,
    }
    is_sqlite = (
        isinstance(database_url, URL) and database_url.get_backend_name() == "sqlite"
    ) or str(database_url).startswith("sqlite")
    if not is_sqlite and "poolclass" not in engine_kwargs:
        engine_kwargs.setdefault("pool_size", target_pool_size)
        engine_kwargs.setdefault("max_overflow", target_max_overflow)
        engine_kwargs.setdefault("pool_timeout", target_pool_timeout)

    return create_engine(database_url, **engine_kwargs)


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine(
    url: URL | str | None = None,
    pool_size: int | None = None,
    max_overflow: int | None = None,
    pool_timeout: int | None = None,
    **kwargs: Any,
) -> Engine:
    """Return or initialize the active SQLAlchemy Engine."""
    global _engine
    if (
        url is not None
        or pool_size is not None
        or max_overflow is not None
        or pool_timeout is not None
        or kwargs
    ):
        return init_engine(
            url=url,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            **kwargs,
        )
    if _engine is None:
        _engine = create_app_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return or initialize the active SQLAlchemy sessionmaker."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _session_factory


def reset_engine(new_engine: Engine | None = None) -> None:
    """Reset or re-initialize the cached engine and session factory."""
    global _engine, _session_factory
    if _engine is not None and _engine is not new_engine:
        _engine.dispose()
    _engine = new_engine
    _session_factory = (
        None if new_engine is None else sessionmaker(bind=new_engine, expire_on_commit=False)
    )


def init_engine(
    url: URL | str | None = None,
    pool_size: int | None = None,
    max_overflow: int | None = None,
    pool_timeout: int | None = None,
    **kwargs: Any,
) -> Engine:
    """Explicitly create and cache the engine with custom configuration."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = create_app_engine(
        url=url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        **kwargs,
    )
    _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


class _EngineProxy(Engine):
    """Lazy proxy delegating attributes to the active Engine on access."""

    def __init__(self) -> None:
        pass

    def __getattribute__(self, name: str) -> Any:
        if name in ("__class__", "__doc__", "__dict__", "__repr__"):
            return super().__getattribute__(name)
        return getattr(get_engine(), name)

    def __repr__(self) -> str:
        try:
            return repr(get_engine())
        except Exception:  # noqa: BLE001
            return "<EngineProxy (uninitialized)>"


class _SessionLocalProxy(sessionmaker[Session]):
    """Lazy proxy delegating calls and attributes to the active sessionmaker."""

    def __init__(self) -> None:
        pass

    def __call__(self, *args: Any, **kwargs: Any) -> Session:
        return get_session_factory()(*args, **kwargs)

    def __getattribute__(self, name: str) -> Any:
        if name in ("__class__", "__doc__", "__dict__", "__call__", "__repr__"):
            return super().__getattribute__(name)
        return getattr(get_session_factory(), name)

    def __repr__(self) -> str:
        try:
            return repr(get_session_factory())
        except Exception:  # noqa: BLE001
            return "<SessionLocalProxy (uninitialized)>"


# Backwards compatibility: engine and SessionLocal resolve lazily on access/call.
engine: Engine = _EngineProxy()
SessionLocal: sessionmaker[Session] = _SessionLocalProxy()


def get_session() -> Iterator[Session]:
    with get_session_factory()() as session:
        yield session


class WriterLockManager:
    def __init__(self) -> None:
        self._connection: Connection | None = None
        self._owns_connection: bool = False

    def acquire_shared(self, current_engine: Engine | Connection | None = None) -> bool:
        if self._connection is not None:
            self.release_shared()
        target_engine = current_engine if current_engine is not None else get_engine()
        conn: Connection | None = None
        owns_conn = False
        try:
            if isinstance(target_engine, Connection):
                conn = target_engine.execution_options(isolation_level="AUTOCOMMIT")
                owns_conn = False
            else:
                conn = target_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
                owns_conn = True
            acquired = bool(
                conn.scalar(text(f"SELECT pg_try_advisory_lock_shared({MAINTENANCE_LOCK_ID})"))
            )
            if not acquired:
                if owns_conn:
                    conn.close()
                self._connection = None
                return False
            self._connection = conn
            self._owns_connection = owns_conn
            return True
        except Exception:
            if conn is not None and owns_conn:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001, S110
                    pass
            self._connection = None
            raise

    def is_active(self) -> bool:
        if self._connection is None:
            return False
        try:
            if self._connection.closed:
                return False
            self._connection.scalar(text("SELECT 1"))
            return True
        except Exception:  # noqa: BLE001
            return False

    def release_shared(self) -> None:
        if self._connection is not None:
            conn = self._connection
            owns_conn = self._owns_connection
            self._connection = None
            self._owns_connection = False
            try:
                if not conn.closed:
                    conn.execute(
                        text(f"SELECT pg_advisory_unlock_shared({MAINTENANCE_LOCK_ID})")
                    )
            except Exception:  # noqa: BLE001, S110
                pass
            finally:
                if owns_conn:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001, S110
                        pass


writer_lock_manager = WriterLockManager()

__all__ = [
    "MAINTENANCE_LOCK_ID",
    "Base",
    "SessionLocal",
    "WriterLockManager",
    "_utcnow",
    "create_app_engine",
    "engine",
    "get_engine",
    "get_session",
    "get_session_factory",
    "init_engine",
    "reset_engine",
    "utcnow",
    "writer_lock_manager",
]
