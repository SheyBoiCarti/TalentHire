"""T007 candidate HTTP routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead
from app.modules.candidates.deletion import DeletionService
from app.modules.candidates.schemas import (
    CandidateCreate,
    CandidateLinks,
    CandidateList,
    CandidateRead,
)
from app.modules.candidates.service import CandidateService

router = APIRouter(tags=["candidates"])


def get_candidate_service(session: Annotated[Session, Depends(get_session)]) -> CandidateService:
    return CandidateService(lambda: session)


def get_deletion_service(session: Annotated[Session, Depends(get_session)]) -> DeletionService:
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    queue = Queue(factory, registry)
    return DeletionService(factory, queue)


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


@router.get("/candidates/{candidate_id}/links")
def candidate_links(
    candidate_id: UUID, service: Annotated[CandidateService, Depends(get_candidate_service)],
) -> CandidateLinks:
    return service.links(candidate_id)


@router.delete(
    "/candidates/{candidate_id}",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def delete_candidate(
    candidate_id: UUID, service: Annotated[DeletionService, Depends(get_deletion_service)]
) -> JobRead:
    return service.request(candidate_id)
