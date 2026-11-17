"""T007 application HTTP routes; POST distinguishes new (201) from existing (200)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.applications.schemas import ApplicationCreate, ApplicationList, ApplicationRead
from app.modules.applications.service import ApplicationService

router = APIRouter(tags=["applications"])


def get_application_service(session: Annotated[Session, Depends(get_session)]) -> ApplicationService:
    return ApplicationService(lambda: session)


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
