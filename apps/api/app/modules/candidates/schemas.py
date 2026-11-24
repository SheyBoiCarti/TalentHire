"""T007 candidate wire DTOs."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class CandidateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: DisplayName


class CandidateRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    display_name: str
    status: Literal["active", "deleting"]
    revision: int
    approved_profile_version_id: UUID | None
    created_at: datetime


class CandidateList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CandidateRead]
    next_cursor: str | None


class CandidateCV(BaseModel):
    id: UUID
    filename: str


class CandidateVacancy(BaseModel):
    id: UUID
    title: str


class CandidateLinks(BaseModel):
    documents: list[CandidateCV]
    vacancies: list[CandidateVacancy]
