"""Unit tests for Database Foundation, Connection Pool & Advisory Locks."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.db import (
    MAINTENANCE_LOCK_ID as DB_MAINTENANCE_LOCK_ID,
)
from app.db import (
    WriterLockManager,
    create_app_engine,
    engine,
    get_engine,
    get_session_factory,
    init_engine,
    reset_engine,
)
from app.locks import (
    DOCUMENTS_LOCK_ID,
    DOCUMENTS_MAINTENANCE_LOCK_ID,
    MAINTENANCE_LOCK_ID,
    MIGRATION_LOCK,
    MIGRATION_LOCK_ID,
    QUEUE_LOCK_ID,
    QUEUE_MAINTENANCE_LOCK_ID,
)
from app.migrate import MIGRATION_LOCK as MIGRATE_MIGRATION_LOCK


def test_advisory_lock_constants_centralized():
    """Verify that lock IDs are centralized with documented values and aliases (ISSUE-029)."""
    assert MAINTENANCE_LOCK_ID == 771903
    assert DB_MAINTENANCE_LOCK_ID == 771903

    assert MIGRATION_LOCK_ID == 771902
    assert MIGRATION_LOCK == 771902
    assert MIGRATE_MIGRATION_LOCK == 771902

    assert QUEUE_MAINTENANCE_LOCK_ID == 42001
    assert QUEUE_LOCK_ID == 42001

    assert DOCUMENTS_MAINTENANCE_LOCK_ID == 42002
    assert DOCUMENTS_LOCK_ID == 42002


def test_connection_pool_settings_defaults_and_aliases(monkeypatch):
    """Verify Settings pool configuration parameters and env aliases (ISSUE-007)."""
    settings_default = Settings()
    assert settings_default.db_pool_size == 5
    assert settings_default.db_max_overflow == 10
    assert settings_default.db_pool_timeout == 30

    # Custom kwargs
    settings_custom = Settings(db_pool_size=8, db_max_overflow=15, db_pool_timeout=45)
    assert settings_custom.db_pool_size == 8
    assert settings_custom.db_max_overflow == 15
    assert settings_custom.db_pool_timeout == 45

    # Environment variable alias: DB_POOL_SIZE / DATABASE_POOL_SIZE
    monkeypatch.setenv("DATABASE_POOL_SIZE", "12")
    monkeypatch.setenv("DATABASE_MAX_OVERFLOW", "20")
    monkeypatch.setenv("DATABASE_POOL_TIMEOUT", "60")
    settings_env = Settings()
    assert settings_env.db_pool_size == 12
    assert settings_env.db_max_overflow == 20
    assert settings_env.db_pool_timeout == 60


def test_create_app_engine_passes_pool_parameters():
    """Verify create_app_engine configures pool parameters correctly (ISSUE-007)."""
    pg_url = "postgresql+psycopg://talentvector:secret@localhost:5432/talentvector"
    eng = create_app_engine(
        url=pg_url,
        pool_size=7,
        max_overflow=14,
        pool_timeout=25,
    )
    assert isinstance(eng, Engine)
    assert eng.pool.__class__.__name__ == "QueuePool"
    assert eng.pool.size() == 7
    assert eng.pool._max_overflow == 14
    assert eng.pool._timeout == 25
    eng.dispose()


def test_writer_lock_manager_closes_connection_on_scalar_exception():
    """Verify connection is closed if conn.scalar fails in acquire_shared (ISSUE-005)."""
    manager = WriterLockManager()
    mock_conn = MagicMock(spec=Connection)
    mock_conn.closed = False
    mock_conn.scalar.side_effect = OperationalError("SELECT 1", {}, Exception("DB disconnect"))

    mock_engine = MagicMock(spec=Engine)
    mock_engine.connect.return_value.execution_options.return_value = mock_conn

    with pytest.raises(OperationalError):
        manager.acquire_shared(mock_engine)

    assert mock_conn.close.called
    assert manager._connection is None
    assert not manager.is_active()


def test_writer_lock_manager_closes_connection_when_lock_not_acquired():
    """Verify connection is closed if advisory lock cannot be acquired (ISSUE-005)."""
    manager = WriterLockManager()
    mock_conn = MagicMock(spec=Connection)
    mock_conn.closed = False
    mock_conn.scalar.return_value = False

    mock_engine = MagicMock(spec=Engine)
    mock_engine.connect.return_value.execution_options.return_value = mock_conn

    result = manager.acquire_shared(mock_engine)
    assert result is False
    assert mock_conn.close.called
    assert manager._connection is None
    assert not manager.is_active()


def test_writer_lock_manager_success_and_release_shared():
    """Verify lock acquisition, is_active, and release_shared (ISSUE-005, ISSUE-039)."""
    manager = WriterLockManager()
    mock_conn = MagicMock(spec=Connection)
    mock_conn.closed = False
    mock_conn.scalar.return_value = True

    mock_engine = MagicMock(spec=Engine)
    mock_engine.connect.return_value.execution_options.return_value = mock_conn

    result = manager.acquire_shared(mock_engine)
    assert result is True
    assert manager._connection is mock_conn
    assert manager.is_active() is True

    manager.release_shared()
    assert mock_conn.execute.called
    assert mock_conn.close.called
    assert manager._connection is None
    assert not manager.is_active()


def test_writer_lock_manager_replaces_existing_connection():
    """Verify acquiring again safely releases any previous connection (ISSUE-005)."""
    manager = WriterLockManager()
    first_conn = MagicMock(spec=Connection)
    first_conn.closed = False
    first_conn.scalar.return_value = True

    second_conn = MagicMock(spec=Connection)
    second_conn.closed = False
    second_conn.scalar.return_value = True

    mock_engine = MagicMock(spec=Engine)
    mock_engine.connect.return_value.execution_options.side_effect = [first_conn, second_conn]

    assert manager.acquire_shared(mock_engine) is True
    assert manager._connection is first_conn

    assert manager.acquire_shared(mock_engine) is True
    assert first_conn.close.called
    assert manager._connection is second_conn
    manager.release_shared()
    assert second_conn.close.called


def test_lazy_engine_proxy_and_reset(monkeypatch):
    """Verify engine and session factory lazy initialization and reset (ISSUE-028)."""
    test_pg = "postgresql+psycopg://talentvector:secret@localhost:5432/test_lazy_db"
    new_eng = init_engine(url=test_pg, pool_size=4, max_overflow=8, pool_timeout=15)
    assert get_engine() is new_eng
    assert engine.pool.size() == 4

    factory = get_session_factory()
    assert factory is not None

    reset_engine()
    # After reset, caching is cleared; a new engine can be initialized
    eng2 = init_engine(url=test_pg, pool_size=6, max_overflow=12, pool_timeout=20)
    assert get_engine() is eng2
    assert engine.pool.size() == 6
    eng2.dispose()
    reset_engine()


def test_empty_database_url_raises_value_error():
    """Verify setting empty DATABASE_URL raises ValueError on access (ISSUE-028)."""
    settings_empty = Settings(db_url="")
    with pytest.raises(ValueError, match="DATABASE_URL is not configured or is empty"):
        _ = settings_empty.database_url


def test_writer_lock_manager_closes_connection_when_release_shared_raises():
    """Verify connection is closed when conn.execute raises an exception during release_shared."""
    manager = WriterLockManager()
    mock_conn = MagicMock(spec=Connection)
    mock_conn.closed = False
    mock_conn.scalar.return_value = True
    mock_conn.execute.side_effect = OperationalError(
        "SELECT pg_advisory_unlock_shared", {}, Exception("DB disconnect")
    )

    mock_engine = MagicMock(spec=Engine)
    mock_engine.connect.return_value.execution_options.return_value = mock_conn

    assert manager.acquire_shared(mock_engine) is True
    assert manager._connection is mock_conn
    assert manager._owns_connection is True

    manager.release_shared()

    assert mock_conn.execute.called
    assert mock_conn.close.called is True
    assert manager._connection is None
    assert not manager.is_active()


def test_create_app_engine_sqlite_support():
    """Verify create_app_engine works with SQLite in-memory using string and URL."""
    eng_str = create_app_engine("sqlite:///:memory:")
    eng_url = create_app_engine(make_url("sqlite:///:memory:"))

    try:
        with eng_str.connect() as conn:
            val = conn.execute(text("SELECT 1")).scalar()
            assert val == 1

        with eng_url.connect() as conn:
            val = conn.execute(text("SELECT 1")).scalar()
            assert val == 1
    finally:
        eng_str.dispose()
        eng_url.dispose()


def test_reset_engine_disposes_old_engine():
    """Verify reset_engine disposes the old engine when replacing it with a new engine."""
    old_engine = MagicMock(spec=Engine)
    new_engine = MagicMock(spec=Engine)

    try:
        reset_engine(old_engine)
        assert get_engine() is old_engine
        assert not old_engine.dispose.called

        reset_engine(new_engine)
        assert old_engine.dispose.called is True
        assert get_engine() is new_engine
        assert not new_engine.dispose.called
    finally:
        reset_engine()
