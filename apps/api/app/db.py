from collections.abc import Iterator
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

MAINTENANCE_LOCK_ID = 771903


class Base(DeclarativeBase):
    pass


# Construction is lazy: no connection until a request or real runtime operation.
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


class WriterLockManager:
    def __init__(self) -> None:
        self._connection: Any = None

    def acquire_shared(self, current_engine: Any = None) -> bool:
        target_engine = current_engine if current_engine is not None else engine
        try:
            conn = target_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
            acquired = conn.scalar(text(f"SELECT pg_try_advisory_lock_shared({MAINTENANCE_LOCK_ID})"))
            if not acquired:
                conn.close()
                self._connection = None
                return False
            self._connection = conn
            return True
        except Exception:
            self._connection = None
            raise

    def is_active(self) -> bool:
        if self._connection is None:
            return False
        try:
            if getattr(self._connection, "closed", True):
                return False
            self._connection.scalar(text("SELECT 1"))
            return True
        except Exception:  # noqa: BLE001
            return False

    def release_shared(self) -> None:
        if self._connection is not None:
            try:
                if not getattr(self._connection, "closed", True):
                    self._connection.execute(
                        text(f"SELECT pg_advisory_unlock_shared({MAINTENANCE_LOCK_ID})")
                    )
                    self._connection.close()
            except Exception:  # noqa: BLE001, S110
                pass
            finally:
                self._connection = None


writer_lock_manager = WriterLockManager()
