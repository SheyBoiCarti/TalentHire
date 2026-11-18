"""T008 job HTTP routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead

router = APIRouter(tags=["jobs"])


def get_queue(session: Annotated[Session, Depends(get_session)]) -> Queue:
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    return Queue(factory, registry)


@router.get("/jobs/{job_id}", response_model=JobRead)
def read_job(
    job_id: UUID,
    queue: Annotated[Queue, Depends(get_queue)],
) -> JobRead:
    return queue.read(job_id)


@router.post(
    "/jobs/{job_id}/retry",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_job(
    job_id: UUID,
    queue: Annotated[Queue, Depends(get_queue)],
) -> JobRead:
    return queue.retry(job_id)
