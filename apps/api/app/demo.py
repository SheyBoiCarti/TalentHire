"""Bundled offline recruiter demo, available only in synthetic mode."""

from __future__ import annotations

from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import config
from app.db import get_session
from app.errors import AppError
from app.integrations.ai.mock import DEMO_MANIFEST_PATH, load_demo_manifest
from app.modules.documents.security import MIME_PDF, format_rfc5987_content_disposition
from app.modules.settings.router import get_settings_service
from app.modules.settings.schemas import Capability, ProviderWrite
from app.modules.settings.service import SettingsService
from app.modules.vacancies.criteria import CriterionSet
from app.modules.vacancies.models import CriteriaVersion, Vacancy

router = APIRouter(prefix="/demo/software-engineer", tags=["synthetic demo"])


class DemoRead(BaseModel):
    vacancy_id: UUID
    title: str
    cv_filenames: list[str]


class DemoFixture(DemoRead):
    description: str
    criteria: CriterionSet


def _fixture() -> DemoFixture:
    if config.settings.app_demo_mode != "synthetic":
        raise AppError("not_found", 404, "Demo is unavailable")
    manifest = load_demo_manifest()
    if manifest is None:
        raise AppError("demo_unavailable", 500, "Bundled demo fixtures are unavailable")
    data = manifest["software_engineer"]
    return DemoFixture.model_validate({**data, "criteria": {"criteria": data["criteria"]}})


def _ensure_mock_settings(service: SettingsService) -> None:
    choices: tuple[Capability, ...] = ("llm", "embedding")
    current = service.read()
    for capability in choices:
        state = current.llm if capability == "llm" else current.embedding
        if state.config is not None and state.config.provider != "mock":
            raise AppError(
                "demo_configuration_conflict", 409,
                "The demo requires Mock for both capabilities. Open it in a separate synthetic workspace.",
            )
    mock = ProviderWrite(provider="mock", model="synthetic-v1", hosted=False)
    for capability in choices:
        state = current.llm if capability == "llm" else current.embedding
        if not state.ready:
            current = service.save(capability, mock, state.revision)


@router.get("", response_model=DemoRead)
def read_demo() -> DemoRead:
    return _fixture()


@router.post("", response_model=DemoRead)
def open_demo(
    session: Annotated[Session, Depends(get_session)],
    settings_service: Annotated[SettingsService, Depends(get_settings_service)],
) -> DemoRead:
    fixture = _fixture()
    _ensure_mock_settings(settings_service)

    with session.begin():
        created = session.scalar(
            insert(Vacancy)
            .values(
                id=fixture.vacancy_id,
                title=fixture.title,
                description=fixture.description,
                status="open",
                revision=1,
            )
            .on_conflict_do_nothing(index_elements=[Vacancy.id])
            .returning(Vacancy.id)
        )
        if created is not None:
            session.add(
                CriteriaVersion(
                    vacancy_id=created,
                    ordinal=1,
                    status="draft",
                    criteria=[criterion.model_dump(mode="json") for criterion in fixture.criteria.criteria],
                )
            )
    return fixture


@router.get("/cvs/{filename}", response_class=Response, responses={200: {"content": {MIME_PDF: {}}}})
def download_demo_cv(filename: str) -> Response:
    fixture = _fixture()
    if filename not in fixture.cv_filenames:
        raise AppError("not_found", 404, "Demo CV not found")
    manifest = load_demo_manifest()
    path = DEMO_MANIFEST_PATH.parent / "software-engineer" / filename
    content = path.read_bytes()
    if manifest is None or sha256(content).hexdigest() != manifest["files"][filename]["sha256"]:
        raise AppError("demo_unavailable", 500, "Bundled demo CV failed verification")
    return Response(
        content,
        media_type=MIME_PDF,
        headers={"Content-Disposition": format_rfc5987_content_disposition(filename)},
    )
