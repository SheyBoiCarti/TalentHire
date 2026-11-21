"""T008 job schemas and lease definitions."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class JobRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    attempt: int
    available_at: datetime
    safe_error: str | None = None
    result: dict[str, Any] | None = None
    job_id: UUID | None = Field(
        default=None, description="Deprecated: use id instead", deprecated="Use id instead"
    )


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    token: UUID
    kind: str
    payload: dict[str, Any]
    attempt: int
    lease_until: datetime
    llm_revision: int | None = None
    embedding_revision: int | None = None
    desired_input_revision: int | None = None
    candidate_id: UUID | None = None
