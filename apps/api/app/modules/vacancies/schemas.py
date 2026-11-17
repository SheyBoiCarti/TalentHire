"""T006 vacancy/criteria wire DTOs."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.vacancies.criteria import Criterion

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=20_000)]


class VacancyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    description: Description = ""


class VacancyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title | None = None
    description: Description | None = None
    status: Literal["open", "closed"] | None = None
    expected_revision: int = Field(ge=0)


class CriteriaRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    vacancy_id: UUID
    ordinal: int
    status: Literal["draft", "approved"]
    revision: int
    criteria: list[Criterion]
    approved_at: datetime | None
    created_at: datetime


class CriteriaDraftWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criteria: list[Criterion]
    expected_revision: int = Field(ge=0)


class ApproveWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)


class VacancyRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    title: str
    description: str
    description_revision: int
    revision: int
    status: Literal["open", "closed"]
    active_criteria_version_id: UUID | None
    active_criteria: CriteriaRead | None
    latest_draft: CriteriaRead | None
    created_at: datetime


class VacancyList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[VacancyRead]
    next_cursor: str | None
