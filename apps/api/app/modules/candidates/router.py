"""T007 candidate HTTP routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.candidates.schemas import CandidateCreate, CandidateList, CandidateRead
from app.modules.candidates.service import CandidateService

router = APIRouter(tags=["candidates"])


def get_candidate_service(session: Annotated[Session, Depends(get_session)]) -> CandidateService:
    return CandidateService(lambda: session)


@router.get("/candidates", response_model=CandidateList)
def list_candidates(
    service: Annotated[CandidateService, Depends(get_candidate_service)],
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> CandidateList:
    return service.list(cursor, limit)


@router.post("/candidates", response_model=CandidateRead, status_code=status.HTTP_201_CREATED)
def create_candidate(
    payload: CandidateCreate, service: Annotated[CandidateService, Depends(get_candidate_service)]
) -> CandidateRead:
    return service.create(payload.display_name)


@router.get("/candidates/{candidate_id}", response_model=CandidateRead)
def read_candidate(
    candidate_id: UUID, service: Annotated[CandidateService, Depends(get_candidate_service)]
) -> CandidateRead:
    return service.get(candidate_id)
