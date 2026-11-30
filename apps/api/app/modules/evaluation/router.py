"""T017 evaluation HTTP router."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.jobs.schemas import JobRead
from app.modules.evaluation.ranking import get_match, get_match_status, get_ranking
from app.modules.evaluation.ranking_schemas import MatchDetail, MatchStatus, RankingPage
from app.modules.evaluation.schemas import (
    EvaluateBatchRequest,
    EvaluateReceipt,
    EvaluateRequest,
    EvaluationRead,
)
from app.modules.evaluation.service import EvaluationService, get_evaluation_service

router = APIRouter(tags=["evaluations"])


@router.get("/vacancies/{id}/ranking")
def read_ranking(
    id: UUID, session: Annotated[Session, Depends(get_session)],
    search: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    mode: Annotated[
        str, Query(pattern="^(top|all|shortlist|needs_file|extraction_failed|insufficient)$")
    ] = "top",
) -> RankingPage:
    return get_ranking(session, id, search=search, offset=offset, limit=limit, mode=mode)


@router.get("/vacancies/{id}/applications/{application_id}/match")
def read_match(
    id: UUID, application_id: UUID, session: Annotated[Session, Depends(get_session)],
) -> MatchDetail:
    return get_match(session, id, application_id)


@router.get("/vacancies/{id}/applications/{application_id}/match/status")
def read_match_status(
    id: UUID, application_id: UUID, session: Annotated[Session, Depends(get_session)],
) -> MatchStatus:
    return get_match_status(session, id, application_id)


@router.post(
    "/applications/{id}/evaluate",
    response_model=EvaluationRead | JobRead,
    responses={
        200: {"model": EvaluationRead},
        202: {"model": JobRead},
    },
)
def evaluate_application(
    id: UUID,
    response: Response,
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    body: EvaluateRequest | None = None,
) -> EvaluationRead | JobRead:
    as_of = body.as_of_date if body else None
    result = service.request(id, as_of_date=as_of)
    if isinstance(result, JobRead):
        response.status_code = 202
        return result
    response.status_code = 200
    return result


@router.post(
    "/vacancies/{id}/evaluate",
    response_model=list[EvaluateReceipt],
    status_code=202,
)
def evaluate_vacancy_batch(
    id: UUID,
    body: EvaluateBatchRequest,
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> list[EvaluateReceipt]:
    return service.request_batch(id, body.application_ids, as_of_date=body.as_of_date)


@router.get(
    "/evaluations/{id}",
    response_model=EvaluationRead,
)
def get_evaluation(
    id: UUID,
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> EvaluationRead:
    return service.get(id)
