"""T009 documents schemas and DTOs."""

import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict


class StagedFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Path
    size: int
    sha256: str
    filename: str = ""
    content_type: str | None = None


class SourceBlockDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anchor: str
    text: str
    ordinal: int


SourceBlock = SourceBlockDTO


class ParseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blocks: list[SourceBlockDTO]
    sha256: str


class UploadReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ordinal: int
    filename: str
    status: Literal["accepted", "rejected"]
    candidate_id: uuid.UUID | None = None
    application_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    error: str | None = None


class UploadBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receipts: list[UploadReceipt]
