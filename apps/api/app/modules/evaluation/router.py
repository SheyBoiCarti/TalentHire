"""T017 evaluation HTTP router."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.jobs.schemas import JobRead
from app.modules.evaluation.schemas import (
    EvaluateBatchRequest,
    EvaluateReceipt,
    EvaluateRequest,
    EvaluationRead,
)
from app.modules.evaluation.service import EvaluationService, get_evaluation_service

router = APIRouter(tags=["evaluations"])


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
