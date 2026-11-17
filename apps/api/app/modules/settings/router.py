"""T005 HTTP routes. Exact paths and payloads come from the implementation contracts."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import config
from app.db import get_session
from app.modules.settings.schemas import (
    Capability,
    ClearWrite,
    ConfigWrite,
    ProbeResult,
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
) -> SettingsRead:
    return service.save(capability, candidate, candidate.expected_revision)


@router.delete("/settings/{capability}", response_model=SettingsRead)
def clear_settings(
    capability: Capability,
    payload: ClearWrite,
    service: Annotated[SettingsService, Depends(get_settings_service)],
) -> SettingsRead:
    return service.clear(capability, payload.expected_revision)
