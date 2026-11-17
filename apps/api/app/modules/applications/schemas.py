"""T007 application wire DTOs; no fabricated score or evaluation state."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: UUID


class ApplicationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    vacancy_id: UUID
    candidate_id: UUID
    revision: int
    desired_input_revision: int
    current_evaluation_id: UUID | None
    created_at: datetime


class ApplicationList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ApplicationRead]
    next_cursor: str | None
