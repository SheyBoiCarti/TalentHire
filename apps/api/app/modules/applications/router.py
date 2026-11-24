"""T007 application HTTP routes; POST distinguishes new (201) from existing (200)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.applications.review import ReviewService
from app.modules.applications.schemas import (
    ApplicationCreate,
    ApplicationList,
    ApplicationRead,
    ReviewCreate,
    ReviewRead,
)
from app.modules.applications.service import ApplicationService
from app.modules.candidates.schemas import CandidateCreate

router = APIRouter(tags=["applications"])


def get_application_service(session: Annotated[Session, Depends(get_session)]) -> ApplicationService:
    return ApplicationService(lambda: session)


def get_review_service(session: Annotated[Session, Depends(get_session)]) -> ReviewService:
    return ReviewService(lambda: session)


@router.get("/vacancies/{vacancy_id}/applications", response_model=ApplicationList)
def list_applications(
    vacancy_id: UUID,
    service: Annotated[ApplicationService, Depends(get_application_service)],
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ApplicationList:
    return service.list(vacancy_id, cursor, limit)


@router.post("/vacancies/{vacancy_id}/applications", response_model=ApplicationRead)
def attach_application(
    vacancy_id: UUID,
    payload: ApplicationCreate,
    response: Response,
    service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    application, created = service.attach_result(vacancy_id, payload.candidate_id)
    response.status_code = 201 if created else 200
    return application


@router.delete("/vacancies/{vacancy_id}/applications/{application_id}", status_code=204)
def remove_application(
    vacancy_id: UUID,
    application_id: UUID,
    service: Annotated[ApplicationService, Depends(get_application_service)],
) -> Response:
    service.remove(vacancy_id, application_id)
    return Response(status_code=204)


@router.post(
    "/vacancies/{vacancy_id}/applications/new-candidate",
    response_model=ApplicationRead,
    status_code=201,
)
def create_and_attach_candidate(
    vacancy_id: UUID,
    payload: CandidateCreate,
    service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    return service.create_and_attach(vacancy_id, payload.display_name)


@router.post(
    "/applications/{application_id}/review",
    response_model=ReviewRead,
    status_code=201,
)
def review_application(
    application_id: UUID,
    payload: ReviewCreate,
    service: Annotated[ReviewService, Depends(get_review_service)],
) -> ReviewRead:
    return service.append(
        application_id=application_id,
        shortlisted=payload.shortlisted,
        note=payload.note,
        reason=payload.reason,
    )


@router.get(
    "/applications/{application_id}/reviews",
    response_model=list[ReviewRead],
)
def list_application_reviews(
    application_id: UUID,
    service: Annotated[ReviewService, Depends(get_review_service)],
) -> list[ReviewRead]:
    return service.list(application_id)
