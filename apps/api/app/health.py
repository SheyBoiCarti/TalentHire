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


@router.get("/health", response_model=HealthRead)
def health(session: Annotated[Session, Depends(get_session)]) -> HealthRead:
    try:
        check_database(session)
    except SQLAlchemyError:
        raise AppError("database_unavailable", 503, "Database is not ready") from None
    return HealthRead()
