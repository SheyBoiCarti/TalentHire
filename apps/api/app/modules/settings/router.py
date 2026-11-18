"""T005 HTTP routes. Exact paths and payloads come from the implementation contracts."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import config
from app.db import get_session
from app.jobs.schemas import JobRead
from app.modules.retrieval.reindex import ReindexService, ReindexStatusRead
from app.modules.settings.schemas import (
    Capability,
    ClearWrite,
    ConfigWrite,
    ProbeResult,
    RegenerateWrite,
    SettingsRead,
    TestWrite,
)
from app.modules.settings.secrets import SecretStore
from app.modules.settings.service import SettingsService

router = APIRouter(tags=["settings"])


def get_settings_service(session: Annotated[Session, Depends(get_session)]) -> SettingsService:
    return SettingsService(
        lambda: session, SecretStore(config.settings.secrets_root / "secrets.json")
    )


@router.get("/settings", response_model=SettingsRead)
def read_settings(
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> SettingsRead:
    return service.read()


@router.get("/settings/reindex", response_model=ReindexStatusRead)
def read_reindex_status(
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> ReindexStatusRead:
    reindex_service = ReindexService(service.factory)
    return reindex_service.status()


@router.post("/settings/reindex/retry", response_model=JobRead, status_code=202)
def retry_reindex(
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> JobRead:
    reindex_service = ReindexService(service.factory)
    return reindex_service.retry()


@router.post("/settings/embedding/regenerate", response_model=SettingsRead)
def regenerate_embedding_settings(
    payload: RegenerateWrite,
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> SettingsRead:
    return service.regenerate_embeddings(
        expected_revision=payload.expected_revision,
        confirm_reindex=payload.confirm_reindex,
    )


@router.post("/settings/{capability}/test", response_model=ProbeResult)
def test_settings(
    capability: Capability,
    candidate: TestWrite,
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> ProbeResult:
    return service.test(capability, candidate)


@router.put("/settings/{capability}", response_model=SettingsRead)
def save_settings(
    capability: Capability,
    candidate: ConfigWrite,
    service: Annotated[SettingsService, Depends(get_settings_service)],
    confirm_reindex: bool = Query(default=False),
) -> SettingsRead:
    confirm = confirm_reindex or candidate.confirm_reindex
    return service.save(
        capability, candidate, candidate.expected_revision, confirm_reindex=confirm
    )


@router.delete("/settings/{capability}", response_model=SettingsRead)
def clear_settings(
    capability: Capability,
    payload: ClearWrite,
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> SettingsRead:
    return service.clear(capability, payload.expected_revision)
