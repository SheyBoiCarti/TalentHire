from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.errors import AppError

router = APIRouter(tags=["health"])


class HealthRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok"] = "ok"
    database: Literal["ready"] = "ready"


class WorkerHealthRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker: Literal["ready", "unavailable"]
    last_seen_at: datetime | None = None
    queued_jobs: int = 0
    oldest_queued_at: datetime | None = None
    oldest_queued_age_seconds: int | None = None


def check_database(session: Session) -> None:
    session.execute(text("SELECT 1"))
    from app.db import writer_lock_manager

    if not writer_lock_manager.is_active():
        try:
            acquired = writer_lock_manager.acquire_shared(session.get_bind())
            if not acquired:
                raise AppError("writers_unavailable", 503, "Writer advisory lock is not active")
        except AppError:
            raise
        except Exception:  # noqa: BLE001
            from app import config

            if config.settings.app_env != "test":
                raise AppError("writers_unavailable", 503, "Writer advisory lock is not active")


@router.get("/health", response_model=HealthRead)
def health(session: Annotated[Session, Depends(get_session)]) -> HealthRead:
    try:
        check_database(session)
    except AppError:
        raise
    except SQLAlchemyError:
        raise AppError("database_unavailable", 503, "Database is not ready") from None
    return HealthRead()


@router.get("/health/worker", response_model=WorkerHealthRead)
def worker_health(session: Annotated[Session, Depends(get_session)]) -> WorkerHealthRead:
    try:
        hb = session.execute(
            text(
                "SELECT last_seen_at, last_seen_at > clock_timestamp() - interval '60 seconds' AS alive "
                "FROM worker_heartbeat WHERE singleton"
            )
        ).first()
        queue_row = session.execute(
            text(
                "SELECT count(*)::int AS queued_jobs, min(available_at) AS oldest_queued_at, "
                "CASE WHEN min(available_at) IS NULL THEN NULL "
                "ELSE GREATEST(0, EXTRACT(EPOCH FROM (clock_timestamp() - min(available_at))))::int END AS age_seconds "
                "FROM jobs WHERE status = 'queued'"
            )
        ).first()
    except SQLAlchemyError:
        raise AppError("database_unavailable", 503, "Database is not ready") from None

    last_seen_at = hb[0] if hb is not None else None
    alive = bool(hb[1]) if hb is not None else False
    queued_jobs = int(queue_row[0]) if queue_row is not None else 0
    oldest_queued_at = queue_row[1] if queue_row is not None else None
    age_seconds = int(queue_row[2]) if queue_row is not None and queue_row[2] is not None else None
    return WorkerHealthRead(
        worker="ready" if alive else "unavailable",
        last_seen_at=last_seen_at,
        queued_jobs=queued_jobs,
        oldest_queued_at=oldest_queued_at,
        oldest_queued_age_seconds=age_seconds,
    )
