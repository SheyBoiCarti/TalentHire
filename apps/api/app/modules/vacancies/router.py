"""T006 vacancy HTTP routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead
from app.modules.vacancies.schemas import (
    ApproveWrite,
    CriteriaDraftWrite,
    CriteriaRead,
    VacancyCreate,
    VacancyList,
    VacancyRead,
    VacancyUpdate,
)
from app.modules.vacancies.service import VacancyService
from app.modules.vacancies.suggestion_schema import SuggestionRead
from app.modules.vacancies.suggestions import SuggestionService

router = APIRouter(tags=["vacancies"])


def get_vacancy_service(session: Annotated[Session, Depends(get_session)]) -> VacancyService:
    return VacancyService(lambda: session)


def get_suggestion_service(
    session: Annotated[Session, Depends(get_session)],
) -> SuggestionService:
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    queue = Queue(factory, registry)
    return SuggestionService(factory, queue)


@router.get("/vacancies", response_model=VacancyList)
def list_vacancies(
    service: Annotated[VacancyService, Depends(get_vacancy_service)],
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> VacancyList:
    return service.list(cursor, limit)


@router.post("/vacancies", response_model=VacancyRead, status_code=status.HTTP_201_CREATED)
def create_vacancy(
    payload: VacancyCreate, service: Annotated[VacancyService, Depends(get_vacancy_service)]
) -> VacancyRead:
    return service.create(payload.title, payload.description)


@router.get("/vacancies/{vacancy_id}", response_model=VacancyRead)
def read_vacancy(
    vacancy_id: UUID, service: Annotated[VacancyService, Depends(get_vacancy_service)]
) -> VacancyRead:
    return service.get(vacancy_id)


@router.patch("/vacancies/{vacancy_id}", response_model=VacancyRead)
def update_vacancy(
    vacancy_id: UUID,
    payload: VacancyUpdate,
    service: Annotated[VacancyService, Depends(get_vacancy_service)],
) -> VacancyRead:
    return service.update(
        vacancy_id,
        title=payload.title,
        description=payload.description,
        status=payload.status,
        expected_revision=payload.expected_revision,
    )


@router.delete("/vacancies/{vacancy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_vacancy(
    vacancy_id: UUID,
    service: Annotated[VacancyService, Depends(get_vacancy_service)],
) -> None:
    service.delete(vacancy_id)


@router.put("/vacancies/{vacancy_id}/criteria/draft", response_model=CriteriaRead)
def save_draft(
    vacancy_id: UUID,
    payload: CriteriaDraftWrite,
    service: Annotated[VacancyService, Depends(get_vacancy_service)],
) -> CriteriaRead:
    return service.save_draft(
        vacancy_id, criteria=payload.criteria, expected_revision=payload.expected_revision
    )


@router.post("/vacancies/{vacancy_id}/criteria/draft/approve", response_model=CriteriaRead)
def approve_editor(
    vacancy_id: UUID,
    payload: CriteriaDraftWrite,
    service: Annotated[VacancyService, Depends(get_vacancy_service)],
) -> CriteriaRead:
    return service.approve_editor(
        vacancy_id, criteria=payload.criteria, expected_revision=payload.expected_revision
    )


@router.post(
    "/vacancies/{vacancy_id}/criteria/{version_id}/approve", response_model=CriteriaRead
)
def approve_criteria(
    vacancy_id: UUID,
    version_id: UUID,
    payload: ApproveWrite,
    service: Annotated[VacancyService, Depends(get_vacancy_service)],
) -> CriteriaRead:
    return service.approve(
        vacancy_id, version_id, expected_revision=payload.expected_revision
    )


@router.post(
    "/vacancies/{vacancy_id}/suggestions",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_suggestions(
    vacancy_id: UUID,
    service: Annotated[SuggestionService, Depends(get_suggestion_service)],
) -> JobRead:
    return service.request(vacancy_id)


@router.get(
    "/vacancies/{vacancy_id}/suggestions",
    response_model=SuggestionRead | None,
)
def get_latest_suggestion(
    vacancy_id: UUID,
    service: Annotated[SuggestionService, Depends(get_suggestion_service)],
) -> SuggestionRead | None:
    return service.latest(vacancy_id)


@router.delete("/vacancies/{vacancy_id}/suggestions/{run_id}")
def clear_suggestions(
    vacancy_id: UUID, run_id: UUID,
    service: Annotated[SuggestionService, Depends(get_suggestion_service)],
    proposal_id: UUID | None = None,
) -> SuggestionRead:
    return service.dismiss(vacancy_id, run_id, proposal_id)
