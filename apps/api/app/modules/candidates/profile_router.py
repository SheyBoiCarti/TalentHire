"""T011 profile review, correction, and approval HTTP routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session, sessionmaker

from app.db import SessionLocal, get_session
from app.modules.candidates.profile_schemas import (
    ProfileApprovalRequest,
    ProfileCorrectionRequest,
    ProfileRead,
)
from app.modules.candidates.profile_service import ProfileService

router = APIRouter(prefix="/profiles", tags=["profiles"])


def get_profile_service(
    session: Annotated[Session, Depends(get_session)],
) -> ProfileService:
    bind = session.get_bind()
    factory = sessionmaker(bind, expire_on_commit=False) if bind is not None else SessionLocal
    return ProfileService(factory)


@router.get("/{id}", response_model=ProfileRead)
def read_profile(
    id: UUID, service: Annotated[ProfileService, Depends(get_profile_service)]
) -> ProfileRead:
    return service.get(id)


@router.post("/{id}/correct", response_model=ProfileRead, status_code=status.HTTP_201_CREATED)
def correct_profile(
    id: UUID,
    payload: ProfileCorrectionRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
) -> ProfileRead:
    return service.correct(
        id,
        expected_revision=payload.expected_revision,
        reason=payload.reason,
        attributes=payload.attributes,
        display_name=payload.display_name,
    )


@router.post("/{id}/correct-for-ranking", response_model=ProfileRead, status_code=status.HTTP_201_CREATED)
def correct_ranking_profile(
    id: UUID, payload: ProfileCorrectionRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
) -> ProfileRead:
    return service.correct(
        id, expected_revision=payload.expected_revision, reason=payload.reason,
        attributes=payload.attributes, display_name=payload.display_name, for_ranking=True,
    )


@router.post("/{id}/approve", response_model=ProfileRead, status_code=status.HTTP_200_OK)
def approve_profile(
    id: UUID,
    payload: ProfileApprovalRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
) -> ProfileRead:
    return service.approve(id, expected_revision=payload.expected_revision)
