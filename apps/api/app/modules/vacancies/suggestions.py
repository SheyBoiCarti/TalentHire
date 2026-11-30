"""T012 suggestion service: enqueueing suggestions and reading latest run."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.common.time import utcnow
from app.errors import AppError
from app.jobs.schemas import JobRead
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import StoredCapability
from app.modules.vacancies.criteria import normalize_legacy_criterion
from app.modules.vacancies.models import Vacancy
from app.modules.vacancies.suggestion_models import SuggestionRun
from app.modules.vacancies.suggestion_schema import (
    SUGGESTION_PROMPT_REVISION,
    SuggestionDraft,
    SuggestionRead,
)

if TYPE_CHECKING:
    from app.jobs.queue import Queue

KIND_VACANCY_SUGGEST = "vacancy.suggest"


class SuggestionService:
    def __init__(
        self,
        factory: sessionmaker[Session] | Callable[[], Session],
        queue: Queue,
    ) -> None:
        self.factory = factory
        self.queue = queue

    def request(self, vacancy_id: UUID) -> JobRead:
        with self.factory() as session:
            # Settings read without lock to avoid global contention; lock order: vacancy -> queue
            setting = session.execute(
                select(AISetting).where(AISetting.id == 1)
            ).scalar_one_or_none()
            if setting is None or setting.llm is None:
                raise AppError("ai_not_configured", 409, "LLM capability is not configured")
            try:
                stored = StoredCapability.model_validate(setting.llm)
            except (ValueError, TypeError):
                raise AppError("ai_not_configured", 409, "Stored LLM settings are invalid")
            if stored.config.hosted and not stored.config.destination_consent:
                raise AppError("ai_not_configured", 409, "Hosted LLM requires destination consent")

            vacancy = session.execute(
                select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
            ).scalar_one_or_none()
            if vacancy is None:
                raise AppError("not_found", 404, "Vacancy not found")
            if vacancy.status != "open":
                raise AppError("vacancy_closed", 409, "Closed vacancies cannot request suggestions")
            if not vacancy.description.strip():
                raise AppError("empty_description", 422, "Vacancy description is empty")

            payload = {
                "vacancy_id": str(vacancy.id),
                "description": vacancy.description,
                "description_revision": vacancy.description_revision,
            }
            key = f"{vacancy.id}:{vacancy.description_revision}:{setting.llm_revision}:{SUGGESTION_PROMPT_REVISION}"
            latest = self._latest(session, vacancy_id)
            if latest and latest.description_revision == vacancy.description_revision and latest.llm_revision == setting.llm_revision:
                prompt = latest.provenance.get("prompt_revision")
                if not latest.stale and prompt in {SUGGESTION_PROMPT_REVISION, f"{SUGGESTION_PROMPT_REVISION}_repair"}:
                    if not latest.review_edited:
                        return self.queue.read(latest.job_id)
                    key += f":{latest.id}"
            job = self.queue.enqueue(
                session,
                kind=KIND_VACANCY_SUGGEST,
                payload=payload,
                key=key,
                retry_failed=True,
                llm_revision=setting.llm_revision,
            )
            session.commit()
            return job

    def latest(self, vacancy_id: UUID) -> SuggestionRead | None:
        with self.factory() as session:
            vacancy = session.get(Vacancy, vacancy_id)
            if vacancy is None:
                raise AppError("not_found", 404, "Vacancy not found")

            run = self._latest(session, vacancy_id)

            if run is None:
                return None

            return self._read(run)

    @staticmethod
    def _latest(session: Session, vacancy_id: UUID) -> SuggestionRun | None:
        return session.scalar(select(SuggestionRun).where(SuggestionRun.vacancy_id == vacancy_id)
                              .order_by(SuggestionRun.created_at.desc(), SuggestionRun.id.desc()).limit(1))

    @staticmethod
    def _stored_draft(run: SuggestionRun) -> SuggestionDraft:
        return SuggestionDraft.model_validate({
            **run.draft,
            "proposals": [
                normalize_legacy_criterion(proposal)
                for proposal in run.draft.get("proposals", [])
            ],
        })

    @staticmethod
    def _read(run: SuggestionRun) -> SuggestionRead:
        return SuggestionRead(
            id=run.id, vacancy_id=run.vacancy_id, description_revision=run.description_revision,
            llm_revision=run.llm_revision, provenance=run.provenance, job_id=run.job_id,
            draft=SuggestionService._stored_draft(run),
            stale=run.stale or run.provenance.get("prompt_revision") not in {
                SUGGESTION_PROMPT_REVISION, f"{SUGGESTION_PROMPT_REVISION}_repair"
            }, created_at=run.created_at,
        )

    def dismiss(self, vacancy_id: UUID, run_id: UUID, proposal_id: UUID | None) -> SuggestionRead:
        with self.factory() as session:
            vacancy = session.get(Vacancy, vacancy_id, with_for_update=True)
            if vacancy is None:
                raise AppError("not_found", 404, "Vacancy not found")
            if vacancy.status != "open":
                raise AppError("vacancy_closed", 409, "Closed vacancies cannot change suggestions")
            run = self._latest(session, vacancy_id)
            if run is None or run.id != run_id:
                raise AppError("stale_revision", 409, "Reload the current suggestions")
            draft = self._stored_draft(run)
            if proposal_id is None:
                draft = SuggestionDraft()
            else:
                draft.proposals = [proposal for proposal in draft.proposals if proposal.id != proposal_id]
            run.draft = draft.model_dump(mode="json")
            run.review_edited = True
            run.updated_at = utcnow()
            session.commit()
            return self._read(run)
