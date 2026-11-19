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
